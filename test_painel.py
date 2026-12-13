"""Testes do Painel Total (PCs e rotas do Painel geral): python -m unittest test_painel (sem rede de verdade; um KCU Janelas falso)."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
CHAVE = "chave-de-teste-1234567890"
PEDIDOS = []


class JanelasFalso(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _ok(self):
        PEDIDOS.append((self.command, self.path, self.headers.get("x-chave")))
        return self.headers.get("x-chave") == CHAVE

    def do_GET(self):
        if self.path == "/estado" and self._ok():
            b = b'{"cpu": 12.5, "memoria": 40, "memoria_total_gb": 32.0, "ligado_s": 3600}'
            self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
        elif self.path.startswith("/video") and self._ok():  # video sem tamanho: vai ate fechar
            self.send_response(200); self.end_headers(); self.wfile.write(b"\x00\x00\x00\x01\x09\xf0" * 50); self.close_connection = True
        elif self.path == "/processos" and self._ok():
            b = b'{"processos": [{"nome": "chrome", "cpu": 12.5, "mem_mb": 900, "n": 14}]}'
            self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
        elif self.path.startswith("/miniatura") and self._ok():
            self.send_response(200); self.send_header("content-length", "4"); self.end_headers(); self.wfile.write(b"\xff\xd8JP")
        else:
            self.send_response(403); self.send_header("content-length", "0"); self.end_headers()

    def do_POST(self):
        if self.path == "/terminar" and self._ok():
            pedido = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
            PEDIDOS.append(("corpo", pedido))
            b = json.dumps({"havia": 2, "restam": 0, "forcado": pedido.get("forcar", False)}).encode()
            self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
            return
        self.send_response(204 if self._ok() else 403); self.send_header("content-length", "0"); self.end_headers()


def servir(classe):
    s = ThreadingHTTPServer(("127.0.0.1", 0), classe)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class Painel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.mkdtemp()
        cls.falso = servir(JanelasFalso)
        url_falso = f"http://127.0.0.1:{cls.falso.server_port}"
        with open(os.path.join(cls.pasta, "pcs.json"), "w", encoding="utf-8") as f:
            json.dump({"difusao": "127.255.255.255", "aparelhos": {"100.64.0.9": "PC de jogos"}, "pcs": [
                {"id": "trabalho", "nome": "PC de trabalho", "tailscale": "kcu", "mac": "02:00:00:00:00:01",
                 "janelas": url_falso, "energia": True, "abrir": "https://exemplo.invalid/ecra", "abrir_com_chave": True},
                {"id": "mac", "nome": "Mac mini", "tailscale": "mac", "abrir": "https://exemplo.invalid/vnc"}]}, f)
        with open(os.path.join(cls.pasta, "dispositivos.json"), "w", encoding="utf-8") as f:  # TV sem controlo instalado
            json.dump({"dispositivos": [{"id": "tv-sala", "nome": "TV da sala", "tipo": "tv-hisense", "comando": ["/nao/existe"]}]}, f)
        with open(os.path.join(cls.pasta, "chaves.json"), "w", encoding="utf-8") as f:
            json.dump({"trabalho": CHAVE}, f)
        with open(os.path.join(AQUI, "pagina.html"), encoding="utf-8") as f, \
                open(os.path.join(cls.pasta, "pagina.html"), "w", encoding="utf-8") as g:
            g.write(f.read())
        os.environ["KCU_PAINEL_PASTA"] = cls.pasta
        import importlib
        import painel
        cls.p = importlib.reload(painel)
        cls.p.PAGINA = open(os.path.join(cls.pasta, "pagina.html"), encoding="utf-8").read()
        cls.srv = servir(cls.p.Painel)
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.ts = mock.patch.object(cls.p, "tailscale_online", lambda: {"kcu": (True, ""), "mac": (False, "")})
        cls.ts.start()

    @classmethod
    def tearDownClass(cls):
        cls.ts.stop()
        cls.srv.shutdown(); cls.falso.shutdown()

    def pedir(self, caminho, metodo="GET", login=True, token=None, origem=None, xff=None):
        h = {"X-Forwarded-For": xff} if xff else {}
        if login:
            h["Tailscale-User-Login"] = "dono@exemplo.invalid"
        if token:
            h["X-Painel-Token"] = token
        if origem:
            h["Origin"] = origem
        req = urllib.request.Request(self.base + caminho, method=metodo, headers=h, data=b"" if metodo == "POST" else None)

        class SemSeguir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        try:
            r = urllib.request.build_opener(SemSeguir).open(req, timeout=5)
            return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def origem(self):
        return "https://127.0.0.1:" + str(self.srv.server_port)

    def test_painel_geral(self):
        st, corpo, _ = self.pedir("/api/geral")
        d = json.loads(corpo)["dispositivos"]
        self.assertEqual((st, [(x["id"], x["estado"]) for x in d]), (200, [("tv-sala", "por-configurar")]))
        self.assertEqual(d[0]["acoes"], [])
        self.assertEqual(self.pedir("/geral/ar/ligar", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)
        self.assertNotIn(b"/nao/existe", corpo)                                   # o comando nunca vai para a pagina
        self.assertEqual(self.pedir("/api/geral", login=False)[0], 403)
        self.assertEqual(self.pedir("/geral/tv-sala/volup", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)  # nao instalado
        self.assertEqual(self.pedir("/geral/tv-sala/volup", "POST", origem=self.origem())[0], 403)                      # sem token
        self.assertEqual(self.pedir("/geral/tv-sala/x/y", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)
        st, corpo, _ = self.pedir("/")
        self.assertIn(b"<title>Painel Total</title>", corpo)
        self.assertIn(b'data-vista="geral"', corpo)

    def test_sem_tailscale_e_recusado(self):
        for c in ("/", "/api/painel", "/imagem/trabalho", "/abrir/trabalho", "/fontes/X.woff2"):
            self.assertEqual(self.pedir(c, login=False)[0], 403, c)

    def test_aparelho_com_etiqueta_so_pelo_endereco_da_lista(self):
        self.assertEqual(self.pedir("/api/painel", login=False, xff="100.64.0.9")[0], 200)
        self.assertEqual(self.pedir("/api/painel", login=False, xff="100.64.0.10")[0], 403)
        # o tailscale serve acrescenta o endereco real no fim: um falso a frente nao serve
        self.assertEqual(self.pedir("/api/painel", login=False, xff="100.64.0.9, 100.64.0.10")[0], 403)
        self.assertEqual(self.pedir("/desligar/trabalho", "POST", login=False, xff="100.64.0.9", token="errado", origem=self.origem())[0], 403)

    def test_pagina_leva_o_token_e_lista_nao_tem_chaves(self):
        s, corpo, _ = self.pedir("/")
        self.assertEqual(s, 200)
        self.assertIn(self.p.TOKEN.encode(), corpo)
        s, corpo, _ = self.pedir("/api/painel")
        self.assertNotIn(CHAVE.encode(), corpo)
        lista = json.loads(corpo)["pcs"]
        self.assertEqual([(x["id"], x["estado"]) for x in lista], [("trabalho", "ligado"), ("mac", "desligado")])
        self.assertTrue(lista[0]["pode_desligar"])
        self.assertFalse(lista[1]["pode_desligar"] or lista[1]["pode_ligar"])

    def test_imagem_passa_pelo_servidor_com_a_chave(self):
        s, corpo, h = self.pedir("/imagem/trabalho")
        self.assertEqual((s, corpo, h["content-type"]), (200, b"\xff\xd8JP", "image/jpeg"))
        self.assertEqual(self.pedir("/imagem/mac")[0], 404)

    def test_post_sem_token_ou_origem_errada_e_recusado(self):
        n = len(PEDIDOS)
        self.assertEqual(self.pedir("/desligar/trabalho", "POST")[0], 403)
        self.assertEqual(self.pedir("/desligar/trabalho", "POST", token="errado", origem=self.origem())[0], 403)
        self.assertEqual(self.pedir("/desligar/trabalho", "POST", token=self.p.TOKEN, origem="https://mau.invalid")[0], 403)
        self.assertEqual(self.pedir("/desligar/trabalho", "POST", login=False, token=self.p.TOKEN, origem=self.origem())[0], 403)
        self.assertEqual(len(PEDIDOS), n)  # nada chegou ao PC

    def test_desligar_e_cancelar_chegam_ao_pc_com_a_chave(self):
        for acao, rota in (("desligar", "/desligar"), ("cancelar", "/cancelar-desligar"), ("reiniciar", "/reiniciar"),
                          ("suspender", "/suspender"), ("bloquear", "/bloquear")):
            self.assertEqual(self.pedir(f"/{acao}/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            self.assertEqual(PEDIDOS[-1], ("POST", rota, CHAVE))
        # o Mac nao tem energia
        for acao in ("desligar", "reiniciar", "suspender", "bloquear"):
            self.assertEqual(self.pedir(f"/{acao}/mac", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)

    def test_sem_suspender_recusa_so_o_suspender(self):
        cfg = json.load(open(os.path.join(self.pasta, "pcs.json"), encoding="utf-8"))
        cfg["pcs"][0]["sem_suspender"] = True
        json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))
        try:
            self.assertEqual(self.pedir("/suspender/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)
            self.assertEqual(self.pedir("/bloquear/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            pc = [x for x in json.loads(self.pedir("/api/painel")[1])["pcs"] if x["id"] == "trabalho"][0]
            self.assertFalse(pc["pode_suspender"])
        finally:
            del cfg["pcs"][0]["sem_suspender"]
            json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))

    def test_fluxo_manda_imagens_seguidas_pelo_servidor(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        c.request("GET", "/fluxo/trabalho?w=640", headers={"Tailscale-User-Login": "dono@exemplo.invalid"})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn("multipart/x-mixed-replace", r.getheader("content-type"))
        dados = b""
        while dados.count(b"--kcuquadro") < 2:
            dados += r.read1(4096)
        c.close()
        import time
        for _ in range(60):  # o servidor so percebe que o browser saiu na escrita seguinte
            if self.p.FLUXOS._value == 6:
                break
            time.sleep(0.05)
        self.assertIn(b"Content-Type: image/jpeg", dados)
        self.assertEqual(PEDIDOS[-1][2], CHAVE)                       # a chave so vai do servidor ao PC
        self.assertIn("/miniatura?w=640", PEDIDOS[-1][1])
        self.assertEqual(self.pedir("/fluxo/trabalho", login=False)[0], 403)
        self.assertEqual(self.pedir("/fluxo/naoexiste")[0], 404)

    def test_controlo_so_nos_pcs_com_controlo(self):
        self.assertEqual(self.pedir("/controlo/trabalho")[0], 404)
        self.assertEqual(self.pedir("/rato/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)
        cfg = json.load(open(os.path.join(self.pasta, "pcs.json"), encoding="utf-8"))
        cfg["pcs"][0]["controlo"] = True
        json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))
        self.p.CONTROLO = "<p>__NOME__ __ID__ __TOKEN__</p>"
        try:
            st, corpo, _ = self.pedir("/controlo/trabalho")
            self.assertEqual(st, 200)
            self.assertIn(self.p.TOKEN.encode(), corpo)
            self.assertNotIn(CHAVE.encode(), corpo)                    # a chave do PC nunca vai na pagina
            self.assertEqual(self.pedir("/controlo/trabalho", login=False)[0], 403)
            self.assertEqual(self.pedir("/rato/trabalho", "POST", token="errado", origem=self.origem())[0], 403)
            self.assertEqual(self.pedir("/rato/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            self.assertEqual(PEDIDOS[-1], ("POST", "/rato", CHAVE))
            self.assertEqual(self.pedir("/teclado/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            self.assertEqual(PEDIDOS[-1], ("POST", "/teclado", CHAVE))
        finally:
            del cfg["pcs"][0]["controlo"]
            json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))

    def test_video_so_nos_pcs_com_video_e_passa_tal_e_qual(self):
        self.assertEqual(self.pedir("/video/trabalho")[0], 404)
        cfg = json.load(open(os.path.join(self.pasta, "pcs.json"), encoding="utf-8"))
        cfg["pcs"][0]["video"] = True
        json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))
        try:
            self.assertEqual(self.pedir("/video/trabalho", login=False)[0], 403)
            self.assertEqual(self.pedir("/video/trabalho?w=abc")[0], 400)
            st, corpo, cab = self.pedir("/video/trabalho?w=99999&fps=500")
            self.assertEqual((st, cab["content-type"]), (200, "video/h264"))
            self.assertEqual(corpo, b"\x00\x00\x00\x01\x09\xf0" * 50)
            self.assertEqual(PEDIDOS[-1], ("GET", "/video?w=2560&h=1080&v=2560&fps=60", CHAVE))  # limites; chave so daqui
            self.pedir("/video/trabalho?w=1908&h=845&v=1280")
            self.assertEqual(PEDIDOS[-1][1], "/video?w=1908&h=845&v=1280&fps=60")
        finally:
            del cfg["pcs"][0]["video"]
            json.dump(cfg, open(os.path.join(self.pasta, "pcs.json"), "w", encoding="utf-8"))

    def test_historico_no_painel_e_24_h(self):
        import tempfile, time
        import historico
        antes, self.p.HIST = self.p.HIST, historico.Historico(os.path.join(tempfile.mkdtemp(), "h.json"))
        try:
            self.p.HIST.juntar("trabalho", {"cpu": 12.5, "memoria": 40}, agora=time.time())
            pc = json.loads(self.pedir("/api/painel")[1])["pcs"][0]
            self.assertEqual((len(pc["hist"]["cpu"]), pc["hist"]["cpu"][-1], pc["hist"]["mem"][-1]), (48, 12.5, 40.0))
            st, corpo, _ = self.pedir("/api/historico/trabalho")
            self.assertEqual((st, len(json.loads(corpo)["disco"])), (200, 96))
            self.assertEqual(self.pedir("/api/historico/trabalho", login=False)[0], 403)
            self.assertEqual(self.pedir("/api/historico/naoexiste")[0], 404)
        finally:
            self.p.HIST = antes

    def test_app_do_telemovel(self):
        import shutil
        shutil.copy(os.path.join(AQUI, "icone-192.png"), self.pasta)
        st, corpo, cab = self.pedir("/manifest.webmanifest")
        m = json.loads(corpo)
        self.assertEqual((st, m["display"], m["start_url"], m["scope"]), (200, "standalone", "/", "/"))
        self.assertIn("manifest+json", cab["content-type"])
        st, corpo, cab = self.pedir("/sw.js")
        self.assertEqual(st, 200)
        self.assertNotIn(b"fetch", corpo)                                         # nao interceta pedidos nem guarda nada
        st, corpo, _ = self.pedir("/icone-192.png")
        self.assertEqual((st, corpo[:4]), (200, b"\x89PNG"))
        self.assertEqual(self.pedir("/icone-512.png")[0], 404)                    # falta na pasta de teste: 404, sem erro
        for c in ("/manifest.webmanifest", "/sw.js", "/icone-192.png"):
            self.assertEqual(self.pedir(c, login=False)[0], 403, c)              # o mesmo login do resto do painel

    def test_processos_e_fechar_um_programa(self):
        st, corpo, _ = self.pedir("/processos/trabalho")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(corpo)["processos"][0]["nome"], "chrome")
        self.assertEqual(PEDIDOS[-1], ("GET", "/processos", CHAVE))             # a chave so vai do servidor ao PC
        self.assertEqual(self.pedir("/processos/trabalho", login=False)[0], 403)
        self.assertEqual(self.pedir("/processos/mac")[0], 404)                   # sem agente

        def fechar(corpo, token=None):
            req = urllib.request.Request(self.base + "/terminar/trabalho", method="POST", data=json.dumps(corpo).encode(),
                                         headers={"Tailscale-User-Login": "dono@exemplo.invalid", "X-Painel-Token": token or self.p.TOKEN,
                                                  "Origin": self.origem(), "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, None
        self.assertEqual(fechar({"nome": "chrome"}, token="errado")[0], 403)
        st, r = fechar({"nome": "chrome", "forcar": True, "extra": "x" * 50})
        self.assertEqual((st, r["restam"]), (200, 0))
        self.assertEqual(PEDIDOS[-1], ("corpo", {"nome": "chrome", "forcar": True}))  # so o nome e o forcar seguem
        self.assertIn("chrome", json.loads(self.pedir("/api/painel")[1])["atividade"][0]["texto"])

    def test_cancelar_acao_automatica_e_lista_na_api(self):
        import tempfile
        import vigia
        v = vigia.Vigia(os.path.join(tempfile.mkdtemp(), "v.json"), lambda t: True)
        v.e["auto"]["trabalho:disco"] = {"acao": "limpar", "quando": 2000000000, "nome": "PC de trabalho", "tentativas": 0}
        antes, self.p.VIGIA = self.p.VIGIA, v
        try:
            self.assertEqual(json.loads(self.pedir("/api/painel")[1])["auto"][0]["acao"], "limpar")
            self.assertEqual(self.pedir("/cancelar-auto/trabalho", "POST", token="errado", origem=self.origem())[0], 403)
            self.assertEqual(self.pedir("/cancelar-auto/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            self.assertEqual(json.loads(self.pedir("/api/painel")[1])["auto"], [])
            self.assertEqual(self.pedir("/cancelar-auto/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 404)
            self.assertEqual(self.pedir("/desligar/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
            self.assertEqual(v.e["energia"]["trabalho"]["acao"], "desligar")   # o ligar automatico fica a saber
        finally:
            self.p.VIGIA = antes

    def test_arranca_como_no_servidor_com_python_isolado(self):
        """O servico corre `python3 -I painel.py`: tem de arrancar e responder (a 07/12 o import do vigia partia isto)."""
        import shutil, socket, subprocess, sys, tempfile, time
        d = tempfile.mkdtemp()
        for f in ("painel.py", "vigia.py", "historico.py", "dispositivos.py", "pagina.html", "controlo.html", "icone.svg"):  # os que o instalador copia
            shutil.copy(os.path.join(AQUI, f), d)
        shutil.copy(os.path.join(self.pasta, "pcs.json"), d)
        shutil.copy(os.path.join(AQUI, "dispositivos.exemplo.json"), os.path.join(d, "dispositivos.json"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); porta = s.getsockname()[1]
        amb = dict(os.environ, KCU_PAINEL_PASTA=d, KCU_PAINEL_ESTADO=d, KCU_PAINEL_PORTA=str(porta))
        pr = subprocess.Popen([sys.executable, "-I", os.path.join(d, "painel.py")], env=amb, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(50):
                try:
                    r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{porta}/api/painel", headers={"Tailscale-User-Login": "x"}), timeout=2)
                    self.assertEqual(r.status, 200)
                    break
                except (urllib.error.URLError, ConnectionError):
                    self.assertIsNone(pr.poll(), pr.stderr.read().decode(errors="replace")[-600:] if pr.poll() is not None else "")
                    time.sleep(0.2)
            else:
                self.fail("o painel nao respondeu")
        finally:
            pr.kill(); pr.wait()
    def test_ligar_manda_o_pacote_magico(self):
        with mock.patch.object(self.p, "acordar") as a:
            self.assertEqual(self.pedir("/ligar/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())[0], 204)
        a.assert_called_once_with("02:00:00:00:00:01", "127.255.255.255")

    def test_pacote_magico(self):
        enviados = []

        class S:
            def __init__(self, *a): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def setsockopt(self, *a): pass
            def sendto(self, d, destino): enviados.append((d, destino))
        with mock.patch.object(self.p.socket, "socket", S):
            self.p.acordar("aa-bb-cc-dd-ee-ff", "192.0.2.255")
        d = enviados[0][0]
        self.assertEqual(d, b"\xff" * 6 + bytes.fromhex("aabbccddeeff") * 16)
        self.assertIn(("192.0.2.255", 9), [e[1] for e in enviados])
        with self.assertRaises(ValueError):
            self.p.acordar("aa:bb", "192.0.2.255")

    def test_abrir_redireciona_com_a_chave_no_fragmento(self):
        s, _, h = self.pedir("/abrir/trabalho")
        self.assertEqual((s, h["location"]), (302, "https://exemplo.invalid/ecra#t=" + CHAVE))
        s, _, h = self.pedir("/abrir/mac")
        self.assertEqual(h["location"], "https://exemplo.invalid/vnc")

    def test_metricas_so_dos_pcs_ligados(self):
        lista = json.loads(self.pedir("/api/painel")[1])["pcs"]
        self.assertEqual(lista[0]["metricas"]["cpu"], 12.5)
        self.assertIsNone(lista[1]["metricas"])

    def test_imagem_grande_pede_a_largura_certa(self):
        # procura o pedido em vez de olhar so para o ultimo: o video de outro teste (w=640) pode ainda estar a acabar
        n = len(PEDIDOS)
        self.assertEqual(self.pedir("/imagem/trabalho?w=5000")[0], 200)
        self.assertIn("/miniatura?w=1920", [p[1] for p in PEDIDOS[n:]])
        n = len(PEDIDOS)
        self.assertEqual(self.pedir("/imagem/trabalho?w=abc")[0], 200)
        self.assertIn("/miniatura?w=480", [p[1] for p in PEDIDOS[n:]])

    def test_fontes_nao_saem_da_pasta(self):
        os.makedirs(os.path.join(self.pasta, "fontes"), exist_ok=True)
        with open(os.path.join(self.pasta, "fontes", "Letra-Bold.woff2"), "wb") as f:
            f.write(b"wOF2")
        s, corpo, h = self.pedir("/fontes/Letra-Bold.woff2")
        self.assertEqual((s, corpo, h["content-type"]), (200, b"wOF2", "font/woff2"))
        for mau in ("/fontes/../chaves.json", "/fontes/..%2Fchaves.json", "/fontes/chaves.json", "/fontes/a/b.woff2"):
            self.assertEqual(self.pedir(mau)[0], 404, mau)

    def test_atividade_regista_acoes_sem_dados_pessoais(self):
        with mock.patch.object(self.p, "acordar"):
            self.pedir("/ligar/trabalho", "POST", token=self.p.TOKEN, origem=self.origem())
        atv = json.loads(self.pedir("/api/painel")[1])["atividade"]
        self.assertEqual(atv[0]["texto"], "Sinal para ligar enviado a PC de trabalho")
        self.assertNotIn("dono@", json.dumps(atv))


if __name__ == "__main__":
    unittest.main()
