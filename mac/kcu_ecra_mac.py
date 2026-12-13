#!/usr/bin/python3
"""KCU Ecra do Mac (07/12/2026): o mesmo /miniatura e /estado do KCU Janelas, para o Painel dos PCs.

Corre como LaunchAgent na sessao grafica do dono (so ai o macOS deixa capturar o ecra, e so depois de dar a
permissao «Gravacao do ecra» ao python3). Escuta so em 127.0.0.1:3095; entra-se pelo `tailscale serve`.
Corre dentro da app ~/Applications/KCU Ecra.app (osacompile com `do shell script "exec /usr/bin/python3 ...kcu_ecra_mac.py"`,
LSUIElement, codesign ad-hoc): assim a permissao aparece na lista do macOS com o nome «KCU Ecra».
Pede o cabecalho x-chave igual ao de segredo.json (ficheiro 600, ao lado deste). So biblioteca padrao.
"""
import hmac
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import controlo_mac

PASTA = os.path.dirname(os.path.abspath(__file__))
PORTA = 3095
TRAVA = threading.Lock()
CACHE = {}  # largura -> (instante, jpeg)


def chave():
    with open(os.path.join(PASTA, "segredo.json"), encoding="utf-8") as f:
        return json.load(f)["janelas"]


def capturar(w):
    """JPEG do ecra principal com a largura w (160 a 1920); guardado 1 s para varios pedidos seguidos."""
    with TRAVA:
        t, img = CACHE.get(w, (0, b""))
        if time.time() - t < 1 and img:
            return img
        d = tempfile.mkdtemp(prefix="kcu-ecra-")
        f = os.path.join(d, "e.jpg")
        try:
            subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "jpg", f], check=True, timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["/usr/bin/sips", "--resampleWidth", str(w), "-s", "formatOptions", "85" if w >= 1280 else "80" if w >= 800 else "70", f],
                           check=True, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(f, "rb") as g:
                img = g.read()
        finally:
            if os.path.exists(f):
                os.remove(f)
            os.rmdir(d)
        CACHE[w] = (time.time(), img)
        return img


def saida(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout


def estado():
    ncpu = os.cpu_count() or 1
    cpu = sum(float(x) for x in saida(["/bin/ps", "-A", "-o", "%cpu="]).split() if re.fullmatch(r"[\d.]+", x))
    total = int(saida(["/usr/sbin/sysctl", "-n", "hw.memsize"]).strip())
    vm = saida(["/usr/bin/vm_stat"])
    pag = int(re.search(r"page size of (\d+)", vm).group(1))

    def paginas(nome):
        m = re.search(nome + r":\s+(\d+)", vm)
        return int(m.group(1)) if m else 0
    usada = (paginas("Pages active") + paginas("Pages wired down") + paginas("Pages occupied by compressor")) * pag
    arranque = int(re.search(r"sec = (\d+)", saida(["/usr/sbin/sysctl", "-n", "kern.boottime"])).group(1))
    d = os.statvfs("/System/Volumes/Data")
    livre, tot = d.f_bavail * d.f_frsize, d.f_blocks * d.f_frsize
    return {"rede": rede(),
            "disco": {"usado": round(100 * (1 - livre / tot)), "livre_gb": round(livre / 2 ** 30), "total_gb": round(tot / 2 ** 30)},
            "gpu": None, "cpu": round(min(100.0, cpu / ncpu), 1), "memoria": round(100 * usada / total),
            "memoria_total_gb": round(total / 2 ** 30, 1), "ligado_s": int(time.time()) - arranque}


_REDE = {"portas": None, "antes": None}  # portas fisicas (fixas) e a ultima leitura de bytes (para a velocidade)


def rede():
    """Placa por onde vai a internet: tipo (cabo/wifi/vpn), velocidade da ligacao e trafego medio desde a leitura
    anterior (o painel le a cada minuto). None se nao der para saber."""
    try:
        m = re.search(r"interface:\s*(\S+)", saida(["/sbin/route", "-n", "get", "default"]))
        if not m:
            return None
        nome = m.group(1)
        if _REDE["portas"] is None:  # «Hardware Port: Wi-Fi / Device: en1»
            t = saida(["/usr/sbin/networksetup", "-listallhardwareports"])
            _REDE["portas"] = {d: p for p, d in re.findall(r"Hardware Port:\s*(.+)\nDevice:\s*(\S+)", t)}
        porta = _REDE["portas"].get(nome, "")
        tipo = "vpn" if nome.startswith(("utun", "ipsec", "ppp")) else "wifi" if "wi-fi" in porta.lower() else "cabo" if porta else "outro"
        link = None
        mm = re.search(r"media:.*\((\d+)base", saida(["/sbin/ifconfig", nome]))
        if mm:
            link = int(mm.group(1))
        rx = tx = None
        for linha in saida(["/usr/sbin/netstat", "-ibn", "-I", nome]).splitlines():
            c = linha.split()
            if len(c) >= 10 and c[0] == nome and c[2].startswith("<Link#"):
                rx, tx = int(c[6]), int(c[9])
                break
        agora, antes = time.time(), _REDE["antes"]
        _REDE["antes"] = (nome, agora, rx, tx)
        rx_kbs = tx_kbs = None
        if antes and antes[0] == nome and rx is not None and antes[2] is not None and agora - antes[1] > 0.5:
            dt = agora - antes[1]
            rx_kbs, tx_kbs = round(max(0, rx - antes[2]) / dt / 1024), round(max(0, tx - antes[3]) / dt / 1024)
        return {"tipo": tipo, "nome": porta or nome, "link_mbps": link, "rx_kbs": rx_kbs, "tx_kbs": tx_kbs}
    except Exception:
        return None


class Ecra(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, codigo, corpo=b"", tipo="text/plain; charset=utf-8"):
        self.send_response(codigo)
        self.send_header("content-type", tipo)
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        if not hmac.compare_digest(self.headers.get("x-chave", ""), chave()):
            return self.responder(403)
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/miniatura":
            try:
                w = max(160, min(1920, int(urllib.parse.parse_qs(u.query).get("w", ["480"])[0])))
            except ValueError:
                w = 480
            try:
                return self.responder(200, capturar(w), "image/jpeg")
            except Exception:
                return self.responder(503, "sem captura (falta a permissao Gravacao do ecra?)".encode())
        if u.path == "/processos":
            return self.responder(200, json.dumps(lista_processos()).encode(), "application/json")
        if u.path == "/video":
            return self.video(urllib.parse.parse_qs(u.query))
        if u.path == "/estado":
            e = estado()
            e["controlo"] = controlo_mac.acessivel()
            return self.responder(200, json.dumps(e).encode(), "application/json")
        return self.responder(404)

    def video(self, q):
        """Video H.264 (Annex B, um AUD antes de cada imagem) do ecra, ate 60 fps, codificado pelo chip (VideoToolbox).
        Varios a ver ao mesmo tempo partilham o mesmo ffmpeg (DIFUSOR). Acaba quando o painel fecha.
        w x h = tamanho da janela do browser: o ecra virtual do Mac passa a ter esse tamanho (enche sem esticar);
        v = largura maxima do video (qualidade «Leve»)."""
        try:
            w = max(1024, min(2560, int(q.get("w", ["1920"])[0]))) & ~1
            h = max(576, min(1600, int(q.get("h", ["1080"])[0]))) & ~1
            v = max(640, min(2560, int(q.get("v", [str(w)])[0])))
            fps = max(10, min(60, int(q.get("fps", ["60"])[0])))
        except ValueError:
            return self.responder(400)
        try:
            c = DIFUSOR.entrar((w, h), v, fps)
        except OSError:
            return self.responder(503, "sem ffmpeg".encode())
        try:
            self.send_response(200)
            self.send_header("content-type", "video/h264")
            self.send_header("cache-control", "no-store")
            self.end_headers()  # sem content-length: o video vai ate fechar a ligacao
            while True:
                au = c["fila"].get(timeout=10)
                if au is None:  # o ffmpeg parou: o browser volta a ligar
                    break
                self.wfile.write(au)
        except (OSError, queue.Empty):  # o painel (ou o browser) fechou, ou nada chegou em 10 s
            pass
        finally:
            DIFUSOR.sair(c)
            self.close_connection = True

    def do_POST(self):
        """/rato e /teclado: so com a chave E vindos do servidor do painel (controlo.json); limite e registo."""
        u = urllib.parse.urlsplit(self.path).path
        if u not in ("/rato", "/teclado", "/terminar"):
            return self.responder(404)
        de = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        if not hmac.compare_digest(self.headers.get("x-chave", ""), chave()) or de not in controlo_de():
            registar("recusado %s de %s" % (u, de or "?"))
            return self.responder(403)
        if not dentro_do_limite():
            return self.responder(429)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 4000:
            return self.responder(413)
        if u == "/terminar":
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
                r = terminar(str(d.get("nome") or ""), bool(d.get("forcar")))
            except ValueError as ex:
                return self.responder(400, str(ex).encode())
            registar("terminar %s (%s): %d processos, restam %d" % (d.get("nome"), "forcado" if d.get("forcar") else "normal",
                                                                   r["havia"], r["restam"]))
            if not r["havia"]:
                return self.responder(404, "esse programa nao esta aberto".encode())
            return self.responder(200, json.dumps(r).encode(), "application/json")
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
            r = controlo_mac.rato(d) if u == "/rato" else controlo_mac.teclado(d)
        except ValueError as ex:
            return self.responder(400, str(ex).encode())
        except Exception as ex:
            registar("erro %s: %s" % (u, type(ex).__name__))
            return self.responder(500)
        if u == "/teclado" or r.get("tipo") not in ("mover", "arrastar"):  # o mover e muito: nao entra no registo
            registar("%s %s" % (u, r.get("tipo") or r.get("tecla") or ("texto de %s letras" % r.get("texto"))))
        return self.responder(204)


# ---- processos pesados (Painel dos PCs, 08/12; conselho 20261208-013105)
# So os do utilizador, sem os protegidos; CPU em % do Mac inteiro medido durante 1 s (como no Windows); memoria aproximada.
PROTEGIDOS = {"kernel_task", "launchd", "windowserver", "loginwindow", "finder", "dock", "systemuiserver", "controlcenter",
              "notificationcenter", "tailscale", "tailscaled", "io.tailscale.ipn.macsys.network-extension", "sshd", "ffmpeg",
              "kcu-ecra-virtual", "kcu ecra", "applet", "coreaudiod", "cfprefsd", "distnoted", "usernoted", "trustd",
              "securityd", "secd", "mds", "mds_stores", "mdworker_shared", "universalaccessd", "talagentd", "sharingd",
              "useractivityd", "bash", "zsh", "sh", "login", "ollama"}


def _nome(comando):
    return os.path.basename(comando.rstrip("/")) or comando


def _protegido(nome, args=""):
    n = nome.lower()
    return n in PROTEGIDOS or "kcu_ecra" in args or "kcu-ecra" in args or "hermes" in args


def _ps():
    """{pid: (nome, tempo de cpu em s, memoria em bytes)} dos processos do utilizador que se podem mostrar."""
    out = subprocess.run(["/bin/ps", "-x", "-U", str(os.getuid()), "-o", "pid=,time=,rss=,args="],
                         capture_output=True, text=True, timeout=10).stdout
    com = subprocess.run(["/bin/ps", "-x", "-U", str(os.getuid()), "-o", "pid=,comm="],
                         capture_output=True, text=True, timeout=10).stdout
    nomes = {}
    for linha in com.splitlines():
        p = linha.strip().split(None, 1)
        if len(p) == 2 and p[0].isdigit():
            nomes[int(p[0])] = _nome(p[1])
    r = {}
    for linha in out.splitlines():
        p = linha.strip().split(None, 3)
        if len(p) < 3 or not p[0].isdigit() or int(p[0]) == os.getpid():
            continue
        pid, args = int(p[0]), (p[3] if len(p) > 3 else "")
        nome = nomes.get(pid) or _nome(args.split(" ")[0])
        if _protegido(nome, args):
            continue
        m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", p[1])  # [h:]m:s.cc
        if not m:
            continue
        s = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        r[pid] = (nome, s, int(p[2]) * 1024)
    return r


def lista_processos():
    ncpu = os.cpu_count() or 1
    a = _ps()
    time.sleep(1)
    b = _ps()
    grupos = {}
    for pid, (nome, s1, mem) in b.items():
        s0 = a.get(pid, (nome, s1, 0))[1]
        g = grupos.setdefault(nome.lower(), [nome, 0.0, 0, 0])
        g[1] += max(0.0, s1 - s0) / ncpu * 100
        g[2] += mem
        g[3] += 1
    v = list(grupos.values())
    escolhidos = sorted(v, key=lambda g: -g[1])[:5]
    for g in sorted(v, key=lambda g: -g[2])[:5]:
        if g not in escolhidos:
            escolhidos.append(g)
    return {"processos": [{"nome": n, "cpu": round(min(100.0, c), 1), "mem_mb": m // 1048576, "n": k} for n, c, m, k in escolhidos]}


def terminar(nome, forcar=False):
    """Fecha um programa (todos os processos com esse nome): SIGTERM (normal) ou SIGKILL (forcar); espera ate 3 s."""
    import signal
    if not nome or len(nome) > 100 or "/" in nome or _protegido(nome):
        raise ValueError("programa protegido ou nome invalido")
    alvo = nome.lower()
    pids = [p for p, (n, _, _) in _ps().items() if n.lower() == alvo]
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL if forcar else signal.SIGTERM)
        except OSError:
            pass
    fim = time.time() + 3
    restam = pids
    while restam and time.time() < fim:
        time.sleep(0.25)
        vivos = _ps()
        restam = [p for p in pids if p in vivos]
    return {"havia": len(pids), "restam": len(restam), "forcado": forcar}


def controlo_de():
    """Enderecos (Tailscale) que podem mandar rato/teclado: so o servidor do painel."""
    try:
        with open(os.path.join(PASTA, "controlo.json"), encoding="utf-8") as f:
            return set(json.load(f).get("de") or [])
    except (OSError, ValueError):
        return set()


_janela = {"t": 0, "n": 0}


def dentro_do_limite(maximo=60):
    agora = int(time.time())
    with TRAVA_LIMITE:
        if _janela["t"] != agora:
            _janela.update(t=agora, n=0)
        _janela["n"] += 1
        return _janela["n"] <= maximo


def registar(texto):
    try:
        with open(os.path.join(PASTA, "controlo.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + texto + "\n")
    except OSError:
        pass


TRAVA_LIMITE = threading.Lock()
FFMPEG = "/opt/homebrew/bin/ffmpeg"
AUD = b"\x00\x00\x01\x09"


def e_chave(au):
    """A imagem tem SPS (7) ou IDR (5): quem chega agora pode comecar a ver aqui."""
    i = au.find(b"\x00\x00\x01")
    while 0 <= i < len(au) - 3:
        if au[i + 3] & 31 in (5, 7):
            return True
        i = au.find(b"\x00\x00\x01", i + 3)
    return False


def tamanho_ecra():
    """(largura, altura) em pixeis do ecra principal."""
    import ctypes
    import ctypes.util
    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayPixelsWide.restype = cg.CGDisplayPixelsHigh.restype = ctypes.c_size_t
    cg.CGDisplayPixelsWide.argtypes = cg.CGDisplayPixelsHigh.argtypes = [ctypes.c_uint32]
    d = cg.CGMainDisplayID()
    return cg.CGDisplayPixelsWide(d), cg.CGDisplayPixelsHigh(d)


def pedir_ecra(w, h, espera=8):
    """Pede ao ecra virtual (kcu-ecra-virtual le ecra-virtual.json de segundo a segundo) o tamanho w x h e espera que
    o Mac o tenha. Sem o ecra virtual a correr, desiste ao fim de `espera` s e grava o que houver."""
    try:
        if tamanho_ecra() == (w, h):
            return
    except OSError:
        return
    f = os.path.join(PASTA, "ecra-virtual.json")
    with open(f + ".tmp", "w", encoding="utf-8") as g:
        json.dump({"w": w, "h": h}, g)
    os.replace(f + ".tmp", f)
    fim = time.time() + espera
    while time.time() < fim:
        time.sleep(0.25)
        if tamanho_ecra() == (w, h):
            time.sleep(1)  # o espelho para o ecra do HDMI acaba de assentar
            return


class Difusor:
    """Um so ffmpeg para todos os que estao a ver (antes, um segundo separador fechava o video do primeiro e os
    dois ficavam a cortar-se). Cada um comeca na proxima imagem completa; quem se atrasa recomeca na seguinte.
    Sem ninguem a ver, o ffmpeg para."""

    def __init__(self, args=None, ecra=None):
        self.args = args or args_video
        self.ecra = ecra or pedir_ecra
        self.trava = threading.Lock()
        self.clientes = []
        self.p = None
        self.tam = None

    def entrar(self, tam, v, fps):
        """tam = (largura, altura) do ecra virtual pedido; outro tamanho recomeca o video para todos (o ultimo manda)."""
        c = {"fila": queue.Queue(maxsize=120), "espera": True}
        with self.trava:
            vivo = self.p is not None and self.p.poll() is None
            if not vivo or self.tam != (tam, v):
                if vivo:
                    self.p.kill()  # o leitor dele ja nao e o self.p: nao fecha o video a quem esta a ver
                self.ecra(*tam)  # o ecra muda primeiro: o ffmpeg grava o tamanho que houver quando arranca
                with open(os.path.join(PASTA, "video.log"), "ab") as erros:  # o filho fica com a sua copia
                    self.p = subprocess.Popen(self.args(v, fps), stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                              stderr=erros, bufsize=0)
                threading.Thread(target=self._ler, args=(self.p,), daemon=True).start()
                self.tam = (tam, v)
                for o in self.clientes:
                    o["espera"] = True  # o video novo comeca numa imagem completa
            self.clientes.append(c)
        return c

    def sair(self, c):
        with self.trava:
            if c in self.clientes:
                self.clientes.remove(c)
            if not self.clientes and self.p:
                self.p.kill()
                self.p = None

    def _ler(self, p):
        buf = b""
        try:
            while True:
                b = os.read(p.stdout.fileno(), 262144)
                if not b:
                    break
                buf += b
                ini = buf.find(AUD)
                if ini < 0:
                    buf = buf[-3:]
                    continue
                while True:
                    fim = buf.find(AUD, ini + 4)
                    if fim < 0:
                        break
                    self._dar(buf[ini:fim], p)
                    ini = fim
                buf = buf[ini:]
        except OSError:
            pass
        p.wait()
        with self.trava:
            if self.p is p:  # morreu sozinho com gente a ver: fecha-lhes o video (os browsers voltam a ligar)
                self.p = None
                for c in self.clientes:
                    c["fila"].put(None)

    def _dar(self, au, p=None):
        chave = e_chave(au)
        with self.trava:
            if p is not None and p is not self.p:  # restos do video antigo (tamanho trocado): nao se misturam
                return
            clientes = list(self.clientes)
        for c in clientes:
            if c["espera"]:
                if not chave:
                    continue
                c["espera"] = False
            try:
                c["fila"].put_nowait(au)
            except queue.Full:  # este nao acompanha: deita fora o que tem e recomeca na proxima imagem completa
                while not c["fila"].empty():
                    c["fila"].get_nowait()
                c["espera"] = True


DIFUSOR = None  # criado no arranque (precisa de args_video)


def args_video(w, fps):
    """ffmpeg: captura do ecra 0 (com o cursor) -> H.264 pelo chip, sem imagens B, uma imagem completa por segundo
    (o browser recupera depressa), AUD antes de cada imagem (a pagina separa as imagens por ele)."""
    return [FFMPEG, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay",
            "-f", "avfoundation", "-capture_cursor", "1", "-pixel_format", "nv12", "-framerate", str(fps), "-i", "0:none",
            # so reduz, nunca aumenta (o ecra do Mac e 1280x720: aumentado aqui e outra vez no browser ficava mole)
            # fps=: o ecra virtual entrega ~120 imagens/s mesmo pedindo 60
            "-vf", f"fps={fps},scale=w='min(iw,{w})':h=-2:flags=lanczos", "-pix_fmt", "nv12",
            "-c:v", "h264_videotoolbox", "-realtime", "1", "-prio_speed", "1", "-profile:v", "high",
            "-b:v", "12M", "-maxrate", "20M", "-bufsize", "6M", "-g", str(fps), "-bf", "0",
            "-bsf:v", "h264_metadata=aud=insert", "-flush_packets", "1", "-f", "h264", "-"]

DIFUSOR = Difusor()

if __name__ == "__main__":
    if not controlo_mac.acessivel():
        controlo_mac.pedir_acesso()  # pede a Acessibilidade uma vez: a app aparece na lista para o dono ligar
    ThreadingHTTPServer(("127.0.0.1", PORTA), Ecra).serve_forever()
