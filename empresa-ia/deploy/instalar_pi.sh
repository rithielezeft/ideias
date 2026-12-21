#!/usr/bin/env bash
# Instala a Empresa IA como serviço na Raspberry Pi. Rode de dentro da pasta empresa-ia:
#   bash deploy/instalar_pi.sh
set -euo pipefail

PASTA="$(cd "$(dirname "$0")/.." && pwd)"
USUARIO="$(whoami)"

echo "Pasta: $PASTA  | Usuário: $USUARIO"
command -v python3 >/dev/null || { echo "Instale o python3 (sudo apt install python3)"; exit 1; }

if [ ! -f /etc/empresa-ia.env ]; then
  read -rsp "Cole sua ANTHROPIC_API_KEY (não aparece na tela): " KEY; echo
  echo "ANTHROPIC_API_KEY=$KEY" | sudo tee /etc/empresa-ia.env >/dev/null
  sudo chmod 600 /etc/empresa-ia.env
  sudo chown root:root /etc/empresa-ia.env
fi

if command -v ollama >/dev/null; then
  echo "Baixando modelo local leve para a Pi..."
  ollama pull "$(python3 -c "import json;print(json.load(open('$PASTA/app/config.json'))['ollama']['modelo'])")"
else
  echo "⚠  Ollama não encontrado. Sem ele, a CEO usa o Claude barato (funciona, só custa um pouco mais)."
fi

sed -e "s|__USUARIO__|$USUARIO|g" -e "s|__PASTA__|$PASTA|g" "$PASTA/deploy/empresa-ia.service" \
  | sudo tee /etc/systemd/system/empresa-ia.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now empresa-ia
echo "✅ Rodando. Acompanhe com: journalctl -u empresa-ia -f   ou   python3 app/main.py status"
