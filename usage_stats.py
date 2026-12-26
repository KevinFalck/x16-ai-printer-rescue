"""Tiny persistent usage & cost tracker for X16 AI Printer Rescue (today / 7 days / total)."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATS_FILE = BASE_DIR / "usage_stats.jsonl"

MODEL_COST_USD = {
    "gemini-3.1-flash-lite-image": 0.034,
    "gemini-3.1-flash-image": 0.067,
    "gemini-2.5-flash-image": 0.039,
}
DEFAULT_IMAGE_COST_USD = 0.034
TEXT_CALL_COST_USD = 0.0002  # STT / story script / knowledge card JSON
USD_TO_EUR = float(os.environ.get("USD_TO_EUR", "0.92"))


def estimate_cost_usd(image_models: list[str], text_calls: int = 1) -> float:
    total = text_calls * TEXT_CALL_COST_USD
    for m in image_models:
        total += MODEL_COST_USD.get(m, DEFAULT_IMAGE_COST_USD)
    return round(total, 5)


def record_usage(
    kind: str,
    image_models: list[str],
    prompt: str = "",
    net_type: str = "",
    text_calls: int = 1,
    stats_path: Path = STATS_FILE,
) -> float:
    """Append one compact usage entry and return its estimated cost in EUR."""
    cost_usd = estimate_cost_usd(image_models, text_calls=text_calls)
    rec = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "netType": str(net_type),
        "images": len(image_models),
        "cost_usd": cost_usd,
        "prompt": prompt[:80],
    }
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    with stats_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return cost_usd * USD_TO_EUR


def get_summary(stats_path: Path = STATS_FILE) -> dict[str, dict[str, float | int]]:
    now_local = dt.datetime.now().astimezone()
    today_date = now_local.date()
    week_cutoff = now_local - dt.timedelta(days=7)

    buckets = {
        "today": {"jobs": 0, "images": 0, "usd": 0.0},
        "week": {"jobs": 0, "images": 0, "usd": 0.0},
        "total": {"jobs": 0, "images": 0, "usd": 0.0},
    }
    if not stats_path.exists():
        return buckets

    for raw in stats_path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
            ts = dt.datetime.fromisoformat(str(rec.get("ts", "")).replace("Z", "+00:00")).astimezone()
            usd = float(rec.get("cost_usd", 0.0))
            imgs = int(rec.get("images", 0))
        except (ValueError, TypeError, json.JSONDecodeError):
            continue

        buckets["total"]["jobs"] += 1
        buckets["total"]["images"] += imgs
        buckets["total"]["usd"] += usd
        if ts >= week_cutoff:
            buckets["week"]["jobs"] += 1
            buckets["week"]["images"] += imgs
            buckets["week"]["usd"] += usd
        if ts.date() == today_date:
            buckets["today"]["jobs"] += 1
            buckets["today"]["images"] += imgs
            buckets["today"]["usd"] += usd

    return buckets


def _fmt_eur(usd: float) -> str:
    return f"{usd * USD_TO_EUR:.2f} €".replace(".", ",")


def format_summary_line(stats_path: Path = STATS_FILE) -> str:
    s = get_summary(stats_path)
    return (
        f"📊 Aujourd'hui : {s['today']['jobs']} impr. (~{_fmt_eur(float(s['today']['usd']))}) | "
        f"7 jours : {s['week']['jobs']} impr. (~{_fmt_eur(float(s['week']['usd']))}) | "
        f"Total : {s['total']['jobs']} impr. (~{_fmt_eur(float(s['total']['usd']))})"
    )


if __name__ == "__main__":
    print(format_summary_line())
