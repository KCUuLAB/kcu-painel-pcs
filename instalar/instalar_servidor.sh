#!/usr/bin/env bash
# KCU Painel dos PCs: instala o painel num servidor Linux com systemd (sempre ligado e na rede de casa,
# para poder mandar Wake-on-LAN). Corre como root, a partir da pasta do repositorio:
#   sudo bash instalar/instalar_servidor.sh             instala ou atualiza
#   sudo bash instalar/instalar_servidor.sh --desfazer  para o servico (os ficheiros ficam em /opt/kcu-painel)
# Variaveis opcionais: KCU_PAINEL_DESTINO (por omissao /opt/kcu-painel), KCU_PAINEL_PORTA (por omissao 3100),
# KCU_PAINEL_SERVE=1 para publicar na tailnet com `tailscale serve` (precisa do Tailscale instalado).
set -euo pipefail
P="${KCU_PAINEL_DESTINO:-/opt/kcu-painel}"
PORTA="${KCU_PAINEL_PORTA:-3100}"
AQUI="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "Corre como root (sudo)." >&2; exit 1; }

if [ "${1:-}" = "--desfazer" ]; then
  systemctl disable --now kcu-painel 2>/dev/null || true
  rm -f /etc/systemd/system/kcu-painel.service; systemctl daemon-reload
  if [ "${KCU_PAINEL_SERVE:-0}" = 1 ]; then tailscale serve --https="$PORTA" off 2>/dev/null || true; fi
  echo "Desfeito: servico parado (ficheiros ficam em $P)."
  exit 0
fi

command -v python3 >/dev/null || { echo "Falta o python3." >&2; exit 1; }
id kcu-painel >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin kcu-painel
if [ -d "$P" ]; then cp -a "$P" "$P.antes-$(date +%Y%m%d-%H%M%S)"; fi
install -d -o root -g kcu-painel -m 750 "$P" "$P/fontes"
for f in painel.py vigia.py historico.py dispositivos.py pagina.html controlo.html icone.svg icone-192.png icone-512.png; do
  install -o root -g kcu-painel -m 640 "$AQUI/$f" "$P/$f"
done
install -o root -g kcu-painel -m 640 "$AQUI"/fontes/* "$P/fontes/"
# configuracao: so se ainda nao existir (nunca escreve por cima da tua)
for c in pcs dispositivos chaves avisos; do
  if [ ! -f "$P/$c.json" ]; then
    install -o root -g kcu-painel -m 640 "$AQUI/$c.exemplo.json" "$P/$c.json"
    echo "Criado $P/$c.json a partir do exemplo: edita-o com os teus PCs."
  fi
done

cat > /etc/systemd/system/kcu-painel.service <<UNIT
[Unit]
Description=KCU Painel dos PCs
After=network-online.target
Wants=network-online.target

[Service]
User=kcu-painel
Group=kcu-painel
ExecStart=/usr/bin/python3 -I $P/painel.py
Environment=KCU_PAINEL_PASTA=$P
Environment=KCU_PAINEL_ESTADO=/var/lib/kcu-painel
Environment=KCU_PAINEL_PORTA=$PORTA
StateDirectory=kcu-painel
Restart=always
RestartSec=3
NoNewPrivileges=yes
ProtectSystem=full
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable kcu-painel >/dev/null 2>&1
systemctl restart kcu-painel
if [ "${KCU_PAINEL_SERVE:-0}" = 1 ]; then tailscale serve --bg --https="$PORTA" "http://localhost:$PORTA"; fi

for _ in $(seq 20); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen(urllib.request.Request('http://localhost:$PORTA/api/painel', headers={'Tailscale-User-Login': 'teste'}), timeout=2)" 2>/dev/null; then
    echo "Painel a correr na porta $PORTA (so local; entra-se pelo tailscale serve)."; exit 0
  fi
  sleep 1
done
echo "O servico nao respondeu: journalctl -u kcu-painel -n 50" >&2
exit 1
