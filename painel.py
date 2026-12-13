#!/usr/bin/env python3
"""KCU Painel Total (antes Painel dos PCs, 07/12/2026; Painel Total 09/12/2026): o centro de controlo da casa.
Tres paginas: Painel base (resumo), PCs (um cartao por computador com estado, imagem do ecra, Ligar por
Wake-on-LAN, Desligar com 30 s para cancelar e Abrir ecra) e Painel geral (TV e os outros aparelhos, ver
dispositivos.py: um controlador por tipo de aparelho, configurados em dispositivos.json).

Corre no servidor da casa (sempre ligado e na rede de casa, por isso pode mandar Wake-on-LAN),
so em 127.0.0.1; entra-se pelo `tailscale serve`, que poe o cabecalho Tailscale-User-Login.
As chaves dos PCs ficam no servidor (chaves.json): o browser so ve o token anti-falsificacao.
So biblioteca padrao. Config: pcs.json e chaves.json na mesma pasta (ou KCU_PAINEL_PASTA).
"""
import collections
import concurrent.futures
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# o servico corre com python -I (nao procura modulos ao lado): o vigia.py esta nesta pasta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dispositivos  # noqa: E402  (Painel geral: TV e outros aparelhos)
PASTA = os.environ.get("KCU_PAINEL_PASTA") or os.path.dirname(os.path.abspath(__file__))
PORTA = int(os.environ.get("KCU_PAINEL_PORTA", "3100"))
TOKEN = secrets.token_urlsafe(24)  # muda a cada arranque; a pagina recebe-o ao abrir
_cache = {}
_lock = threading.Lock()


def ler(nome, defeito):
    try:
        with open(os.path.join(PASTA, nome), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return defeito


def nota(t):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), t, flush=True)


def guardado(chave, segundos, fazer):
    """Resultado em memoria durante `segundos` (evita martelar os PCs com varias paginas abertas)."""
    agora = time.time()
    with _lock:
        v = _cache.get(chave)
        if v and agora - v[0] < segundos:
            return v[1]
    r = fazer()
    with _lock:
        _cache[chave] = (time.time(), r)
    return r


def tailscale_online():
    """{nome em minusculas: (online, visto)} a partir do `tailscale status --json` deste servidor."""
    def fazer():
        try:
            out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, timeout=8).stdout
            d = json.loads(out)
        except Exception as e:  # sem tailscale: estado desconhecido, nao "desligado"
            nota(f"tailscale status falhou: {e}")
            return None
        r = {}
        for p in list((d.get("Peer") or {}).values()) + [d.get("Self") or {}]:
            r[(p.get("HostName") or "").lower()] = (bool(p.get("Online")), p.get("LastSeen") or "")
        return r
    return guardado("ts", 5, fazer)


def pedir(url, metodo="GET", chave="", tempo=6, corpo=None):
    cab = {"x-chave": chave} if chave else {}
    if corpo is not None:
        cab["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=corpo, method=metodo, headers=cab)
    with urllib.request.urlopen(req, timeout=tempo, context=ssl.create_default_context()) as r:
        return r.status, r.read()


def acordar(mac, difusao):
    """Pacote magico do Wake-on-LAN para a rede de casa."""
    b = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(b) != 6:
        raise ValueError("MAC invalido")
    pacote = b"\xff" * 6 + b * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for destino in dict.fromkeys([difusao, "255.255.255.255"]):
            for porta in (9, 7):
                s.sendto(pacote, (destino, porta))


def pcs():
    return ler("pcs.json", {"pcs": []})


def pc(pid):
    return next((p for p in pcs()["pcs"] if p["id"] == pid), None)


ATIVIDADE = collections.deque(maxlen=30)


def registar(texto):
    nota(texto)
    ATIVIDADE.appendleft({"quando": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "texto": texto})


def metricas(p):
    """CPU, memoria e tempo ligado pelo /estado do KCU Janelas (guardado 5 s); None se nao responder."""
    if not p.get("janelas"):
        return None
    chave = ler("chaves.json", {}).get(p["id"], "")

    def fazer():
        try:
            return json.loads(pedir(p["janelas"].rstrip("/") + "/estado", chave=chave, tempo=5)[1])
        except Exception:
            return None
    return guardado("est:" + p["id"], 5, fazer)


def painel():
    cfg = pcs()
    ts = tailscale_online()
    lista = [publico(p, ts) for p in cfg["pcs"]]
    vivos = [(x, p) for x, p in zip(lista, cfg["pcs"]) if x["estado"] == "ligado" and p.get("janelas")]
    if vivos:
        with concurrent.futures.ThreadPoolExecutor(len(vivos)) as ex:
            for (x, _), m in zip(vivos, ex.map(lambda par: metricas(par[1]), vivos)):
                x["metricas"] = m
    atalhos = [a for a in cfg.get("atalhos", []) if str(a.get("url", "")).startswith(("https://", "http://"))]
    auto = VIGIA.pendentes() if VIGIA else []  # acoes automaticas agendadas (o dono pode cancelar)
    if HIST:  # graficos curtos: ultimas 6 h em 48 pontos (CPU e memoria)
        for x in lista:
            s = HIST.serie(x["id"], 6, 48)
            x["hist"] = {"cpu": s["cpu"], "mem": s["mem"], "passo": s["passo"], "fim": s["fim"]}
    return {"pcs": lista, "atalhos": atalhos, "atividade": list(ATIVIDADE), "hora": time.strftime("%H:%M:%S"), "auto": auto}


def publico(p, ts):
    estado = "desconhecido"
    visto = ""
    if ts is not None:
        on, visto = ts.get(p.get("tailscale", "").lower(), (False, ""))
        estado = "ligado" if on else "desligado"
    return {
        "id": p["id"], "nome": p["nome"], "descricao": p.get("descricao", ""), "tipo": p.get("tipo", "windows"),
        "estado": estado, "visto": visto, "aviso": p.get("aviso", ""),
        "pode_ligar": bool(p.get("mac")), "pode_desligar": bool(p.get("energia") and p.get("janelas")),
        "tem_imagem": bool(p.get("janelas")),
        "pode_suspender": bool(p.get("energia") and p.get("janelas") and not p.get("sem_suspender")), "pode_abrir": bool(p.get("abrir")),
        "alternativa": p.get("alternativa"),  # {"nome", "url"}: outro caminho para o ecra (sem segredos)
        "metricas": None,
    }


PAGINA = None


class Painel(BaseHTTPRequestHandler):
    server_version = "KCU-Painel"
    sys_version = ""

    def log_message(self, *_):
        pass

    def responder(self, codigo, corpo=b"", tipo="text/plain; charset=utf-8", extra=None):
        self.send_response(codigo)
        self.send_header("content-type", tipo)
        self.send_header("cache-control", "no-store")
        self.send_header("referrer-policy", "no-referrer")
        self.send_header("x-content-type-options", "nosniff")
        self.send_header("x-frame-options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def quem(self):
        """So pedidos que vieram pelo `tailscale serve` de um aparelho com utilizador (ou a lista em pcs.json)."""
        login = self.headers.get("Tailscale-User-Login", "")
        if not login:
            # aparelhos com etiqueta no Tailscale (ex.: PC de jogos) nao trazem login: so os da lista, pelo endereco
            # que o `tailscale serve` poe no X-Forwarded-For (o ultimo e sempre o dele; o painel so escuta em 127.0.0.1)
            ip = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            return (pcs().get("aparelhos") or {}).get(ip) if ip else None
        permitidos = pcs().get("logins") or []
        return login if not permitidos or login in permitidos else None

    def do_GET(self):
        login = self.quem()
        if not login:
            nota(f"403 GET {self.path}")
            return self.responder(403, "Abre o painel pela rede do Tailscale.".encode())
        caminho = self.path.split("?")[0]
        if caminho == "/":
            html = PAGINA.replace("__TOKEN__", TOKEN)
            return self.responder(200, html.encode(), "text/html; charset=utf-8",
                                  {"content-security-policy": "default-src 'self'; img-src 'self' blob: data:; "
                                   "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})
        if caminho.startswith("/api/historico/"):  # 24 h em 96 pontos (CPU, memoria e disco) para a janela do grafico
            p = pc(caminho[len("/api/historico/"):])
            if not p or not HIST:
                return self.responder(404)
            return self.responder(200, json.dumps(HIST.serie(p["id"], 24, 96)).encode(), "application/json")
        if caminho == "/api/painel":
            return self.responder(200, json.dumps(painel()).encode(), "application/json")
        if caminho == "/api/geral":  # Painel geral: o ultimo estado de cada aparelho (relido por tras, nunca espera)
            return self.responder(200, json.dumps({"dispositivos": GERAL.publico(), "hora": time.strftime("%H:%M:%S")},
                                                  ensure_ascii=False).encode(), "application/json")
        if caminho == "/manifest.webmanifest":  # app instalavel no telemovel (08/12)
            m = {"name": "Painel Total", "short_name": "Painel", "lang": "pt-PT", "start_url": "/", "scope": "/", "id": "/",
                 "display": "standalone", "background_color": "#030c1d", "theme_color": "#030c1d",
                 "icons": [{"src": "/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                           {"src": "/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
                           {"src": "/icone.svg", "sizes": "any", "type": "image/svg+xml"}]}
            return self.responder(200, json.dumps(m, ensure_ascii=False).encode(), "application/manifest+json; charset=utf-8")
        if caminho == "/sw.js":  # so para o browser deixar instalar: nao guarda nada nem interceta pedidos
            return self.responder(200, b"self.addEventListener('install', () => self.skipWaiting());\n"
                                       b"self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));\n",
                                  "text/javascript; charset=utf-8", {"cache-control": "no-cache"})
        if caminho in ("/icone-192.png", "/icone-512.png"):
            try:
                with open(os.path.join(PASTA, caminho[1:]), "rb") as f:
                    return self.responder(200, f.read(), "image/png", {"cache-control": "max-age=86400"})
            except FileNotFoundError:
                return self.responder(404)
        if caminho == "/icone.svg":
            with open(os.path.join(PASTA, "icone.svg"), "rb") as f:
                return self.responder(200, f.read(), "image/svg+xml", {"cache-control": "max-age=86400"})
        if caminho.startswith("/fontes/"):
            nome = caminho[len("/fontes/"):]
            if not re.fullmatch(r"[A-Za-z0-9-]+\.woff2", nome):  # so letras desta pasta, nunca um caminho
                return self.responder(404)
            try:
                with open(os.path.join(PASTA, "fontes", nome), "rb") as f:
                    return self.responder(200, f.read(), "font/woff2", {"cache-control": "max-age=604800"})
            except FileNotFoundError:
                return self.responder(404)
        if caminho.startswith("/imagem/"):
            p = pc(caminho[len("/imagem/"):])
            if not p or not p.get("janelas"):
                return self.responder(404)
            chave = ler("chaves.json", {}).get(p["id"], "")
            try:  # ?w= so para a vista grande; limites do KCU Janelas: 160 a 1920
                w = max(160, min(1920, int(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("w", ["480"])[0])))
            except ValueError:
                w = 480

            def fazer():
                try:
                    return pedir(p["janelas"].rstrip("/") + f"/miniatura?w={w}", chave=chave, tempo=8)[1]
                except Exception:
                    return None
            img = guardado(f"img:{p['id']}:{w}", 1.2 if w > 480 else 3, fazer)
            return self.responder(200, img, "image/jpeg") if img else self.responder(503)
        if caminho.startswith("/fluxo/"):
            return self.fluxo(caminho[len("/fluxo/"):])
        if caminho.startswith("/video/"):
            return self.video(caminho[len("/video/"):])
        if caminho.startswith("/processos/"):  # programas que mais gastam (o agente mede 1 s); guardado 3 s
            p = pc(caminho[len("/processos/"):])
            if not p or not p.get("janelas"):
                return self.responder(404)

            def fazer():
                try:
                    return pedir(p["janelas"].rstrip("/") + "/processos", chave=ler("chaves.json", {}).get(p["id"], ""), tempo=10)[1]
                except Exception:
                    return None
            corpo = guardado(f"proc:{p['id']}", 3, fazer)
            return self.responder(200, corpo, "application/json") if corpo else self.responder(503)
        if caminho.startswith("/controlo/"):
            p = pc(caminho[len("/controlo/"):])
            if not p or not p.get("controlo") or not p.get("janelas"):
                return self.responder(404)
            registar(f"Controlo de {p['nome']} aberto")
            html = CONTROLO.replace("__TOKEN__", TOKEN).replace("__ID__", p["id"]).replace("__NOME__", html_escape(p["nome"]))
            return self.responder(200, html.encode(), "text/html; charset=utf-8",
                                  {"content-security-policy": "default-src 'self'; img-src 'self' blob: data:; "
                                   "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})
        if caminho.startswith("/abrir/"):
            p = pc(caminho[len("/abrir/"):])
            if not p or not p.get("abrir"):
                return self.responder(404)
            url = p["abrir"]
            if p.get("abrir_com_chave"):  # o KCU Janelas le a chave do fragmento (nunca vai ao servidor)
                url += "#t=" + urllib.request.quote(ler("chaves.json", {}).get(p["id"], ""), safe="")
            registar(f"Ecrã de {p['nome']} aberto")
            return self.responder(302, b"", extra={"location": url})
        return self.responder(404)

    def fluxo(self, pid):
        """Video continuo (MJPEG) do ecra de um PC, pelo servidor: o browser nunca ve a chave. Acaba sozinho ao fim de
        10 min (o browser volta a pedir) e no maximo FLUXOS ao mesmo tempo, para nao cansar os PCs."""
        p = pc(pid)
        if not p or not p.get("janelas"):
            return self.responder(404)
        try:
            w = max(160, min(1920, int(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("w", ["1280"])[0])))
        except ValueError:
            w = 1280
        if not FLUXOS.acquire(blocking=False):
            return self.responder(503, "Demasiados videos abertos.".encode())
        try:
            chave = ler("chaves.json", {}).get(p["id"], "")
            self.send_response(200)
            self.send_header("content-type", "multipart/x-mixed-replace; boundary=kcuquadro")
            self.send_header("cache-control", "no-store")
            self.end_headers()
            fim = time.time() + 600
            while time.time() < fim:
                t0 = time.time()
                try:
                    img = pedir(p["janelas"].rstrip("/") + f"/miniatura?w={w}", chave=chave, tempo=8)[1]
                except Exception:
                    time.sleep(1)
                    continue
                try:
                    self.wfile.write(b"--kcuquadro\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(img) + img + b"\r\n")
                    self.wfile.flush()
                except OSError:  # o browser fechou a vista
                    break
                espera = 0.08 - (time.time() - t0)  # no maximo ~12 imagens por segundo
                if espera > 0:
                    time.sleep(espera)
        finally:
            FLUXOS.release()
            self.close_connection = True

    def video(self, pid):
        """Video H.264 (ate 60 fps) do agente, passado tal e qual ao browser (so PCs com "video"; a chave fica aqui).
        Conta para o mesmo limite de FLUXOS. Acaba quando o browser fecha ou o agente para."""
        p = pc(pid)
        if not p or not p.get("video") or not p.get("janelas"):
            return self.responder(404)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        try:  # w x h = tamanho da janela (o Mac ajusta o ecra virtual a ele); v = largura maxima do video
            w = max(1024, min(2560, int(q.get("w", ["1920"])[0])))
            h = max(576, min(1600, int(q.get("h", ["1080"])[0])))
            v = max(640, min(2560, int(q.get("v", [str(w)])[0])))
            fps = max(10, min(60, int(q.get("fps", ["60"])[0])))
        except ValueError:
            return self.responder(400)
        if not FLUXOS.acquire(blocking=False):
            return self.responder(503, "Demasiados videos abertos.".encode())
        try:
            req = urllib.request.Request(p["janelas"].rstrip("/") + f"/video?w={w}&h={h}&v={v}&fps={fps}",
                                         headers={"x-chave": ler("chaves.json", {}).get(p["id"], "")})
            try:
                r = urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context())
            except Exception:
                return self.responder(502)
            with r:
                self.send_response(200)
                self.send_header("content-type", "video/h264")
                self.send_header("cache-control", "no-store")
                self.end_headers()
                try:
                    while True:
                        b = r.read1(262144)  # o que houver, sem esperar por mais (atraso minimo)
                        if not b:
                            break
                        self.wfile.write(b)
                except OSError:  # o browser fechou, ou o agente parou mais de 10 s
                    pass
        finally:
            FLUXOS.release()
            self.close_connection = True

    def do_POST(self):
        login = self.quem()
        # anti-falsificacao: token da pagina + origem igual ao endereco do painel
        origem = self.headers.get("Origin", "")
        anfitriao = self.headers.get("Host", "")
        if not login or self.headers.get("X-Painel-Token") != TOKEN or not origem.endswith("//" + anfitriao):
            nota(f"403 POST {self.path} (login={bool(login)} origem={origem!r})")
            return self.responder(403, "Pedido recusado.".encode())
        partes = self.path.strip("/").split("/")
        if len(partes) == 3 and partes[0] == "geral":  # /geral/<aparelho>/<acao>: o Gestor valida os dois
            codigo, texto = GERAL.agir(partes[1], partes[2])
            return self.responder(codigo, texto.encode())
        if len(partes) != 2:
            return self.responder(404)
        acao, p = partes[0], pc(partes[1])
        if not p:
            return self.responder(404)
        if acao == "cancelar-auto":
            n = VIGIA.cancelar(p["id"]) if VIGIA else 0
            return self.responder(204 if n else 404)
        if acao in ("desligar", "suspender", "reiniciar") and VIGIA:
            VIGIA.energia(p["id"], acao)  # o ligar automatico respeita um desligar feito aqui
        if acao == "terminar":  # fechar um programa: {"nome", "forcar"}; o agente valida (protegidos, so do servidor)
            if not p.get("janelas"):
                return self.responder(404)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1000:
                return self.responder(413)
            corpo = self.rfile.read(n)
            try:
                d = json.loads(corpo or b"{}")
                nome = str(d.get("nome") or "")[:100]
            except ValueError:
                return self.responder(400)
            try:
                _, r = pedir(p["janelas"].rstrip("/") + "/terminar", "POST", ler("chaves.json", {}).get(p["id"], ""), 15,
                             json.dumps({"nome": nome, "forcar": bool(d.get("forcar"))}).encode())
            except urllib.error.HTTPError as e:
                return self.responder(e.code if e.code in (400, 403, 404) else 502)
            except Exception:
                return self.responder(502)
            try:
                res = json.loads(r)
                registar(f"{'Forçado o fecho de' if d.get('forcar') else 'Fechado'} {nome} em {p['nome']}"
                         + (f" ({res['restam']} processos não fecharam)" if res.get("restam") else ""))
            except (ValueError, KeyError, TypeError):
                pass
            return self.responder(200, r, "application/json")
        if acao in ("rato", "teclado"):  # controlo (so PCs com "controlo"): o corpo vai tal e qual; o agente valida
            if not p.get("controlo") or not p.get("janelas"):
                return self.responder(404)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 4000:
                return self.responder(413)
            try:
                codigo, _ = pedir(p["janelas"].rstrip("/") + "/" + acao, "POST", ler("chaves.json", {}).get(p["id"], ""), 8, self.rfile.read(n))
                return self.responder(204 if codigo in (200, 204) else 502)
            except urllib.error.HTTPError as e:
                return self.responder(e.code if e.code in (400, 403, 429) else 502)
            except Exception:
                return self.responder(502)
        try:
            if acao == "ligar" and p.get("mac"):
                acordar(p["mac"], pcs().get("difusao", "255.255.255.255"))
                registar(f"Sinal para ligar enviado a {p['nome']}")
                return self.responder(204)
            if acao == "suspender" and p.get("sem_suspender"):  # ex.: portatil so com Wi-Fi: o Wi-Fi nao volta sozinho
                return self.responder(404)
            if acao in ENERGIA and p.get("energia") and p.get("janelas"):
                rota, texto = ENERGIA[acao]
                pedir(p["janelas"].rstrip("/") + rota, "POST", ler("chaves.json", {}).get(p["id"], ""))
                registar(f"{p['nome']}: {texto}")
                return self.responder(204)
        except urllib.error.HTTPError as e:
            return self.responder(502, f"O PC respondeu {e.code}.".encode())
        except Exception as e:
            return self.responder(502, f"Sem resposta do PC: {e.__class__.__name__}.".encode())
        return self.responder(404)


# acao do painel -> (rota no KCU Janelas, texto do registo de atividade)
ENERGIA = {
    "desligar": ("/desligar", "desliga daqui a 30 s"),
    "reiniciar": ("/reiniciar", "reinicia daqui a 30 s"),
    "cancelar": ("/cancelar-desligar", "desligar/reiniciar cancelado"),
    "suspender": ("/suspender", "suspenso"),
    "bloquear": ("/bloquear", "ecrã bloqueado"),
}


FLUXOS = threading.BoundedSemaphore(6)
CONTROLO = ""


def html_escape(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def vigiar():
    """Ronda 2: de minuto a minuto, com ou sem pagina aberta (ligar a horas e avisos no Discord; ver vigia.py)."""
    v = VIGIA

    def limpar(p):  # disco cheio: o agente apaga os temporarios antigos (so aceita do servidor do painel)
        return json.loads(pedir(p["janelas"].rstrip("/") + "/limpar", "POST", ler("chaves.json", {}).get(p["id"], ""), 120, b"")[1])
    while True:
        try:
            cfg = pcs()
            ts = tailscale_online()
            estados = {p["id"]: (None if ts is None else ts.get(p.get("tailscale", "").lower(), (False, ""))[0]) for p in cfg["pcs"]}
            vivos = [p for p in cfg["pcs"] if estados.get(p["id"]) and p.get("janelas")]
            with concurrent.futures.ThreadPoolExecutor(max(1, len(vivos))) as ex:
                met = dict(zip([p["id"] for p in vivos], ex.map(metricas, vivos)))
            v.tick(cfg, estados, met, lambda p: acordar(p["mac"], cfg.get("difusao", "255.255.255.255")), limpar=limpar)
            if HIST:
                for pid, m in met.items():
                    HIST.juntar(pid, m)
                HIST.gravar()
        except Exception as e:  # a vigia nunca pode parar o painel
            nota(f"vigia: {type(e).__name__}: {e}")
        time.sleep(60)


def criar_vigia():
    global VIGIA, HIST
    import historico
    import vigia
    estado = os.environ.get("KCU_PAINEL_ESTADO") or PASTA
    VIGIA = vigia.Vigia(os.path.join(estado, "vigia.json"), lambda texto: vigia.discord(ler("avisos.json", {}).get("webhook"), texto), registar)
    HIST = historico.Historico(os.path.join(estado, "historico.json"))


VIGIA = None
HIST = None
GERAL = dispositivos.Gestor(lambda: ler("dispositivos.json", {"dispositivos": []}), registar)


def main():
    global PAGINA, CONTROLO
    criar_vigia()
    with open(os.path.join(PASTA, "pagina.html"), encoding="utf-8") as f:
        PAGINA = f.read()
    if os.path.exists(os.path.join(PASTA, "controlo.html")):
        with open(os.path.join(PASTA, "controlo.html"), encoding="utf-8") as f:
            CONTROLO = f.read()
    threading.Thread(target=vigiar, daemon=True).start()
    s = ThreadingHTTPServer(("127.0.0.1", PORTA), Painel)
    registar(f"Painel ligado ({len(pcs()['pcs'])} PCs, {len(ler('dispositivos.json', {}).get('dispositivos', []))} aparelhos)")
    s.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
