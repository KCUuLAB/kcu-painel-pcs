"""Teste do Difusor (video partilhado por varios): python -m unittest test_video (ffmpeg falso em Python)."""
import os
import sys
import time
import unittest

import kcu_ecra_mac as k

# ffmpeg falso: 1 imagem completa (SPS+IDR) e depois 4 parciais, repetido, ~200 imagens por segundo
FALSO = ("import sys,time\n"
         "for n in range(400):\n"
         "    nal = b'\\x00\\x00\\x01\\x67AB\\x00\\x00\\x01\\x65K' if n % 5 == 0 else b'\\x00\\x00\\x01\\x41D'\n"
         "    sys.stdout.buffer.write(b'\\x00\\x00\\x01\\x09\\xf0' + nal + bytes([n % 256])); sys.stdout.buffer.flush(); time.sleep(0.005)\n")


class Difusor(unittest.TestCase):
    def setUp(self):
        self.pedidos = []
        self.d = k.Difusor(lambda v, fps: [sys.executable, "-c", FALSO], lambda w, h: self.pedidos.append((w, h)))

    def tearDown(self):
        p = self.d.p
        for c in list(self.d.clientes):
            self.d.sair(c)
        if p:
            p.wait(timeout=5)
        log = os.path.join(k.PASTA, "video.log")
        if os.path.exists(log) and os.path.getsize(log) == 0:
            os.remove(log)

    def ler(self, c, n):
        return [c["fila"].get(timeout=5) for _ in range(n)]

    def test_dois_a_ver_partilham_um_ffmpeg_e_comecam_na_imagem_completa(self):
        a = self.d.entrar((1920, 1080), 1920, 60)
        p = self.d.p
        time.sleep(0.1)
        b = self.d.entrar((1920, 1080), 1920, 60)
        self.assertIs(self.d.p, p)                                  # o segundo nao lanca outro ffmpeg
        self.assertEqual(self.pedidos, [(1920, 1080)])              # nem volta a mudar o ecra
        for c in (a, b):
            imgs = self.ler(c, 6)
            self.assertTrue(k.e_chave(imgs[0]))                     # cada um comeca numa imagem completa
            self.assertTrue(all(i.startswith(k.AUD) for i in imgs))  # imagens inteiras, de AUD a AUD
        self.d.sair(a)
        self.assertIsNotNone(self.d.p)                              # ainda ha quem veja
        self.d.sair(b)
        self.assertIsNone(self.d.p)                                 # ninguem: o ffmpeg para
        p.wait(timeout=5)

    def test_outro_tamanho_muda_o_ecra_e_recomeca_sem_fechar_quem_ve(self):
        a = self.d.entrar((1920, 1080), 1920, 60)
        p = self.d.p
        self.ler(a, 3)
        b = self.d.entrar((1908, 844), 1908, 60)
        self.assertIsNot(self.d.p, p)                               # recomecou com o tamanho novo
        self.assertEqual(self.pedidos, [(1920, 1080), (1908, 844)])
        p.wait(timeout=5)
        while not a["fila"].empty():                                # o que ja estava na fila do video antigo
            a["fila"].get_nowait()
        for c in (a, b):                                            # os dois continuam, sem fim de video (None)
            imgs = self.ler(c, 3)
            self.assertNotIn(None, imgs)
            self.assertTrue(k.e_chave(imgs[0]))

    def test_quem_se_atrasa_recomeca_numa_imagem_completa(self):
        c = self.d.entrar((1920, 1080), 1920, 60)
        time.sleep(1.2)                                             # ninguem le: a fila enche (120) e e despejada
        imgs = self.ler(c, 3)
        self.assertTrue(k.e_chave(imgs[0]))

    def test_e_chave(self):
        self.assertTrue(k.e_chave(b"\x00\x00\x01\x09\xf0\x00\x00\x01\x65x"))
        self.assertFalse(k.e_chave(b"\x00\x00\x01\x09\xf0\x00\x00\x01\x41x"))


if __name__ == "__main__":
    unittest.main()
