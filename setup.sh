#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
echo "Création/mise à jour de .venv dans $DIR..."
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install --upgrade pip
"$DIR/.venv/bin/pip" install -r "$DIR/requirements.txt"
[ -f "$DIR/.env" ] || cp "$DIR/.env.example" "$DIR/.env"
chmod +x "$DIR/run_server.sh" "$DIR/switch_mode.sh" "$DIR/capture_official_tospeech.sh"
echo "Installation terminée. Pense à vérifier GEMINI_API_KEY dans $DIR/.env."
