#!/usr/bin/env bash
# Instala o Ponte na Raspberry Pi como serviço. Uso: bash deploy/instalar_pi.sh https://ponte.seudominio.com.br
set -euo pipefail
PASTA="$(cd "$(dirname "$0")/.." && pwd)"
URL="${1:?Informe o endereço público https}"
USUARIO="$(whoami)"
mkdir -p "$PASTA/dados"

echo "Rodando os testes..."
(cd "$PASTA" && python3 -m unittest discover -s tests) || { echo "Testes falharam, abortando."; exit 1; }

if [ ! -f /etc/ponte.env ]; then
  read -rp  "SHOPIFY_API_KEY (Client ID): " SK
  read -rsp "SHOPIFY_API_SECRET (não aparece): " SS; echo
  read -rp  "BLING_CLIENT_ID: " BK
  read -rsp "BLING_CLIENT_SECRET (não aparece): " BS; echo
  sudo tee /etc/ponte.env >/dev/null <<EOF
SHOPIFY_API_KEY=$SK
SHOPIFY_API_SECRET=$SS
BLING_CLIENT_ID=$BK
BLING_CLIENT_SECRET=$BS
PONTE_URL=$URL
PONTE_DADOS=$PASTA/dados
PONTE_COBRANCA_TESTE=1
EOF
  sudo chmod 600 /etc/ponte.env
fi

sudo tee /etc/systemd/system/ponte.service >/dev/null <<EOF
[Unit]
Description=Ponte Shopify-Bling
After=network-online.target
Wants=network-online.target
[Service]
User=$USUARIO
EnvironmentFile=/etc/ponte.env
ExecStart=/usr/bin/python3 -u $PASTA/ponte/app.py
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$PASTA/dados
PrivateTmp=true
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now ponte
sleep 2 && curl -fsS http://127.0.0.1:8095/saude && echo "  ✅ Ponte no ar"
echo "Agora rode o túnel da Cloudflare (veja o README) e cadastre as URLs na Shopify e no Bling."
