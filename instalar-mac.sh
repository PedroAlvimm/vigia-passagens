#!/bin/bash
# Instala o vigia de passagens no Mac e agenda para rodar sozinho (launchd).
# Uso: ./instalar-mac.sh [horas_entre_checagens]   (padrão: 3)
set -e
cd "$(dirname "$0")"
PASTA="$(pwd)"
HORAS="${1:-3}"
ROTULO="com.vigia-passagens"
PLIST="$HOME/Library/LaunchAgents/$ROTULO.plist"

echo "→ Criando ambiente Python em $PASTA/.venv"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p data
[ -f config.json ] || { cp config.exemplo.json config.json; echo "→ Criei config.json a partir do exemplo: edite suas rotas."; }

echo "→ Agendando checagem a cada $HORAS hora(s)"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$ROTULO</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PASTA/.venv/bin/python</string>
    <string>$PASTA/vigia.py</string>
  </array>
  <key>WorkingDirectory</key><string>$PASTA</string>
  <key>StartInterval</key><integer>$((HORAS * 3600))</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$PASTA/data/launchd.log</string>
  <key>StandardErrorPath</key><string>$PASTA/data/launchd.log</string>
</dict>
</plist>
EOF
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "✓ Pronto. A primeira checagem já começou; o resultado fica em data/relatorio.txt"
echo "  Para parar: ./desinstalar-mac.sh"
