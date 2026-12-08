#!/bin/bash
# Liga neste Mac a varredura de 30 em 30 minutos e o comando /rodar do Telegram (launchd).
# Copia o programa para ~/VigiaPassagens; rode de novo para atualizar o código ou o config.json de lá.
# Não precisa de senha de administrador: o Python vem pelo uv, dentro dessa pasta.
#
# Uso:       ./instalar-comando-mac.sh              tudo
#            ./instalar-comando-mac.sh --so-busca   sem o /rodar (se outro computador já ouve o bot)
#            ./instalar-comando-mac.sh --desligar   para tudo
set -euo pipefail
PASTA="$(cd "$(dirname "$0")" && pwd)"
DESTINO="$HOME/VigiaPassagens"
AGENTES="$HOME/Library/LaunchAgents"
VARREDURA="com.vigia-passagens.varredura"
COMANDO="com.vigia-passagens.comando"
SEGUNDOS=1800

parar() {
  for rotulo in "$VARREDURA" "$COMANDO"; do
    launchctl unload "$AGENTES/$rotulo.plist" 2> /dev/null || true
    rm -f "$AGENTES/$rotulo.plist"
  done
}

case "${1:-}" in
  --desligar) parar; echo "✓ Vigia desligado neste Mac. A pasta $DESTINO continua lá."; exit 0 ;;
  --so-busca | "") ;;
  *) echo "Opção desconhecida: $1"; exit 1 ;;
esac

mkdir -p "$DESTINO/data" "$AGENTES"
for f in "$PASTA/config.json" "$HOME/Downloads/config.json" "$HOME/Downloads/Telegram Desktop/config.json" "$HOME/Desktop/config.json"; do
  if [ -f "$f" ]; then
    if [ "$f" != "$DESTINO/config.json" ]; then cp "$f" "$DESTINO/config.json"; echo "→ Usando $f"; fi
    break
  fi
done
if [ ! -f "$DESTINO/config.json" ]; then
  echo "✗ Não achei o config.json. Copie o do outro computador para a pasta Downloads e rode de novo."
  exit 1
fi
chmod 600 "$DESTINO/config.json"  # tem o token do bot
if [ "$PASTA" != "$DESTINO" ]; then
  cp "$PASTA"/{comandos.py,vigia.py,search_utils.py,requirements.txt} "$DESTINO/"
fi

echo "→ Preparando o Python (na primeira vez leva um minuto)"
cd "$DESTINO"
UV="$(command -v uv || true)"
if [ -z "$UV" ]; then
  UV="$DESTINO/.uv/uv"
  [ -x "$UV" ] || curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR="$DESTINO/.uv" UV_NO_MODIFY_PATH=1 sh > /dev/null 2>&1
fi
[ -x .venv/bin/python ] || "$UV" venv -q --python 3.13 .venv
"$UV" pip install -q --python .venv/bin/python -r requirements.txt
.venv/bin/python -c "import json; json.load(open('config.json', encoding='utf-8'))['rotas']" 2> /dev/null ||
  { echo "✗ O config.json está com problema. Copie de novo o do outro computador."; exit 1; }

agendar() {  # rótulo, regra do launchd e o comando
  local rotulo="$1" regra="$2" args=""
  shift 2
  for a in "$@"; do args="$args<string>$a</string>"; done
  cat > "$AGENTES/$rotulo.plist" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$rotulo</string>
  <key>ProgramArguments</key><array>$args</array>
  <key>WorkingDirectory</key><string>$DESTINO</string>
  <key>RunAtLoad</key><true/>
  $regra
  <key>StandardOutPath</key><string>/dev/null</string>
  <key>StandardErrorPath</key><string>$DESTINO/data/erros.log</string>
</dict>
</plist>
EOF
  launchctl load "$AGENTES/$rotulo.plist"
}

parar
# caffeinate -i: enquanto o programa roda, o Mac não dorme por ficar parado (a tela pode apagar)
agendar "$VARREDURA" "<key>StartInterval</key><integer>$SEGUNDOS</integer>" \
  "$DESTINO/.venv/bin/python" comandos.py vigiar
if [ "${1:-}" = "--so-busca" ]; then
  echo "→ Sem o /rodar do Telegram neste Mac"
else
  agendar "$COMANDO" "<key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>300</integer>" \
    /usr/bin/caffeinate -i "$DESTINO/.venv/bin/python" comandos.py ouvir
fi

echo "✓ Pronto. A primeira busca já começou e as próximas são a cada $((SEGUNDOS / 60)) minutos."
echo "  Registro:     $DESTINO/data/vigia.log"
echo "  Para desligar: $PASTA/instalar-comando-mac.sh --desligar"
