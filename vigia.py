"""Vigia do Painel dos PCs (ronda 2, 07/12/2026): corre no servidor de minuto a minuto, com a pagina fechada.

- «Ligar a horas» (rede de seguranca da BIOS): pcs.json "ligar_as": "HH:MM" (hora de Portugal). Nesse dia, a partir
  dessa hora, se o PC estiver desligado manda o Wake-on-LAN ate 3 vezes (1 por minuto); 10 min depois da 1.a, se
  continuar desligado, avisa. Nunca repete no mesmo dia (o estado fica em disco).
- Avisos no Discord: disco acima do limiar, placa grafica acima do limiar em 3 leituras seguidas, e PC fora da rede
  quando devia estar ligado ("vigiar_queda": "sempre" ou "HH:MM-HH:MM", 5 min seguidos). Cada aviso uma vez; quando
  passa manda «resolvido»; o mesmo aviso nao volta antes de 1 h. Se o envio falhar, tenta no minuto seguinte.
Mensagens so com o nome do PC e o motivo. Tudo o que decide e puro (avaliar, dentro, ligar_agora): testado com relogio
falso em test_vigia.py."""
import datetime
import json
import os
import re
import urllib.request

try:
    from zoneinfo import ZoneInfo
    FUSO = ZoneInfo("Europe/Lisbon")
except Exception:  # sem base de fusos: usa a hora do sistema
    FUSO = None

HORA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
LIMIARES = {"disco": 90, "gpu": 85}


def agora_local():
    return datetime.datetime.now(FUSO) if FUSO else datetime.datetime.now()


def minutos(hm):
    m = HORA.match(hm or "")
    if not m:
        raise ValueError("hora inválida: %r (usa HH:MM)" % hm)
    return int(m.group(1)) * 60 + int(m.group(2))


def dentro(intervalo, agora):
    """'sempre' ou 'HH:MM-HH:MM' (pode passar a meia-noite)."""
    if intervalo == "sempre":
        return True
    a, b = (minutos(x) for x in str(intervalo).split("-", 1))
    m = agora.hour * 60 + agora.minute
    return a <= m < b if a <= b else (m >= a or m < b)


def avaliar(p, ligado, metricas, est, agora, limiares):
    """-> {chave: texto} dos avisos ATIVOS agora para um PC. est guarda contadores entre leituras (gpu, fora da rede)."""
    ativos = {}
    m = metricas or {}
    d = m.get("disco") or {}
    if ligado and d.get("usado") is not None and d["usado"] >= limiares["disco"]:
        ativos["disco"] = "disco a %d %% (%s GB livres)" % (d["usado"], d.get("livre_gb", "?"))
    g = m.get("gpu") or {}
    if ligado and g.get("temp") is not None and g["temp"] >= limiares["gpu"]:
        est["gpu_n"] = est.get("gpu_n", 0) + 1
    elif ligado and g:
        est["gpu_n"] = 0
    if est.get("gpu_n", 0) >= 3:
        ativos["gpu"] = "placa gráfica a %d °C" % round(g.get("temp") or 0)
    vq = p.get("vigiar_queda")
    if vq and dentro(vq, agora) and not ligado:
        est.setdefault("fora_desde", agora.timestamp())
        if agora.timestamp() - est["fora_desde"] >= 300:
            ativos["queda"] = "fora da rede há %d min" % ((agora.timestamp() - est["fora_desde"]) // 60)
    else:
        est.pop("fora_desde", None)
    return ativos


def ligar_agora(p, ligado, est, agora):
    """'acordar' quando e para mandar o Wake-on-LAN agora, 'aviso' quando deu a hora e nao ligou, senao None."""
    if not p.get("ligar_as") or not p.get("mac"):
        return None
    hoje, m = agora.strftime("%Y-%m-%d"), agora.hour * 60 + agora.minute
    if est.get("dia") != hoje:
        est.update(dia=hoje, tentativas=0, primeira=None, avisado=False)
    if m < minutos(p["ligar_as"]) or m > minutos(p["ligar_as"]) + 60:  # so na hora seguinte a marcada
        return None
    if ligado:
        est["tentativas"] = 99  # ja esta ligado: nada a fazer hoje
        return None
    if est["tentativas"] < 3:
        est["tentativas"] += 1
        est["primeira"] = est["primeira"] or agora.timestamp()
        return "acordar"
    if est["tentativas"] < 99 and not est["avisado"] and agora.timestamp() - (est["primeira"] or 0) >= 600:
        est["avisado"] = True
        return "aviso"
    return None


def discord(webhook, texto, tempo=10):
    if not webhook:
        return False
    corpo = json.dumps({"content": texto, "username": "Painel Total", "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(webhook, data=corpo, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "KCU-painel (local, 1.0)"})
    try:
        with urllib.request.urlopen(req, timeout=tempo) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


AUTO_S = 300          # ações automáticas: 5 min depois de o aviso chegar ao Discord (pedido do dono)
LIMPAR_INTERVALO = 6 * 3600
ENERGIA_RECENTE = 12 * 3600


def acao_auto(p, motivo):
    """Que ação segura existe para este aviso neste PC (None = só aviso)."""
    if motivo == "disco" and p.get("janelas") and p.get("tipo", "windows") == "windows":
        return "limpar"
    if motivo == "queda" and p.get("auto_ligar") and p.get("mac"):
        return "ligar"
    return None


TEXTO_ACAO = {"limpar": "limpo os ficheiros temporários com mais de 3 dias", "ligar": "mando o sinal de ligar"}


class Vigia:
    def __init__(self, ficheiro, enviar, registar=lambda t: None):
        self.ficheiro, self.enviar, self.registar = ficheiro, enviar, registar
        try:
            with open(ficheiro, encoding="utf-8") as f:
                self.e = json.load(f)
        except (OSError, ValueError):
            self.e = {}
        for k, v in (("pcs", {}), ("avisos", {}), ("ultimo", {}), ("pendentes", []), ("auto", {}), ("energia", {})):
            self.e.setdefault(k, v)

    def guardar(self):
        try:
            tmp = self.ficheiro + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.e, f, ensure_ascii=False)
            os.replace(tmp, self.ficheiro)
        except OSError:
            pass

    def _mandar(self, texto):
        if not self.enviar(texto):
            self.e["pendentes"] = (self.e["pendentes"] + [texto])[-20:]

    # --- chamadas pelo painel
    def energia(self, pid, acao, agora=None):
        """O dono usou Desligar/Suspender/Reiniciar no painel: o ligar automático respeita isso."""
        self.e["energia"][pid] = {"acao": acao, "quando": (agora or agora_local()).timestamp()}
        self.guardar()

    def cancelar(self, pid):
        nomes = []
        for k, a in self.e["auto"].items():
            if k.startswith(pid + ":") and not a.get("feito") and not a.get("cancelado"):
                a["cancelado"] = True
                nomes.append(a.get("nome") or pid)
        if nomes:
            self._mandar(f"🚫 {nomes[0]}: ação automática cancelada pelo dono")
            self.registar(f"{nomes[0]}: ação automática cancelada")
            self.guardar()
        return len(nomes)

    def pendentes(self):
        return [{"pc": k.split(":")[0], "motivo": k.split(":")[1], "acao": a["acao"], "quando": a["quando"], "nome": a.get("nome", "")}
                for k, a in self.e["auto"].items() if not a.get("feito") and not a.get("cancelado") and a.get("quando")]

    # --- de minuto a minuto
    def tick(self, cfg, estados, metricas, acordar, agora=None, limpar=None):
        """cfg = pcs.json; estados = {id: True/False/None}; metricas = {id: dict|None}; acordar(p); limpar(p) -> dict."""
        agora = agora or agora_local()
        ts = agora.timestamp()
        limiares = dict(LIMIARES, **(cfg.get("avisos") or {}))
        pend, self.e["pendentes"] = self.e["pendentes"], []
        for t in pend:
            self._mandar(t)
        for p in cfg.get("pcs", []):
            ligado = estados.get(p["id"])
            if ligado is None:  # sem dados do Tailscale: nao se decide nada
                continue
            est = self.e["pcs"].setdefault(p["id"], {})
            try:
                acao = ligar_agora(p, ligado, est.setdefault("ligar", {}), agora)
            except ValueError:
                acao = None
            if acao == "acordar":
                acordar(p)
                self.registar(f"{p['nome']}: sinal de ligar das {p['ligar_as']} (estava desligado)")
            elif acao == "aviso":
                self._mandar(f"⚠️ {p['nome']}: não ligou às {p['ligar_as']}")
            try:
                ativos = avaliar(p, ligado, metricas.get(p["id"]), est, agora, limiares)
            except ValueError:
                ativos = {}
            for motivo in ("disco", "gpu", "queda"):
                k = f"{p['id']}:{motivo}"
                av = self.e["avisos"].get(k)
                if motivo in ativos and av is None:
                    recente = ts - self.e["ultimo"].get(k, 0) < 3600
                    av = self.e["avisos"][k] = {"texto": ativos[motivo], "enviado": False, "calado": recente}
                    self.registar(f"Aviso: {p['nome']}, {ativos[motivo]}")
                if motivo in ativos and not av.get("enviado") and not av.get("calado"):
                    ac = acao_auto(p, motivo)
                    e_ = self.e["energia"].get(p["id"]) or {}
                    if ac == "ligar" and e_.get("acao") in ("desligar", "suspender") and ts - e_.get("quando", 0) < ENERGIA_RECENTE:
                        ac = None  # desligado de propósito pelo painel
                    if ac == "limpar" and ts - est.get("limpou", 0) < LIMPAR_INTERVALO:
                        ac = None
                    hora = datetime.datetime.fromtimestamp(ts + AUTO_S, agora.tzinfo).strftime("%H:%M")
                    extra = f" — às {hora} {TEXTO_ACAO[ac]} sozinho (cancela no painel)" if ac else ""
                    if self.enviar(f"⚠️ {p['nome']}: {ativos[motivo]}{extra}"):  # os 5 min contam do envio confirmado
                        av["enviado"] = True
                        self.e["ultimo"][k] = ts
                        if ac:
                            self.e["auto"][k] = {"acao": ac, "quando": ts + AUTO_S, "nome": p["nome"], "tentativas": 0}
                elif motivo not in ativos and av is not None:
                    self.e["avisos"].pop(k)
                    a = self.e["auto"].pop(k, None)
                    if av.get("enviado"):
                        feito = " depois da ação automática" if a and a.get("feito") else ""
                        self._mandar(f"✅ {p['nome']}: resolvido{feito} ({av['texto']})")
                    if motivo == "queda":
                        est.pop("parado_ligar", None)
                a = self.e["auto"].get(k)
                if motivo in ativos and a and not a.get("cancelado") and not a.get("feito") and ts >= a["quando"]:
                    self._executar(p, k, a, est, ts, acordar, limpar)
        self.guardar()

    def _executar(self, p, k, a, est, ts, acordar, limpar):
        if a["acao"] == "limpar":
            a["feito"] = True
            est["limpou"] = ts
            r = None
            try:
                r = limpar(p) if limpar else None
            except Exception:
                r = None
            if r is None:
                self._mandar(f"❌ {p['nome']}: não consegui limpar os temporários (o PC não respondeu)")
            else:
                self._mandar(f"🔧 {p['nome']}: limpei {r.get('libertados_mb', 0)} MB de temporários ({r.get('ficheiros', 0)} ficheiros)")
                self.registar(f"{p['nome']}: limpeza automática, {r.get('libertados_mb', 0)} MB")
        elif a["acao"] == "ligar":
            if est.get("parado_ligar"):
                return
            if a["tentativas"] < 3:
                a["tentativas"] += 1
                acordar(p)
                self.registar(f"{p['nome']}: sinal de ligar automático ({a['tentativas']}/3)")
                a["quando"] = ts + 60
                if a["tentativas"] == 3:
                    a["quando"] = ts + 600  # dá 10 min para voltar
            else:
                a["feito"] = True
                est["parado_ligar"] = True  # só volta a tentar quando ele responder
                self._mandar(f"❌ {p['nome']}: não voltou depois de 3 sinais de ligar")