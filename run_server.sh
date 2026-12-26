#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

# Load local .env safely without executing arbitrary shell syntax
if [ -f "$DIR/.env" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|'#'*) continue ;;
    esac
    if [[ "$line" == *=* ]]; then
      key="${line%%=*}"
      val="${line#*=}"
      key="$(echo "$key" | xargs)"
      val="${val#\"}" ; val="${val%\"}"
      val="${val#\'}" ; val="${val%\'}"
      export "$key=$val"
    fi
  done < "$DIR/.env"
fi

if [ -z "${MAC_IP:-}" ]; then
  MAC_IP="$("$PY" -c 'import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("1.1.1.1",80)); print(s.getsockname()[0]); s.close()' 2>/dev/null || echo "")"
fi
if [ -z "${MAC_IP:-}" ]; then
  echo "Erreur : impossible de détecter MAC_IP. Définis MAC_IP dans .env."
  exit 1
fi
if [ -z "${PRINTER_IP:-}" ]; then
  echo "Erreur : définis PRINTER_IP=<IP locale de ton imprimante> dans .env (voir .env.example)."
  exit 1
fi

UPSTREAM_DNS="${UPSTREAM_DNS:-192.168.0.1}"
MEDIA_DIR="${MEDIA_DIR:-$DIR/media}"

[ -f "$DIR/.active_mode" ] || echo "gemini" > "$DIR/.active_mode"
mkdir -p "$MEDIA_DIR"

echo "Authentification sudo (uniquement pour le relais DNS UDP/53)..."
sudo -v

rm -f "$DIR/server.jsonl" "$DIR/dns_relay.jsonl" "$DIR/dns_relay.log"

PIDS=()
cleanup() {
  echo ""
  echo "Arrêt propre du serveur X16 Gemini..."
  for pid in "${PIDS[@]:-}"; do
    sudo kill "$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  echo "Arrêté."
}
trap cleanup INT TERM EXIT

# 1. Selective DNS relay (ONLY overrides FrogToSea domains for PRINTER_IP)
sudo "$PY" "$DIR/dns_relay.py" \
  --bind 0.0.0.0 \
  --port 53 \
  --upstream "${UPSTREAM_DNS}:53" \
  --upstream 1.1.1.1:53 \
  --target-ip "$PRINTER_IP" \
  --override "x16.frogtosea.com=${MAC_IP}" \
  --override "xwch_app.frogtosea.com=${MAC_IP}" \
  --override "xwch_ota.frogtosea.com=${MAC_IP}" \
  --override "sub.frogtosea.com=${MAC_IP}" \
  --log-file "$DIR/dns_relay.jsonl" \
  > "$DIR/dns_relay.log" 2>&1 &
PIDS+=($!)

sleep 0.5
echo "=========================================================="
echo "🖨️  X16 AI Printer Rescue Server"
echo "   Host IP    : $MAC_IP"
echo "   Printer IP : $PRINTER_IP"
echo "   Mode actif : $(cat "$DIR/.active_mode")"
echo "   Bascule    : ./switch_mode.sh {gemini|official|status}"
echo "   Médias     : $MEDIA_DIR"
echo "   (1ère fois dans Terminal : autorise le Bluetooth si demandé)"
echo "=========================================================="

# 2. Main server in foreground for live drawing logs
"$PY" "$DIR/server.py" \
  --mac-ip "$MAC_IP" \
  --media-dir "$MEDIA_DIR" \
  --log-file "$DIR/server.jsonl" &
PIDS+=($!)
wait "${PIDS[1]}"
