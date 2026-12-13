#!/bin/bash
# Vigia do ecra virtual do Mac (08/12/2026), a cada 30 min pelo LaunchAgent com.kcu.ecravirtual.vigia.
# Se o ecra virtual (com.kcu.ecravirtual) nao estiver a correr como ecra principal, volta a arranca-lo uma vez;
# se mesmo assim falhar (ex.: depois de uma atualizacao do macOS), avisa no Discord, no maximo uma vez por dia.
# KCU_TESTE=falha simula a falha (para testar o aviso). Webhook em ~/kcu-ecra/avisos.json (600): {"webhook": "..."}
P=~/kcu-ecra
REG=$P/vigia-ecra-virtual.log
nota() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$REG"; }

ok() {
  [ "$KCU_TESTE" = "falha" ] && return 1
  pgrep -f "$P/kcu-ecra-virtual" >/dev/null || return 1
  system_profiler SPDisplaysDataType 2>/dev/null | grep -A3 "KCU Ecra virtual:" | grep -q "Main Display: Yes"
}

if ok; then
  rm -f "$P/.aviso-ecra-virtual"
  exit 0
fi
nota "ecra virtual em baixo: a arrancar outra vez"
[ "$KCU_TESTE" = "falha" ] || launchctl kickstart -k "gui/$(id -u)/com.kcu.ecravirtual" 2>>"$REG"
sleep 15
if ok; then
  nota "voltou"
  exit 0
fi

hoje=$(date +%F)
[ "$(cat "$P/.aviso-ecra-virtual" 2>/dev/null)" = "$hoje" ] && { nota "continua em baixo (aviso de hoje ja enviado)"; exit 0; }
detalhe=$(tail -3 /tmp/kcu-ecra-virtual.log 2>/dev/null | tr '\n' ' ' | cut -c1-300)
texto="⚠️ **Mac mini:** o ecrã virtual Full HD não arranca (o Mac voltou aos 1280x720 e o ecrã no Painel dos PCs fica desfocado). Pode ter sido uma atualização do macOS. Diz ao Claude. Registo: ${detalhe:-sem registo}"
[ "$KCU_TESTE" = "falha" ] && texto="🧪 Teste do aviso do ecrã virtual do Mac (está tudo bem, ignora)."
w=$(/usr/bin/python3 -c 'import json,os;print(json.load(open(os.path.expanduser("~/kcu-ecra/avisos.json")))["webhook"])' 2>/dev/null)
if [ -n "$w" ]; then
  corpo=$(/usr/bin/python3 -c 'import json,sys;print(json.dumps({"content":sys.argv[1]}))' "$texto")
  codigo=$(curl -s -o /dev/null -w '%{http_code}' -m 15 -H 'Content-Type: application/json' -d "$corpo" "$w")
  nota "aviso no Discord: $codigo"
  [ "$codigo" = "204" ] && [ "$KCU_TESTE" != "falha" ] && echo "$hoje" > "$P/.aviso-ecra-virtual"
else
  nota "sem webhook em avisos.json: aviso nao enviado"
fi
