#!/usr/bin/env bash
set -euo pipefail

# À lancer le jour où switch_mode.sh status montre que AiComment (3.144.26.214:6059) répond à nouveau,
# afin de capturer une vraie réponse JSON 200 OK de POST /toSpeech et la copier dans server.py.
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

echo "Test direct de AiComment (http://3.144.26.214:6059)..."
echo "--- POST /getTime? ---"
curl -m 5 -sS -i -X POST "http://3.144.26.214:6059/getTime?" 2>&1 | head -c 1024 || true
echo ""
echo "--- POST /toSpeech? (userTxt=un chat, netType=1, mode=2) ---"
curl -m 8 -sS -i -X POST "http://3.144.26.214:6059/toSpeech?&user_id=qinqi&appType=AI&appVer=V1.0.0&devType=X16&languageId=3&userTxt=un%20chat&queueId=&netType=1&mode=2" 2>&1 | head -c 1024 || true
echo ""
echo ""
"$DIR/switch_mode.sh" status
