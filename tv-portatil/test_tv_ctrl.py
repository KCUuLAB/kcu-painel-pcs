import io
import json
import os
import socket
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dispositivos import TVHisense
import tv_ctrl

MAC = "02:00:00:00:00:42"
IP = "192.0.2.42"


class TestDescoberta(unittest.TestCase):
    def test_windows_e_linux_sem_sondas(self):
        fixtures = {
            "win32": (["arp", "-a"], f"  {IP}  02-00-00-00-00-42  dynamic\n"),
            "linux": (["ip", "-4", "neigh", "show"],
                      f"192.0.2.41 dev eth0 FAILED\n{IP} dev eth0 lladdr {MAC} STALE\n"),
        }
        for plataforma, (comando, saida) in fixtures.items():
            with self.subTest(plataforma=plataforma), patch("subprocess.run") as run, \
                    patch("socket.gethostbyname") as dns, patch("socket.socket") as sock:
                run.return_value.stdout = saida
                self.assertEqual(tv_ctrl.descobrir(MAC, None, plataforma), IP)
                self.assertEqual(run.call_args.args[0], comando)
                dns.assert_not_called()
                sock.assert_not_called()

    def test_nome_dinamico_quando_nao_ha_vizinho(self):
        with patch("subprocess.run", side_effect=FileNotFoundError), \
                patch("socket.gethostbyname", side_effect=[IP, "192.0.2.43"]) as dns:
            self.assertEqual(tv_ctrl.descobrir(MAC, "tv.example", "linux"), IP)
            self.assertEqual(tv_ctrl.descobrir(MAC, "tv.example", "linux"), "192.0.2.43")
            dns.assert_called_with("tv.example")

    def test_sem_correspondencia_ou_ambigua(self):
        saidas = [f"{IP} dev eth0 lladdr {MAC} FAILED\n",
                  f"{IP} dev eth0 lladdr {MAC} STALE\n192.0.2.43 dev eth1 lladdr {MAC} REACHABLE\n"]
        for saida, erro in zip(saidas, ("não encontrada", "ambígua")):
            with patch("subprocess.run", return_value=SimpleNamespace(stdout=saida)), \
                    patch("socket.create_connection", return_value=MagicMock()), \
                    self.assertRaisesRegex(tv_ctrl.ErroTV, erro):
                tv_ctrl.descobrir(MAC, None, "linux")

    def test_distingue_endereco_antigo_sem_autenticar(self):
        outro = "192.0.2.43"
        saida = (f"{IP} dev eth0 lladdr {MAC} STALE\n"
                 f"{outro} dev eth0 lladdr {MAC} STALE\n")
        with patch("subprocess.run", return_value=SimpleNamespace(stdout=saida)), \
                patch("socket.create_connection", side_effect=[TimeoutError(), MagicMock()]) as ligar:
            self.assertEqual(tv_ctrl.descobrir(MAC, None, "linux"), outro)
            self.assertEqual([x.args[0][0] for x in ligar.call_args_list], [IP, outro])

    def test_falha_do_comando_nao_finge_tv_desligada(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("ip", 3)), \
                self.assertRaisesRegex(tv_ctrl.ErroTV, "vizinhança"):
            tv_ctrl.descobrir(MAC, None, "linux")


class TestCLI(unittest.TestCase):
    def executar(self, args, rc=0, **alteracoes):
        cfg = dict(mac=MAC, nome="tv.example", certificado="cliente.crt",
                   chave="cliente.key", ficheiro_token="credencial.txt") | alteracoes
        cliente = MagicMock()
        cliente.connect.return_value = 0
        cliente.publish.return_value.rc = 0
        cliente.publish.return_value.is_published.return_value = True

        def ler(path, *args, **kwargs):
            if path.name == "controlo.json":
                return json.dumps(cfg)
            self.assertEqual(path, Path("externo/credencial.txt"))
            return "ensaio-sem-segredo\n"

        def iniciar():
            cliente.on_connect(cliente, None, None, SimpleNamespace(value=rc), None)

        def publicar(topico, payload):
            if topico.endswith("/gettvstate"):
                topico_privado = topico.replace("/remoteapp/tv/ui_service/", "/remoteapp/mobile/")
                topico_privado = topico_privado.replace("/actions/gettvstate", "/platform_service/data/tokenissuance")
                cliente.on_message(cliente, None, SimpleNamespace(topic=topico_privado))
                cliente.on_message(cliente, None, SimpleNamespace(
                    topic="/remoteapp/mobile/broadcast/ui_service/state",
                    payload=b'{"statetype":"sourceswitch","displayname":"HDMI 1","is_signal":1}'))
            if topico.endswith("/getvolume"):
                topico = topico.replace("/remoteapp/tv/platform_service/", "/remoteapp/mobile/")
                cliente.on_message(cliente, None, SimpleNamespace(
                    topic=topico.replace("/actions/", "/platform_service/data/"),
                    payload=b'{"volume_value":17}'))
            return cliente.publish.return_value

        cliente.loop_start.side_effect = iniciar
        cliente.publish.side_effect = publicar
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, KCU_TV_CONFIG="externo/controlo.json"), \
                patch.object(Path, "read_text", autospec=True, side_effect=ler), \
                patch.object(tv_ctrl, "descobrir", return_value=IP) as descobrir, \
                patch("socket.socket", side_effect=AssertionError("rede real proibida")), \
                patch("ssl.SSLContext") as tls, patch("paho.mqtt.client.Client", return_value=cliente), \
                patch("time.sleep"), redirect_stdout(out), redirect_stderr(err):
            status = tv_ctrl.main(args)
        return status, out.getvalue(), err.getvalue(), cliente, tls, descobrir

    def test_estado_chega_ao_parser_do_painel(self):
        status, out, err, cliente, tls, _ = self.executar([])
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.startswith("rc = 0\n--- respostas ---\n"))
        self.assertTrue(out.endswith("total: 2\n"))
        self.assertEqual(TVHisense.interpretar(out)["linhas"],
                         [{"r": "Entrada", "v": "HDMI 1"}, {"r": "Volume", "v": "17"}])
        cliente.connect.assert_called_once_with(IP, 36669, 10)
        cliente.loop_stop.assert_called_once()
        tls.return_value.load_cert_chain.assert_called_once_with(
            Path("externo/cliente.crt"), Path("externo/cliente.key"))

    def test_preserva_identificador_de_emparelhamento(self):
        identificador = "02:AA:00:00:00:42"
        status, _, _, cliente, _, _ = self.executar([], mac=identificador)
        self.assertEqual(status, 0)
        self.assertTrue(cliente.publish.call_args.args[0].split("/")[4].startswith(identificador + "$"))

    def test_acoes_do_painel_e_apps(self):
        casos = [(["volup"], "remote_service", "sendkey", "KEY_VOLUMEUP"),
                 (["voldown"], "remote_service", "sendkey", "KEY_VOLUMEDOWN"),
                 (["mute"], "remote_service", "sendkey", "KEY_MUTE"),
                 (["key", "KEY_HOME"], "remote_service", "sendkey", "KEY_HOME"),
                 (["key", "KEY_POWER"], "remote_service", "sendkey", "KEY_POWER"),
                 (["apps"], "ui_service", "applist", "")]
        self.assertEqual({tuple(a["args"]) for a in TVHisense.ACOES.values()},
                         {tuple(args) for args, *_ in casos if args != ["apps"]} | {("wake",)})
        for args, servico, acao, payload in casos:
            with self.subTest(args=args):
                status, _, err, cliente, _, _ = self.executar(args)
                self.assertEqual((status, err), (0, ""))
                cliente.publish.assert_called_once()
                topico, enviado = cliente.publish.call_args.args
                self.assertRegex(topico, rf"^/remoteapp/tv/{servico}/[^/]+/actions/{acao}$")
                self.assertEqual(enviado, payload)

    def test_recusa_mqtt_sem_enviar_comando(self):
        status, out, err, cliente, _, _ = self.executar(["mute"], rc=135)
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.startswith("rc = 135\n"))
        cliente.publish.assert_not_called()

    def test_rejeita_ip_fixo_e_comando_invalido_antes_da_rede(self):
        for args, cfg in [(["state"], {"nome": IP}), (["key"], {})]:
            with self.subTest(args=args, cfg=cfg):
                status, out, err, cliente, _, descobrir = self.executar(args, **cfg)
                self.assertNotEqual(status, 0)
                self.assertEqual(out, "")
                self.assertNotIn(IP, err)
                cliente.connect.assert_not_called()
                descobrir.assert_not_called()


class TestWake(unittest.TestCase):
    def executar(self, args=("wake",), mac="02-AA-00-00-00-42", falha=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, KCU_TV_CONFIG="externo/controlo.json"), \
                patch.object(Path, "read_text", autospec=True, return_value=json.dumps({"mac": mac})) as ler, \
                patch.object(tv_ctrl, "descobrir", side_effect=AssertionError("descoberta proibida")), \
                patch.object(tv_ctrl, "executar", side_effect=AssertionError("MQTT proibido")), \
                patch("socket.socket") as sock, redirect_stdout(out), redirect_stderr(err):
            udp = sock.return_value.__enter__.return_value
            udp.sendto.side_effect = falha or (lambda pacote, destino: len(pacote))
            status = tv_ctrl.main(args)
        return status, out.getvalue(), err.getvalue(), ler, sock, udp

    def test_wake_so_usa_mac_externo_e_broadcast(self):
        status, out, err, ler, sock, udp = self.executar()
        self.assertEqual((status, out, err), (0, "Sinal Wake-on-LAN enviado.\n", ""))
        ler.assert_called_once_with(Path("externo/controlo.json"), encoding="utf-8-sig")
        sock.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp.sendto.assert_called_once_with(b"\xff" * 6 + bytes.fromhex("02aa00000042") * 16,
                                         ("255.255.255.255", 9))
        sock.return_value.__exit__.assert_called_once()

    def test_wake_rejeita_mac_invalido_e_argumento_extra_sem_enviar(self):
        for args, mac, esperado in ((["wake"], "inválido", 1), (["wake", MAC], MAC, 2)):
            with self.subTest(args=args):
                status, out, _, _, sock, _ = self.executar(args, mac)
                self.assertEqual((status, out), (esperado, ""))
                sock.assert_not_called()

    def test_wake_falha_quando_nao_consegue_enviar(self):
        status, out, err, _, _, _ = self.executar(falha=OSError("sintético"))
        self.assertEqual((status, out), (1, ""))
        self.assertIn("Não foi possível enviar o sinal Wake-on-LAN", err)