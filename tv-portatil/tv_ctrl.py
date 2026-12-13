"""Controlador VIDAA para o Painel Total, sem varrimento da rede."""

import ipaddress
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from threading import Event


class ErroTV(Exception):
    pass


MAC_RE = re.compile(r"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", re.I)
NOME_RE = re.compile(r"(?:[a-z][a-z0-9-]{0,62}\.)*[a-z][a-z0-9-]{0,62}\.?", re.I | re.ASCII)
CAMINHOS = ("certificado", "chave", "ficheiro_token")
COMANDOS = {
    "state": [("ui_service", "gettvstate", ""), ("platform_service", "getvolume", "")],
    "volup": [("remote_service", "sendkey", "KEY_VOLUMEUP")],
    "voldown": [("remote_service", "sendkey", "KEY_VOLUMEDOWN")],
    "mute": [("remote_service", "sendkey", "KEY_MUTE")],
    "apps": [("ui_service", "applist", "")],
}


def normalizar_mac(mac):
    return mac.replace("-", ":").lower()


def descobrir(mac, nome, plataforma):
    mac = normalizar_mac(mac)
    if plataforma == "win32":
        comando = ["arp", "-a"]
    elif plataforma.startswith("linux"):
        comando = ["ip", "-4", "neigh", "show"]
    else:
        raise ErroTV("Sistema operativo não suportado.")
    falha = False
    ips = set()
    try:
        saida = subprocess.run(comando, capture_output=True, text=True, errors="replace",
                               timeout=3, check=True, creationflags=(
                                   getattr(subprocess, "CREATE_NO_WINDOW", 0) if plataforma == "win32" else 0)).stdout
    except (OSError, subprocess.SubprocessError):
        falha = True
    else:
        for linha in saida.splitlines():
            campos = linha.split()
            if plataforma == "win32":
                if len(campos) < 3:
                    continue
                candidato = campos[1]
            else:
                if "lladdr" not in campos or {"FAILED", "INCOMPLETE"}.intersection(campos):
                    continue
                ix = campos.index("lladdr") + 1
                if ix == len(campos):
                    continue
                candidato = campos[ix]
            if normalizar_mac(candidato) == mac:
                try:
                    ips.add(str(ipaddress.IPv4Address(campos[0])))
                except ValueError:
                    continue
    if 1 < len(ips) <= 4:
        # A cache pode conservar o endereço anterior da TV após uma mudança de DHCP.
        ativos = set()
        for ip in sorted(ips):
            try:
                with socket.create_connection((ip, 36669), timeout=1):
                    ativos.add(ip)
            except OSError:
                continue
        if len(ativos) == 1:
            return ativos.pop()
    if len(ips) > 1:
        raise ErroTV("Correspondência ambígua na vizinhança.")
    if ips:
        return ips.pop()
    if nome:
        try:
            return socket.gethostbyname(nome)
        except socket.gaierror:
            pass
    if falha:
        raise ErroTV("Não foi possível consultar a vizinhança do sistema operativo.")
    raise ErroTV("TV não encontrada na rede.")


def ler_config(*, so_mac=False):
    caminho = os.environ.get("KCU_TV_CONFIG")
    if not caminho and sys.platform.startswith("linux"):
        caminho = "/etc/kcu-tv/controlo.json"
    if not caminho:
        raise ErroTV("Defina KCU_TV_CONFIG com o caminho da configuração externa.")
    config = Path(caminho)
    try:
        cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        raise ErroTV("Não foi possível ler a configuração externa.") from None
    if not isinstance(cfg, dict) or not isinstance(cfg.get("mac"), str) or not MAC_RE.fullmatch(cfg["mac"]):
        raise ErroTV("Configure o identificador MAC da TV.")
    if so_mac:
        return cfg["mac"], None, ()
    nome = cfg.get("nome")
    if nome is not None and (not isinstance(nome, str) or len(nome) > 253 or not NOME_RE.fullmatch(nome)):
        raise ErroTV("O campo nome deve ser um nome resolúvel, não um endereço fixo.")
    if any(not isinstance(cfg.get(c), str) or not cfg[c].strip() for c in CAMINHOS):
        raise ErroTV("Configure os caminhos dos ficheiros de autenticação.")
    # O identificador de emparelhamento é sensível a maiúsculas; só a descoberta o normaliza.
    return cfg["mac"], nome, tuple(config.parent / cfg[c] for c in CAMINHOS)


def wake(mac):
    pacote = b"\xff" * 6 + bytes.fromhex(normalizar_mac(mac).replace(":", "")) * 16
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            udp.sendto(pacote, ("255.255.255.255", 9))
    except OSError:
        raise ErroTV("Não foi possível enviar o sinal Wake-on-LAN.") from None


def executar(host, mac, caminhos, pedidos):
    import paho.mqtt.client as mqtt
    from hisense_tv.credentials import generate_credentials
    from hisense_tv.protocol import AuthMethod

    certificado, chave, ficheiro_token = caminhos
    creds = generate_credentials(mac, operation="vidaacommon", auth_method=AuthMethod.LEGACY)
    cid = creds.client_id
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # O protocolo legado não autentica o certificado apresentado pela TV.
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.load_cert_chain(certificado, chave)
    token = ficheiro_token.read_text(encoding="utf-8").strip()
    if not token:
        raise ErroTV("Falta a credencial MQTT.")

    pronto = Event()
    resultados = []
    rc = None
    prefixo = f"/remoteapp/mobile/{cid}/"
    topicos = {prefixo + sufixo for sufixo in (
        "ui_service/data/state", "platform_service/data/getvolume",
        "ui_service/data/volume", "ui_service/data/applist",
    )}
    topicos.add("/remoteapp/mobile/broadcast/ui_service/state")

    def on_connect(c, _userdata, _flags, motivo, _props):
        nonlocal rc
        rc = motivo.value
        if rc == 0:
            c.subscribe([(topico, 0) for topico in sorted(topicos)])
        pronto.set()

    def on_message(_client, _userdata, msg):
        if msg.topic in topicos:
            texto = msg.payload.decode("utf-8", errors="replace")[:140]
            resultados.append((msg.topic.rsplit("/", 1)[-1], texto.replace("\r", " ").replace("\n", " ")))

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, reconnect_on_failure=False)
    c.connect_timeout = 5
    c.username_pw_set(creds.username, token)
    c.tls_set_context(ctx)
    c.on_connect, c.on_message = on_connect, on_message
    try:
        if c.connect(host, 36669, 10) != mqtt.MQTT_ERR_SUCCESS:
            raise ErroTV("Falhou a ligação MQTT.")
    except (ConnectionRefusedError, TimeoutError):
        raise ErroTV("TV não encontrada na rede (ligação sem resposta).") from None

    try:
        c.loop_start()
        if not pronto.wait(5):
            raise ErroTV("A TV não respondeu ao pedido de ligação MQTT.")
        if rc == 0:
            for servico, acao, payload in pedidos:
                msg = c.publish(f"/remoteapp/tv/{servico}/{cid}/actions/{acao}", payload)
                if msg.rc != mqtt.MQTT_ERR_SUCCESS:
                    raise ErroTV("Falhou o envio do comando MQTT.")
                msg.wait_for_publish(timeout=2)
                if not msg.is_published():
                    raise ErroTV("O comando MQTT não foi enviado a tempo.")
            time.sleep(4)
    finally:
        c.disconnect()
        c.loop_stop()
    return rc, resultados


def main(args):
    cmd = args[0] if args else "state"
    acordar = cmd == "wake" and len(args) == 1
    if cmd == "key" and len(args) == 2 and re.fullmatch(r"KEY_[A-Z0-9_]{1,48}", args[1]):
        pedidos = [("remote_service", "sendkey", args[1])]
    elif cmd in COMANDOS and len(args) <= 1:
        pedidos = COMANDOS[cmd]
    elif not acordar:
        print("Uso: tv_ctrl.py [state|volup|voldown|mute|apps|key KEY_X|wake]", file=sys.stderr)
        return 2
    try:
        mac, nome, caminhos = ler_config(so_mac=acordar)
        if acordar:
            wake(mac)
            print("Sinal Wake-on-LAN enviado.")
            return 0
        rc, respostas = executar(descobrir(mac, nome, sys.platform), mac, caminhos, pedidos)
    except ErroTV as erro:
        print(erro, file=sys.stderr)
        return 1
    except (ImportError, OSError, RuntimeError, ValueError):
        print("Falhou o controlo da TV. Verifique a ligação, as dependências e a autenticação externa.",
              file=sys.stderr)
        return 1
    print("rc =", rc)
    print("--- respostas ---")
    for topico, resposta in respostas:
        print(topico, "=>", resposta)
    print("total:", len(respostas))
    return 0


if __name__ == "__main__":
    for fluxo in (sys.stdout, sys.stderr):
        if isinstance(fluxo, io.TextIOWrapper):
            fluxo.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))