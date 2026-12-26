#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
MODE="${1:-status}"

check_official() {
  python3 - <<'PY'
import socket

TARGETS = [
    ("ctrl (x16)",      "47.83.165.42",   9246),
    ("ota",             "36.248.221.170", 4040),
    ("textToPic",       "36.248.221.200", 6712),
    ("styleFilter",     "36.248.221.200", 6000),
    ("rtosWebSocket",   "36.248.221.203", 9000),
    ("rtosGetAuth",     "36.248.221.203", 8081),
    ("uploadStream",    "3.144.26.214",   8966),
    ("ai_audio",        "3.144.26.214",   8510),
]
print("=== État serveurs officiels FrogToSea ===")
for name, host, port in TARGETS:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.5)
    try:
        rc = s.connect_ex((host, port))
        state = "OK (OPEN)" if rc == 0 else f"HS (errno={rc})"
    except Exception as exc:
        state = f"ERR ({exc})"
    finally:
        s.close()
    print(f"  {name:16s} {host}:{port:<5d} -> {state}")
PY
}

case "$MODE" in
  status)
    check_official
    echo ""
    echo "=== Mode actif sur ce Mac ==="
    if [ -f "$DIR/.active_mode" ]; then
      echo "  $(cat "$DIR/.active_mode")"
    else
      echo "  non démarré"
    fi
    ;;
  official)
    echo "official" > "$DIR/.active_mode"
    echo "Mode basculé sur : official (passthrough 100 % vers FrogToSea)"
    echo "Si le serveur est en cours d'exécution, il basculera immédiatement au prochain appel getCtrlInfo (redémarre l'imprimante si besoin)."
    check_official
    ;;
  gemini)
    echo "gemini" > "$DIR/.active_mode"
    echo "Mode basculé sur : gemini (génération locale via ta clé GEMINI_API_KEY)"
    echo "Redémarre l'imprimante si elle a déjà chargé getCtrlInfo en cache."
    ;;
  *)
    echo "Usage: $0 {gemini|official|status}"
    exit 1
    ;;
esac
