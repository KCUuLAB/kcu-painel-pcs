"""Historico curto (24 h) de CPU, memoria e disco de cada PC, para os graficos do Painel dos PCs (08/12/2026).

A vigia do servidor junta uma leitura por minuto de cada PC ligado. Guarda-se num ficheiro na pasta de estado do servico
(escrita atomica: ficheiro .tmp + os.replace), para sobreviver a reinicios. As series sao em baldes de tempo fixos
(alinhados ao relogio): um balde sem leituras e None, e o grafico mostra a falha (PC desligado) em vez de inventar linha.
"""
import json
import os
import threading
import time


class Historico:
    def __init__(self, ficheiro, horas=24):
        self.f = ficheiro
        self.janela = horas * 3600
        self.trava = threading.Lock()
        self.gravado = 0.0
        try:
            with open(ficheiro, encoding="utf-8") as g:
                self.d = {k: v for k, v in json.load(g).items() if isinstance(v, list)}
        except (OSError, ValueError):
            self.d = {}
        self.cortar(time.time())

    def cortar(self, agora):
        with self.trava:
            for k in list(self.d):
                self.d[k] = [p for p in self.d[k] if p[0] >= agora - self.janela]

    def juntar(self, pid, m, agora=None):
        """Uma leitura do /estado (cpu, memoria, disco.usado); ignora PCs sem resposta."""
        if not isinstance(m, dict):
            return
        t = int(agora or time.time())
        disco = (m.get("disco") or {}).get("usado") if isinstance(m.get("disco"), dict) else None
        with self.trava:
            lst = self.d.setdefault(pid, [])
            lst.append([t, m.get("cpu"), m.get("memoria"), disco])
            while lst and lst[0][0] < t - self.janela:
                lst.pop(0)

    def gravar(self, agora=None, cada=300):
        agora = agora or time.time()
        if agora - self.gravado < cada:
            return False
        with self.trava:
            texto = json.dumps(self.d)
        tmp = self.f + ".tmp"
        with open(tmp, "w", encoding="utf-8") as g:
            g.write(texto)
        os.replace(tmp, self.f)
        self.gravado = agora
        return True

    def serie(self, pid, horas, pontos, agora=None):
        """`pontos` baldes iguais que acabam no balde de agora; media de cada um (1 casa decimal) ou None."""
        passo = horas * 3600 / pontos
        fim = (int((agora or time.time()) // passo) + 1) * passo  # alinhado ao relogio: os baldes nao saltam
        ini = fim - pontos * passo
        soma = [[0.0, 0, 0.0, 0, 0.0, 0] for _ in range(pontos)]
        with self.trava:
            lst = list(self.d.get(pid, []))
        for t, cpu, mem, disco in lst:
            i = int((t - ini) // passo)
            if 0 <= i < pontos:
                for j, v in enumerate((cpu, mem, disco)):
                    if isinstance(v, (int, float)):
                        soma[i][2 * j] += v
                        soma[i][2 * j + 1] += 1

        def media(j):
            return [round(b[2 * j] / b[2 * j + 1], 1) if b[2 * j + 1] else None for b in soma]
        return {"passo": int(passo), "fim": int(fim), "cpu": media(0), "mem": media(1), "disco": media(2)}
