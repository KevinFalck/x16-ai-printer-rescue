#!/usr/bin/env python3
"""Check FrogToSea X16 backend recovery and trigger a native macOS notification.

Checks:
- TCP ports: textToPic (36.248.221.200:6712), styleFilter (:6000), rtosWebSocket (36.248.221.203:9000)
- HTTP POST http://3.144.26.214:6059/getTime? (currently hangs >15s)

When AiComment or textToPic recovers, captures the raw /getTime? and /toSpeech? responses
to official_recovery_capture.txt and shows a native macOS notification with sound.
"""
from __future__ import annotations

import datetime as dt
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "monitor.log"
CAPTURE_FILE = BASE_DIR / "official_recovery_capture.txt"
STATE_FILE = BASE_DIR / ".last_health_state"

TCP_CHECKS = [
    ("textToPic", "36.248.221.200", 6712),
    ("styleFilter", "36.248.221.200", 6000),
    ("rtosWebSocket", "36.248.221.203", 9000),
]
AICOMMENT_GETTIME = "http://3.144.26.214:6059/getTime?"
AICOMMENT_TOSPEECH = (
    "http://3.144.26.214:6059/toSpeech?&user_id=qinqi&appType=AI&appVer=V1.0.0"
    "&devType=X16&languageId=3&userTxt=un%20chat&queueId=&netType=1&mode=2"
)


def check_tcp(host: str, port: int, timeout: float = 3.0) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            return s.connect_ex((host, port)) == 0
        except OSError:
            return False


def post_raw(url: str, timeout: float = 6.0) -> tuple[bool, int | None, str]:
    req = urllib.request.Request(url, data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(2048).decode("utf-8", errors="replace")
            return True, r.status, body
    except urllib.error.HTTPError as e:
        body = e.read(1024).decode("utf-8", errors="replace")
        return False, e.code, body
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


def notify_macos(title: str, message: str, sound: str = "Glass") -> None:
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    script = f'display notification "{safe_msg}" with title "{safe_title}" sound name "{sound}"'
    subprocess.run(["osascript", "-e", script], check=False)


def main() -> None:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tcp_ok: list[str] = []
    tcp_down: list[str] = []
    for name, host, port in TCP_CHECKS:
        if check_tcp(host, port):
            tcp_ok.append(name)
        else:
            tcp_down.append(name)

    ai_ok, ai_code, ai_body = post_raw(AICOMMENT_GETTIME, timeout=6.0)
    critical_up = ai_ok or ("textToPic" in tcp_ok)
    state_sig = f"ai={ai_ok}|up={','.join(sorted(tcp_ok))}"

    summary = (
        f"[{now}] AiComment/getTime={'OK(' + str(ai_code) + ')' if ai_ok else 'DOWN'} "
        f"| up={tcp_ok or 'none'} | down={tcp_down or 'none'}\n"
    )
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(summary)

    # Keep log compact (trim to last 200 lines)
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    if len(lines) > 200:
        LOG_FILE.write_text("\n".join(lines[-200:]) + "\n", encoding="utf-8")

    prev_sig = STATE_FILE.read_text(encoding="utf-8").strip() if STATE_FILE.exists() else ""
    STATE_FILE.write_text(state_sig + "\n", encoding="utf-8")

    if critical_up and state_sig != prev_sig:
        # Capture official /toSpeech response immediately while it's alive!
        ts_ok, ts_code, ts_body = post_raw(AICOMMENT_TOSPEECH, timeout=8.0)
        CAPTURE_FILE.write_text(
            f"Captured: {now}\n"
            f"TCP UP: {tcp_ok}\n"
            f"TCP DOWN: {tcp_down}\n\n"
            f"=== POST /getTime? -> ok={ai_ok} code={ai_code} ===\n{ai_body}\n\n"
            f"=== POST /toSpeech? -> ok={ts_ok} code={ts_code} ===\n{ts_body}\n",
            encoding="utf-8",
        )
        up_list = ", ".join((["AiComment"] if ai_ok else []) + tcp_ok)
        notify_macos(
            "Imprimante X16 — FrogToSea de retour !",
            f"Services revenus : {up_list}. Réponse capturée dans official_recovery_capture.txt",
        )

    if "--test-notify" in sys.argv:
        notify_macos(
            "Imprimante X16 — Surveillance active",
            "Vérification auto des serveurs FrogToSea toutes les 3 heures.",
        )

    print(summary.strip())


if __name__ == "__main__":
    main()
