#!/bin/bash
# Para o agendamento do vigia no Mac. Mantém a pasta e o histórico de preços.
PLIST="$HOME/Library/LaunchAgents/com.vigia-passagens.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "✓ Vigia parado neste Mac. O histórico continua em data/."
