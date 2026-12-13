"""Testes do Painel geral (dispositivos.py): python -m unittest test_dispositivos (sem TV de verdade:
um tv_ctrl.py falso que responde como o verdadeiro)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import dispositivos as dv
import painel

FALSO = r"""
import sys, pathlib
cmd = sys.argv[1:]
pathlib.Path(__file__).with_name("pedidos.txt").open("a").write(" ".join(cmd) + "\n")
modo = pathlib.Path(__file__).with_name("modo.txt").read_text().strip()
if modo == "fora":
    if cmd != ["wake"]:
        sys.stderr.write("RuntimeError: TV nao encontrada na rede (ligada? no WiFi?)\n"); sys.exit(1)
if modo == "erro" or (modo == "falha-wake" and cmd == ["wake"]):
    sys.exit(1)
if cmd == ["wake"]:
    print("Sinal Wake-on-LAN enviado.")
    sys.exit(0)
print("rc = 0")
print("--- respostas ---")
if cmd == ["state"]:
    if modo == "hdmi":
        print('state => {"statetype":"sourceswitch","sourceid":"HDMI4","sourcename":"HDMI4","is_signal":0,"is_lock":0,"hotel_mode":0,"displayname":"HDMI4"}')
    elif modo == "app":
        print('state => {"statetype":"app","name":"YouTube","url":"https://exemplo.invalid/muito/comprido/cortado')
        print('getvolume => {"volume_type":0,"volume_value":17}')
    elif modo in ("espera", "falha-wake"):
        print('state => {"statetype":"fake_sleep_0"}')
print("total: 1")
"""


class PainelGeral(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = pasta.name
        self.script = os.path.join(self.pasta, "tv_ctrl.py")
        with open(self.script, "w", encoding="utf-8") as f:
            f.write(FALSO)
        self.modo("hdmi")
        self.cfg = {"dispositivos": [
            {"id": "tv-sala", "nome": "TV da sala", "tipo": "tv-hisense", "comando": [sys.executable, self.script]},
            {"id": "ar", "nome": "Ar condicionado", "tipo": "em-breve", "icone": "ar"},
            {"id": "Mau/Id", "nome": "x", "tipo": "tv-hisense"},          # id invalido: ignorado
            {"id": "novo", "nome": "Coisa nova", "tipo": "tipo-que-nao-existe"}]}
        self.registos = []
        self.g = dv.Gestor(lambda: self.cfg, self.registos.append)

    def modo(self, m):
        with open(os.path.join(self.pasta, "modo.txt"), "w") as f:
            f.write(m)

    def pedidos(self):
        p = Path(self.pasta) / "pedidos.txt"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def tv(self, esperar=True):
        return next(d for d in self.g.publico(esperar=esperar) if d["id"] == "tv-sala")

    def test_lista_modular_e_ids_validados(self):
        lista = self.g.publico(esperar=True)
        self.assertEqual([d["id"] for d in lista], ["tv-sala", "ar", "novo"])
        ar = lista[1]
        self.assertEqual((ar["estado"], ar["acoes"], ar["icone"]), ("em-breve", [], "ar"))
        self.assertEqual(lista[2]["estado"], "em-breve")                    # tipo desconhecido: so o lugar marcado

    def test_tv_em_hdmi_sem_sinal(self):
        tv = self.tv()
        self.assertEqual(tv["estado"], "ligado")
        self.assertEqual(tv["linhas"], [{"r": "Entrada", "v": "HDMI4 · sem sinal"}])
        self.assertEqual([a["id"] for a in tv["acoes"]], ["voldown", "volup", "mute", "inicio", "ligar", "desligar"])
        self.assertEqual([a["id"] for a in tv["acoes"] if not a["ativa"]], ["ligar"])
        self.assertTrue(tv["acoes"][-1]["confirmar"])                       # desligar pede confirmacao

    def test_tv_em_app_com_volume_e_json_cortado(self):
        self.modo("app")
        self.assertEqual(self.tv()["linhas"], [{"r": "Entrada", "v": "App YouTube"}, {"r": "Volume", "v": "17"}])

    def test_tv_fora_da_rede_ou_em_espera_so_pode_ligar(self):
        for m in ("fora", "espera"):
            self.g = dv.Gestor(lambda: self.cfg)
            self.modo(m)
            tv = self.tv()
            self.assertEqual(tv["estado"], "desligado", m)
            self.assertEqual([a["id"] for a in tv["acoes"] if a["ativa"]], ["ligar"], m)

    def test_ligar_envia_wake_sem_marcar_tv_ligada(self):
        self.modo("fora")
        self.assertEqual(self.tv()["estado"], "desligado")
        pedido = Mock(path="/geral/tv-sala/ligar", headers={"Host": "painel.example",
                      "Origin": "http://painel.example", "X-Painel-Token": "token-sintetico"})
        pedido.quem.return_value = "ensaio"
        with patch.object(painel, "GERAL", self.g), patch.object(painel, "TOKEN", "token-sintetico"):
            painel.Painel.do_POST(pedido)
            pedido.responder.assert_called_once_with(204, b"")
            painel.Painel.do_POST(pedido)
            self.assertEqual(pedido.responder.call_args.args[0], 409)  # requer nova leitura
        self.assertEqual(self.pedidos(), ["state", "wake"])
        self.assertEqual(self.registos, ["TV da sala: sinal Wake-on-LAN enviado"])
        self.assertEqual(self.tv()["estado"], "desligado")

    def test_ligar_recusa_sem_estado_desligado_recente(self):
        self.assertEqual(self.g.agir("tv-sala", "ligar")[0], 409)
        self.assertEqual(self.pedidos(), [])
        for modo, estado in (("hdmi", "ligado"), ("erro", "desconhecido"), ("espera", "desligado")):
            with self.subTest(modo=modo):
                self.g = dv.Gestor(lambda: self.cfg)
                self.modo(modo)
                agora = time.time()
                with patch.object(dv.time, "time", return_value=agora):
                    self.assertEqual(self.tv()["estado"], estado)
                with patch.object(dv.time, "time", return_value=agora + (31 if estado == "desligado" else 0)):
                    with patch.object(dv.threading, "Thread"):
                        self.assertFalse(next(a["ativa"] for a in self.tv(esperar=False)["acoes"] if a["id"] == "ligar"))
                        self.assertEqual(self.g.agir("tv-sala", "ligar")[0], 409)
        self.assertEqual(self.pedidos(), ["state"] * 3)

    def test_falha_do_wake_nao_regista_sucesso(self):
        self.modo("falha-wake")
        self.assertEqual(self.tv()["estado"], "desligado")
        self.assertEqual(self.g.agir("tv-sala", "ligar")[0], 502)
        self.assertEqual(self.pedidos(), ["state", "wake"])
        self.assertEqual(self.registos, [])

    def test_sem_comando_instalado_fica_por_configurar(self):
        self.cfg["dispositivos"][0]["comando"] = [sys.executable, os.path.join(self.pasta, "nao-existe.py")]
        tv = self.tv()
        self.assertEqual((tv["estado"], tv["acoes"]), ("por-configurar", []))
        self.assertEqual(self.g.agir("tv-sala", "volup")[0], 404)

    def test_acoes_so_as_da_lista(self):
        self.assertEqual(self.g.agir("tv-sala", "volup"), (204, ""))
        self.assertEqual(self.g.agir("tv-sala", "inicio"), (204, ""))
        self.assertEqual(self.g.agir("tv-sala", "rm -rf"), (404, "Aparelho ou ação desconhecidos."))
        self.assertEqual(self.g.agir("ar", "volup")[0], 404)
        self.assertEqual(self.g.agir("nao-ha", "volup")[0], 404)
        self.assertEqual(self.pedidos(), ["volup", "key KEY_HOME"])
        self.assertEqual(self.registos, ["TV da sala: volume subido", "TV da sala: ecrã inicial"])

    def test_acao_com_tv_fora_da_erro_claro(self):
        self.modo("fora")
        self.assertEqual(self.g.agir("tv-sala", "mute"), (502, "TV da sala: desligada."))
        self.assertEqual(self.registos, [])

    def test_estado_por_tras_nao_faz_esperar(self):
        t = time.time()
        tv = self.tv(esperar=False)
        self.assertLess(time.time() - t, 0.5)
        self.assertEqual(tv["estado"], "a-ler")
        self.assertFalse(next(a["ativa"] for a in tv["acoes"] if a["id"] == "ligar"))
        for _ in range(100):
            time.sleep(0.05)
            if self.tv(esperar=False)["estado"] != "a-ler":
                break
        self.assertEqual(self.tv(esperar=False)["estado"], "ligado")
        n = len(self.pedidos())
        self.tv(esperar=False)
        self.assertEqual(len(self.pedidos()), n)                            # dentro da validade: nao volta a perguntar

    def test_config_do_repositorio_sem_dados_da_rede(self):
        aqui = Path(__file__).resolve().parent
        config = (aqui / "dispositivos.exemplo.json").read_text(encoding="utf-8")
        texto = config + (aqui / "dispositivos.py").read_text(encoding="utf-8")
        import re
        self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", texto))          # sem IP
        self.assertIsNone(re.search(r"([0-9a-f]{2}[:-]){5}[0-9a-f]{2}", texto, re.I))  # sem MAC
        self.assertNotIn("ts.net", texto)
        ids = [d["id"] for d in json.loads(config)["dispositivos"]]
        self.assertEqual(ids[0], "tv-sala")


if __name__ == "__main__":
    unittest.main()
