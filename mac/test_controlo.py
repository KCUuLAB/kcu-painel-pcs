"""Testes do controlo do Mac sem Mac: validacao e regras de acesso das rotas /rato e /teclado (CoreGraphics trocado)."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import controlo_mac as C  # noqa: E402
import kcu_ecra_mac as K  # noqa: E402


class Validar(unittest.TestCase):
    def test_rato(self):
        self.assertEqual(C.validar_rato({"tipo": "clicar", "x": 0.5, "y": 2}), {"tipo": "clicar", "x": 0.5, "y": 1.0})
        self.assertEqual(C.validar_rato({"tipo": "roda", "x": 0, "y": 0, "dy": 999})["dy"], 50)
        self.assertEqual(C.validar_rato({"tipo": "premir", "x": 0, "y": 0, "botao": 1, "cliques": 2}), {"tipo": "premir", "x": 0.0, "y": 0.0, "botao": 1, "cliques": 2})
        self.assertEqual(C.validar_rato({"tipo": "largar", "x": 0, "y": 0, "botao": 7, "cliques": 9})["botao"], 1)
        for mau in ({"tipo": "formatar"}, {"tipo": "clicar", "x": "1; rm"}, {"tipo": "clicar", "x": True}, [], None):
            with self.assertRaises(ValueError):
                C.validar_rato(mau)

    def test_teclado(self):
        self.assertEqual(C.validar_teclado({"texto": "olá ç"}), {"texto": "olá ç"})
        self.assertEqual(C.validar_teclado({"tecla": "C", "mods": ["cmd", "cmd"]}), {"tecla": "c", "mods": ["cmd"]})
        for mau in ({"texto": ""}, {"texto": "x" * 501}, {"tecla": "rm -rf"}, {"tecla": "a", "mods": ["hyper"]}, {"tecla": 1}):
            with self.assertRaises(ValueError):
                C.validar_teclado(mau)
        self.assertEqual((C.TECLAS["a"], C.TECLAS["c"], C.TECLAS["v"], C.TECLAS["."]), (0, 8, 9, 47))


class Rotas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.feitos = []
        cls.p = [mock.patch.object(K, "chave", lambda: "k"), mock.patch.object(K, "controlo_de", lambda: {"100.64.0.1"}),
                 mock.patch.object(K, "registar", lambda t: None),
                 mock.patch.object(C, "rato", lambda d: cls.feitos.append(("rato", C.validar_rato(d))) or C.validar_rato(d)),
                 mock.patch.object(C, "teclado", lambda d: cls.feitos.append(("teclado", d)) or C.validar_teclado(d))]
        for x in cls.p:
            x.start()
        cls.s = K.ThreadingHTTPServer(("127.0.0.1", 0), K.Ecra)
        threading.Thread(target=cls.s.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown()
        for x in cls.p:
            x.stop()

    def pedir(self, rota, corpo, chave="k", de="100.64.0.1"):
        h = {"x-chave": chave, "X-Forwarded-For": "1.2.3.4, " + de, "Content-Type": "application/json"}
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.s.server_port, rota), json.dumps(corpo).encode(), h)
        try:
            return urllib.request.urlopen(r, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code

    def test_so_o_painel_com_a_chave(self):
        self.assertEqual(self.pedir("/rato", {"tipo": "clicar", "x": 0.1, "y": 0.1}), 204)
        self.assertEqual(self.pedir("/rato", {"tipo": "clicar", "x": 0.1, "y": 0.1}, chave="x"), 403)
        self.assertEqual(self.pedir("/rato", {"tipo": "clicar", "x": 0.1, "y": 0.1}, de="100.64.0.9"), 403)  # outro aparelho
        self.assertEqual(self.pedir("/teclado", {"tecla": "rm"}), 400)
        self.assertEqual(self.pedir("/teclado", {"tecla": "c", "mods": ["cmd"]}), 204)
        self.assertEqual(self.pedir("/formatar", {}), 404)

    def test_limite_por_segundo(self):
        with mock.patch.object(K, "dentro_do_limite", lambda maximo=60: False):
            self.assertEqual(self.pedir("/rato", {"tipo": "mover", "x": 0, "y": 0}), 429)


if __name__ == "__main__":
    unittest.main()
