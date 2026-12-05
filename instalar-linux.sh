#!/bin/bash
# Instala o vigia de passagens no Linux e agenda no cron.
# Uso: ./instalar-linux.sh [horas_entre_checagens]   (padrão: 3)
set -e
cd "$(dirname "$0")"
PASTA="$(pwd)"
HORAS="${1:-3}"

echo "→ Criando ambiente Python em $PASTA/.venv"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p data
[ -f config.json ] || { cp config.exemplo.json config.json; echo "→ Criei config.json a partir do exemplo: edite suas rotas."; }

LINHA="0 */$HORAS * * * cd \"$PASTA\" && .venv/bin/python vigia.py >> data/cron.log 2>&1 # vigia-passagens"
( crontab -l 2>/dev/null | grep -v '# vigia-passagens' ; echo "$LINHA" ) | crontab -
echo "✓ Agendado no cron a cada $HORAS hora(s). Rodando a primeira checagem agora..."
.venv/bin/python vigia.py
echo "  Para parar: crontab -l | grep -v '# vigia-passagens' | crontab -"
