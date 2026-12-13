"""Testes do historico dos graficos: python -m unittest test_historico."""
import os
import tempfile
import unittest

from historico import Historico

T0 = 1_800_000_000  # um instante fixo, multiplo de 450 s e de 900 s


class Teste(unittest.TestCase):
    def setUp(self):
        self.f = os.path.join(tempfile.mkdtemp(), "historico.json")

    def test_media_por_balde_e_falha_quando_desligado(self):
        h = Historico(self.f)
        for i in range(30):  # 30 min ligado, a 1 leitura por minuto
            h.juntar("pc", {"cpu": 10 if i < 5 else 30, "memoria": 50, "disco": {"usado": 70}}, agora=T0 + i * 60)
        s = h.serie("pc", 6, 48, agora=T0 + 29 * 60)
        self.assertEqual(len(s["cpu"]), 48)
        self.assertEqual(s["passo"], 450)
        # baldes de 7,5 min: o 1.º tem 8 leituras (5 de 10 e 3 de 30), media 17,5
        self.assertEqual(s["cpu"][-4:], [17.5, 30.0, 30.0, 30.0])
        self.assertEqual(s["disco"][-1], 70.0)
        self.assertIsNone(s["cpu"][0])                                # sem leituras: falha no grafico, nao zero
        self.assertEqual(h.serie("outro", 6, 48, agora=T0)["mem"], [None] * 48)

    def test_so_guarda_24_h_e_sobrevive_a_reinicio(self):
        h = Historico(self.f)
        h.juntar("pc", {"cpu": 5, "memoria": 40}, agora=T0)
        h.juntar("pc", {"cpu": 7, "memoria": 41}, agora=T0 + 25 * 3600)  # a primeira ja tem mais de 24 h
        self.assertEqual(len(h.d["pc"]), 1)
        self.assertTrue(h.gravar(agora=T0 + 25 * 3600))
        self.assertFalse(h.gravar(agora=T0 + 25 * 3600 + 10))          # so de 5 em 5 min
        self.assertFalse(os.path.exists(self.f + ".tmp"))              # escrita atomica: sem restos
        h2 = Historico(self.f)                                         # o servico reiniciou
        self.assertEqual(h2.d["pc"][0][1:3], [7, 41])

    def test_leituras_estranhas_nao_partem(self):
        h = Historico(self.f)
        h.juntar("pc", None)
        h.juntar("pc", {"cpu": "x", "memoria": None, "disco": "?"}, agora=T0)
        self.assertEqual(h.serie("pc", 24, 96, agora=T0)["cpu"][-1], None)
        open(self.f, "w").write("{estragado")
        self.assertEqual(Historico(self.f).d, {})                      # ficheiro estragado: comeca vazio


if __name__ == "__main__":
    unittest.main()
