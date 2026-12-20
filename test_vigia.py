"""Testes da vigia (ronda 2) com relogio falso: ligar a horas, avisos, repeticao, resolvido, falhas de envio, disco."""
import datetime
import os
import tempfile
import unittest

import vigia as V

T = lambda h, m=0, dia=8: datetime.datetime(2026, 12, dia, h, m)


class Puros(unittest.TestCase):
    def test_dentro(self):
        self.assertTrue(V.dentro("sempre", T(3)))
        self.assertTrue(V.dentro("07:05-00:45", T(23)) and V.dentro("07:05-00:45", T(0, 30)))
        self.assertFalse(V.dentro("07:05-00:45", T(4)) or V.dentro("07:05-00:45", T(7, 0)))
        with self.assertRaises(ValueError):
            V.minutos("9h")

    def test_ligar_a_horas(self):
        p, est = {"ligar_as": "07:10", "mac": "aa:bb:cc:dd:ee:ff"}, {}
        self.assertIsNone(V.ligar_agora(p, False, est, T(7, 9)))
        self.assertEqual([V.ligar_agora(p, False, est, T(7, 10 + i)) for i in range(3)], ["acordar"] * 3)
        self.assertIsNone(V.ligar_agora(p, False, est, T(7, 15)))
        self.assertEqual(V.ligar_agora(p, False, est, T(7, 20)), "aviso")
        self.assertIsNone(V.ligar_agora(p, False, est, T(7, 30)))                 # avisa uma vez
        est2 = {}
        self.assertIsNone(V.ligar_agora(p, True, est2, T(7, 10)))                 # ja ligado: nada
        self.assertIsNone(V.ligar_agora(p, False, est2, T(7, 11)))                # e nao volta a tentar nesse dia
        self.assertEqual(V.ligar_agora(p, False, est2, T(7, 10, dia=9)), "acordar")  # dia seguinte sim
        self.assertIsNone(V.ligar_agora({"ligar_as": "07:10"}, False, {}, T(7, 10)))  # sem MAC nao liga


class Vigiar(unittest.TestCase):
    def setUp(self):
        self.f = os.path.join(tempfile.mkdtemp(), "vigia.json")
        self.msgs, self.ok, self.acordados = [], True, []
        self.v = V.Vigia(self.f, lambda t: (self.msgs.append(t), self.ok)[1])
        self.cfg = {"avisos": {"disco": 90}, "pcs": [
            {"id": "jogos", "nome": "PC de jogos", "mac": "aa:bb:cc:dd:ee:ff", "ligar_as": "07:10"},
            {"id": "portatil", "nome": "Portátil", "vigiar_queda": "07:05-00:45"}]}

    def tick(self, t, est, met):
        self.v.tick(self.cfg, est, met, lambda p: self.acordados.append(p["id"]), agora=t)

    def test_disco_avisa_uma_vez_e_resolve(self):
        cheio = {"jogos": {"disco": {"usado": 93, "livre_gb": 20}}}
        self.tick(T(12), {"jogos": True, "portatil": True}, cheio)
        self.tick(T(12, 1), {"jogos": True, "portatil": True}, cheio)
        self.assertEqual(self.msgs, ["⚠️ PC de jogos: disco a 93 % (20 GB livres)"])
        self.tick(T(12, 2), {"jogos": True, "portatil": True}, {"jogos": {"disco": {"usado": 80}}})
        self.assertEqual(self.msgs[-1], "✅ PC de jogos: resolvido (disco a 93 % (20 GB livres))")
        self.tick(T(12, 3), {"jogos": True, "portatil": True}, cheio)                  # volta em menos de 1 h: calado
        self.assertEqual(len(self.msgs), 2)

    def test_gpu_so_com_3_leituras(self):
        quente = {"jogos": {"gpu": {"temp": 88, "uso": 99}}}
        for i in range(2):
            self.tick(T(12, i), {"jogos": True, "portatil": True}, quente)
        self.assertEqual(self.msgs, [])
        self.tick(T(12, 2), {"jogos": True, "portatil": True}, quente)
        self.assertEqual(self.msgs, ["⚠️ PC de jogos: placa gráfica a 88 °C"])

    def test_queda_so_no_horario_e_depois_de_5_min(self):
        for i in range(6):
            self.tick(T(3, i), {"jogos": True, "portatil": False}, {})                 # de noite: normal
        self.assertEqual(self.msgs, [])
        for i in range(4):
            self.tick(T(14, i), {"jogos": True, "portatil": False}, {})
        self.assertEqual(self.msgs, [])
        self.tick(T(14, 5), {"jogos": True, "portatil": False}, {})
        self.assertEqual(self.msgs, ["⚠️ Portátil: fora da rede há 5 min"])
        self.tick(T(14, 6), {"jogos": True, "portatil": None}, {})                     # sem dados: nada decide
        self.assertEqual(len(self.msgs), 1)

    def test_ligar_chama_o_wol_e_avisa_se_nao_ligou(self):
        for i in range(12):
            self.tick(T(7, 10 + i), {"jogos": False, "portatil": True}, {})
        self.assertEqual(self.acordados, ["jogos"] * 3)
        self.assertIn("⚠️ PC de jogos: não ligou às 07:10", self.msgs)

    def test_envio_falhado_tenta_outra_vez_e_estado_sobrevive(self):
        self.ok = False
        self.tick(T(12), {"jogos": True, "portatil": True}, {"jogos": {"disco": {"usado": 95, "livre_gb": 5}}})
        self.ok = True
        v2 = V.Vigia(self.f, lambda t: (self.msgs.append(t), True)[1])           # reinicio do servico
        v2.tick(self.cfg, {"jogos": True, "portatil": True}, {"jogos": {"disco": {"usado": 95, "livre_gb": 5}}}, lambda p: None, agora=T(12, 1))
        self.assertEqual(self.msgs.count("⚠️ PC de jogos: disco a 95 % (5 GB livres)"), 2)  # a 1.a falhou, a 2.a e a repeticao
        self.assertNotIn("https://", open(self.f, encoding="utf-8").read())

    def test_hora_invalida_nao_rebenta(self):
        self.cfg["pcs"][0]["ligar_as"] = "9h"
        self.tick(T(7, 10), {"jogos": False, "portatil": True}, {})
        self.assertEqual(self.acordados, [])


class Automatico(unittest.TestCase):
    """Ações automáticas 5 min depois do aviso chegar ao Discord, com Cancelar (07/12)."""
    def setUp(self):
        self.f = os.path.join(tempfile.mkdtemp(), "vigia.json")
        self.msgs, self.ok, self.acordados, self.limpezas = [], True, [], []
        self.v = V.Vigia(self.f, lambda t: (self.msgs.append(t), self.ok)[1])
        self.cfg = {"avisos": {"disco": 90}, "pcs": [
            {"id": "jogos", "nome": "PC de jogos", "janelas": "https://x:3095"},
            {"id": "trabalho", "nome": "PC de trabalho", "mac": "aa:bb:cc:dd:ee:ff", "vigiar_queda": "07:15-00:45", "auto_ligar": True},
            {"id": "mac", "nome": "Mac", "tipo": "mac", "janelas": "https://m:3095"}]}

    def tick(self, t, est, met):
        self.v.tick(self.cfg, est, met, lambda p: self.acordados.append(p["id"]), agora=t,
                    limpar=lambda p: (self.limpezas.append(p["id"]), {"libertados_mb": 1234, "ficheiros": 56})[1])

    def test_limpa_aos_5_min_e_diz_quanto(self):
        cheio = {"jogos": {"disco": {"usado": 95, "livre_gb": 10}}}
        on = {"jogos": True, "trabalho": True, "mac": True}
        self.tick(T(12), on, cheio)
        self.assertIn("às 12:05 limpo os ficheiros temporários", self.msgs[0])
        self.assertEqual([x["acao"] for x in self.v.pendentes()], ["limpar"])
        self.tick(T(12, 4), on, cheio)
        self.assertEqual(self.limpezas, [])                                   # aos 4 min ainda não
        self.tick(T(12, 5), on, cheio)
        self.assertEqual(self.limpezas, ["jogos"])
        self.assertIn("🔧 PC de jogos: limpei 1234 MB de temporários (56 ficheiros)", self.msgs)
        self.tick(T(12, 6), on, cheio)
        self.assertEqual(self.limpezas, ["jogos"])                            # uma vez só
        self.tick(T(12, 7), on, {"jogos": {"disco": {"usado": 80}}})
        self.assertIn("resolvido depois da ação automática", self.msgs[-1])

    def test_cancelar_antes_dos_5_min(self):
        cheio = {"jogos": {"disco": {"usado": 95, "livre_gb": 10}}}
        on = {"jogos": True, "trabalho": True, "mac": True}
        self.tick(T(12), on, cheio)
        self.assertEqual(self.v.cancelar("jogos"), 1)
        v2 = V.Vigia(self.f, lambda t: (self.msgs.append(t), True)[1])      # o cancelamento sobrevive a um reinício
        v2.tick(self.cfg, on, cheio, lambda p: None, agora=T(12, 9), limpar=lambda p: self.limpezas.append(p["id"]))
        self.assertEqual(self.limpezas, [])
        self.assertIn("🚫 PC de jogos: ação automática cancelada pelo dono", self.msgs)

    def test_sem_envio_nao_ha_contagem(self):
        cheio = {"jogos": {"disco": {"usado": 95, "livre_gb": 10}}}
        on = {"jogos": True, "trabalho": True, "mac": True}
        self.ok = False
        self.tick(T(12), on, cheio)
        self.assertEqual(self.v.pendentes(), [])
        self.ok = True
        self.tick(T(12, 3), on, cheio)                                        # chega agora: conta a partir das 12:03
        self.assertEqual(self.v.pendentes()[0]["quando"], T(12, 8).timestamp())

    def test_mac_so_avisa(self):
        self.tick(T(12), {"jogos": True, "trabalho": True, "mac": True}, {"mac": {"disco": {"usado": 97, "livre_gb": 3}}})
        self.assertNotIn("sozinho", self.msgs[0])
        self.assertEqual(self.v.pendentes(), [])

    def test_liga_o_pc_de_trabalho_3_vezes_e_para(self):
        fora = {"jogos": True, "trabalho": False, "mac": True}
        for i in range(6):
            self.tick(T(14, i), fora, {})
        self.assertIn("às 14:10 mando o sinal de ligar", self.msgs[-1])
        for i in range(6, 30):
            self.tick(T(14, i), fora, {})
        self.assertEqual(self.acordados, ["trabalho"] * 3)
        self.assertIn("❌ PC de trabalho: não voltou depois de 3 sinais de ligar", self.msgs)
        self.tick(T(14, 31), {"jogos": True, "trabalho": True, "mac": True}, {})
        self.assertIn("resolvido", self.msgs[-1])

    def test_nao_liga_se_foi_desligado_pelo_painel(self):
        self.v.energia("trabalho", "desligar", agora=T(13))
        for i in range(20):
            self.tick(T(14, i), {"jogos": True, "trabalho": False, "mac": True}, {})
        self.assertEqual(self.acordados, [])
        self.assertNotIn("sozinho", " ".join(self.msgs))

    def test_de_noite_nao_mexe(self):
        for i in range(20):
            self.tick(T(3, i), {"jogos": True, "trabalho": False, "mac": True}, {})
        self.assertEqual((self.acordados, self.msgs), ([], []))


if __name__ == "__main__":
    unittest.main()
