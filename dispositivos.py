"""KCU Painel Total - Painel geral (09/12/2026): os aparelhos da casa que nao sao PCs (TV, ar condicionado,
telemovel, tablet...). So biblioteca padrao.

Como crescer: um aparelho novo = uma entrada em dispositivos.json + (se for de um tipo novo) uma classe aqui,
marcada com @tipo("nome-do-tipo"). A pagina desenha os cartoes sozinha a partir do que `Gestor.publico()` devolve:
estado, linhas (rotulo/valor) e acoes (botoes). Nada de enderecos, MAC ou chaves neste ficheiro nem no ecra:
cada controlador fala com o aparelho pelo seu proprio programa (ex.: o tv_ctrl.py, que encontra a TV sozinho).

dispositivos.json:
  {"dispositivos": [
     {"id": "tv-sala", "nome": "TV da sala", "tipo": "tv-hisense", "descricao": "...",
      "comando": ["/caminho/python", "/caminho/tv_ctrl.py"]},     <- sem "comando": cartao "por instalar"
     {"id": "ar", "nome": "Ar condicionado", "tipo": "em-breve", "icone": "ar"}]}
"""
import json
import os
import re
import subprocess
import threading
import time

TIPOS = {}


def tipo(nome):
    """Regista a classe que controla um tipo de aparelho."""
    def marcar(cls):
        cls.tipo = nome
        TIPOS[nome] = cls
        return cls
    return marcar


class ErroAparelho(Exception):
    pass


class Dispositivo:
    """Base: um aparelho sem controlo (so aparece no painel)."""
    tipo = ""
    icone = "aparelho"
    validade = 30          # segundos que o estado lido fica bom
    ACOES = {}             # id -> {"texto", "icone", "estilo"?, "confirmar"?, "so_ligado"?, "so_desligado"?}
    exige_estado_confirmado = False
    revisao = None

    def __init__(self, cfg):
        self.cfg = cfg

    def configurado(self):
        return True

    def ler_estado(self):
        """-> {"estado": ligado|desligado|desconhecido|por-configurar|em-breve, "linhas": [{"r","v"}], "nota": ""}"""
        return {"estado": "desconhecido", "linhas": [], "nota": ""}

    def agir(self, acao):
        """Faz a acao (ja validada contra ACOES); devolve o texto para a atividade ou levanta ErroAparelho."""
        raise ErroAparelho("sem controlo")


@tipo("em-breve")
class EmBreve(Dispositivo):
    """Lugar marcado para um aparelho que ainda nao tem controlo (aparece esbatido)."""
    def configurado(self):
        return False

    def ler_estado(self):
        return {"estado": "em-breve", "linhas": [], "nota": "Lugar marcado: o cartão ganha botões quando o controlo for ligado."}


@tipo("tv-hisense")
class TVHisense(Dispositivo):
    """TV Hisense (VIDAA) pelo tv_ctrl.py. `wake` envia um sinal local sem ligação à TV.
    Os comandos MQTT descobrem a TV na rede e demoram uns 6 s; o MQTT da TV so aceita
    um cliente com o mesmo id de cada vez, por isso o Gestor nunca corre dois comandos ao mesmo aparelho."""
    icone = "tv"
    validade = 30
    TEMPO = 45
    ACOES = {
        "voldown": {"texto": "Vol −", "icone": "vol-menos", "args": ["voldown"], "so_ligado": True},
        "volup": {"texto": "Vol +", "icone": "vol-mais", "args": ["volup"], "so_ligado": True},
        "mute": {"texto": "Sem som", "icone": "mudo", "args": ["mute"], "so_ligado": True},
        "inicio": {"texto": "Início", "icone": "casa", "args": ["key", "KEY_HOME"], "so_ligado": True},
        "ligar": {"texto": "Ligar", "icone": "ligar", "args": ["wake"], "so_desligado": True},
        "desligar": {"texto": "Desligar", "icone": "ligar", "args": ["key", "KEY_POWER"], "estilo": "perigo",
                     "confirmar": "Desligar a TV? Se não acordar pela rede, use o comando.", "so_ligado": True},
    }
    FEITO = {"voldown": "volume baixado", "volup": "volume subido", "mute": "som ligado/desligado",
             "inicio": "ecrã inicial", "ligar": "sinal Wake-on-LAN enviado", "desligar": "desligada"}

    def comando(self):
        c = self.cfg.get("comando")
        return [str(x) for x in c] if isinstance(c, list) and c else None

    def configurado(self):
        c = self.comando()
        return bool(c) and all(os.path.exists(x) for x in c[:2])

    def correr(self, args):
        c = self.comando()
        try:
            r = subprocess.run(c + list(args), capture_output=True, text=True, timeout=self.TEMPO,
                               cwd=os.path.dirname(c[-1]) or None, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            raise ErroAparelho("a TV não respondeu a tempo")
        if r.returncode != 0:
            if re.search(r"nao encontrada|não encontrada", r.stderr or "", re.I):
                raise ErroAparelho("desligada")
            raise ErroAparelho("o controlo da TV falhou")
        m = re.search(r"^rc\s*=\s*(\S+)", r.stdout or "", re.M)
        if m and m.group(1) not in ("0", "Success"):
            raise ErroAparelho("a TV recusou a ligação (emparelhar outra vez?)")
        return r.stdout or ""

    @staticmethod
    def interpretar(saida):
        """Saida do `tv_ctrl.py state` -> estado. As respostas vem como `topico => json` (cortado a 140 letras,
        por isso le-se campo a campo e nao como JSON inteiro)."""
        def campo(texto, nome):
            m = re.search(r'"%s"\s*:\s*(?:"([^"]*)"|(-?\d+))' % re.escape(nome), texto)
            return None if not m else (m.group(1) if m.group(1) is not None else m.group(2))
        estado_tv = volume = None
        for linha in saida.splitlines():
            topico, _, corpo = linha.partition("=>")
            topico = topico.strip()
            if topico == "state":
                estado_tv = corpo
            elif topico in ("getvolume", "volume") and campo(corpo, "volume_value") is not None:
                volume = campo(corpo, "volume_value")
        if estado_tv is None:
            return {"estado": "ligado", "linhas": [], "nota": "Ligada, mas não disse o que está a mostrar."}
        st = (campo(estado_tv, "statetype") or "").lower()
        if "sleep" in st or st in ("standby", "off"):
            return {"estado": "desligado", "linhas": [], "nota": "Em espera."}
        linhas = []
        if st == "sourceswitch":
            ent = campo(estado_tv, "displayname") or campo(estado_tv, "sourcename") or campo(estado_tv, "sourceid") or "?"
            linhas.append({"r": "Entrada", "v": ent + (" · sem sinal" if campo(estado_tv, "is_signal") == "0" else "")})
        elif st == "app":
            linhas.append({"r": "Entrada", "v": "App " + (campo(estado_tv, "name") or "?")})
        elif st in ("livetv", "tv"):
            linhas.append({"r": "Entrada", "v": "TV"})
        elif st:
            linhas.append({"r": "Entrada", "v": st})
        if volume is not None:
            linhas.append({"r": "Volume", "v": volume})
        return {"estado": "ligado", "linhas": linhas, "nota": ""}

    def ler_estado(self):
        if not self.configurado():
            return {"estado": "por-configurar", "linhas": [], "nota": "Controlo da TV ainda não instalado neste servidor."}
        try:
            return self.interpretar(self.correr(["state"]))
        except ErroAparelho as e:
            if str(e) == "desligada":
                return {"estado": "desligado", "linhas": [], "nota": "Não responde na rede (desligada ou sem Wi-Fi)."}
            return {"estado": "desconhecido", "linhas": [], "nota": str(e)[:1].upper() + str(e)[1:] + "."}

    def agir(self, acao):
        self.correr(self.ACOES[acao]["args"])
        return self.FEITO[acao]


class Gestor:
    """Le dispositivos.json, guarda o ultimo estado de cada aparelho e atualiza-o por tras (a pagina nunca espera
    pelos ~6 s da TV). So pergunta aos aparelhos quando alguem pede /api/geral (Painel geral aberto)."""

    def __init__(self, ler_config, registar=lambda t: None):
        self.ler_config = ler_config
        self.registar = registar
        self._estado = {}      # id -> (quando, estado, revisão da configuração)
        self._a_ler = set()
        self._locks = {}
        self._lock = threading.Lock()

    def _lista(self):
        out = []
        for d in (self.ler_config() or {}).get("dispositivos", []):
            if isinstance(d, dict) and re.fullmatch(r"[a-z0-9-]{1,40}", str(d.get("id", ""))):
                out.append(TIPOS.get(d.get("tipo"), EmBreve)(d))
        return out

    def _trinco(self, did):
        with self._lock:
            return self._locks.setdefault(did, threading.Lock())

    def _atualizar(self, d):
        did = d.cfg["id"]
        with self._trinco(did):  # publica o estado antes de deixar avançar uma ação
            try:
                e = d.ler_estado()
            except Exception as ex:  # um controlador avariado nunca para o painel
                e = {"estado": "desconhecido", "linhas": [], "nota": f"Erro a ler ({type(ex).__name__})."}
            with self._lock:
                self._estado[did] = (time.time(), e, d.revisao)
                self._a_ler.discard(did)

    def _ultimo(self, d):
        quando, estado, revisao = self._estado.get(d.cfg["id"], (0, None, None))
        return (quando, estado) if revisao == d.revisao else (0, None)

    @staticmethod
    def _desligado(d, quando, e):
        return e is not None and e["estado"] == "desligado" and time.time() - quando <= d.validade

    @staticmethod
    def _confirmado(d, quando, e):
        return e is not None and e["estado"] in ("ligado", "desligado") and time.time() - quando <= d.validade

    def publico(self, esperar=False):
        """Lista para a pagina. Estados velhos sao relidos numa linha a parte (ou ja, com esperar=True)."""
        lista, agora = [], time.time()
        for d in self._lista():
            did = d.cfg["id"]
            configurado = d.configurado()
            pendente = d.exige_estado_confirmado and not configurado
            with self._lock:
                if pendente:
                    self._estado.pop(did, None)
                quando, e = self._ultimo(d)
                velho = not pendente and agora - quando > d.validade and did not in self._a_ler
                if velho:
                    self._a_ler.add(did)
            if pendente:
                e = d.ler_estado()
            elif velho:
                if esperar or not configurado:  # sem controlo nao ha nada a esperar: le ja
                    self._atualizar(d)
                    with self._lock:
                        quando, e = self._ultimo(d)
                else:
                    threading.Thread(target=self._atualizar, args=(d,), daemon=True).start()
            if e is None:
                e = {"estado": "a-ler", "linhas": [], "nota": "A perguntar ao aparelho…"}
            acoes = []
            if configurado and e["estado"] != "por-configurar":
                for aid, a in d.ACOES.items():
                    ativa = (self._desligado(d, quando, e) if a.get("so_desligado")
                             else e["estado"] == "ligado" or not a.get("so_ligado"))
                    if d.exige_estado_confirmado:
                        ativa = ativa and self._confirmado(d, quando, e)
                    acoes.append({"id": aid, "texto": a["texto"], "icone": a.get("icone", ""), "estilo": a.get("estilo", ""),
                                  "confirmar": a.get("confirmar", ""), "ativa": ativa})
            lista.append({"id": did, "nome": str(d.cfg.get("nome", did)), "descricao": str(d.cfg.get("descricao", "")),
                          "tipo": d.tipo, "icone": str(d.cfg.get("icone") or d.icone), "estado": e["estado"],
                          "linhas": e.get("linhas", []), "nota": e.get("nota", ""), "acoes": acoes,
                          "lido": time.strftime("%H:%M:%S", time.localtime(quando)) if quando else ""})
        return lista

    def agir(self, did, acao):
        """-> (codigo HTTP, texto). Valida o aparelho e a acao; regista na atividade."""
        d = next((x for x in self._lista() if x.cfg["id"] == did), None)
        if not d or acao not in d.ACOES or not d.configurado():
            return 404, "Aparelho ou ação desconhecidos."
        nome = str(d.cfg.get("nome", did))
        try:
            with self._trinco(did):
                if d.exige_estado_confirmado:
                    with self._lock:
                        quando, e = self._ultimo(d)
                        if not self._confirmado(d, quando, e):
                            return 409, f"{nome}: é necessária uma leitura recente do estado."
                        self._estado.pop(did, None)  # mesmo se a ação ficar por confirmar
                if d.ACOES[acao].get("so_desligado"):
                    with self._lock:
                        quando, e = self._ultimo(d)
                    if not self._desligado(d, quando, e):
                        return 409, f"{nome}: só pode ligar quando o painel indicar que está desligada."
                texto = d.agir(acao)
                with self._lock:
                    self._estado.pop(did, None)  # a próxima leitura volta a consultar o aparelho
        except ErroAparelho as e:
            return 502, f"{nome}: {e}."
        except Exception as e:
            return 502, f"{nome}: erro ({type(e).__name__})."
        self.registar(f"{nome}: {texto}")
        return 204, ""
