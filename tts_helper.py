"""Generate natural French 24kHz mono MP3 voice clips for X16 / Audio Print-D355."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

DEFAULT_TTS_VOICE = "fr-FR-EloiseNeural"
FALLBACK_EDGE_VOICES = ("fr-FR-YvetteNeural", "fr-CA-SylvieNeural")


def is_tts_enabled(env_vals: dict[str, str] | None = None) -> bool:
    raw = os.environ.get("TTS_ENABLED")
    if raw is None and env_vals:
        raw = env_vals.get("TTS_ENABLED")
    if raw is None:
        return True
    return raw.strip().lower() not in ("0", "false", "no", "off")


def get_tts_voice(env_vals: dict[str, str] | None = None) -> str:
    v = os.environ.get("TTS_VOICE") or (env_vals.get("TTS_VOICE") if env_vals else "") or ""
    return v.strip() or DEFAULT_TTS_VOICE


async def _synth_edge(text: str, out_path: Path, voice: str) -> bool:
    try:
        import edge_tts
    except ImportError:
        return False
    for candidate in (voice, *FALLBACK_EDGE_VOICES):
        try:
            comm = edge_tts.Communicate(text, candidate)
            await comm.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 512:
                return True
        except Exception:
            continue
    return False


def _synth_macos_say(text: str, out_path: Path) -> bool:
    """Offline fallback using macOS `say` + `ffmpeg` -> 24kHz mono 48kbps MP3."""
    if not shutil.which("say") or not shutil.which("ffmpeg"):
        return False
    try:
        with tempfile.TemporaryDirectory() as td:
            aiff = Path(td) / "voice.aiff"
            subprocess.run(
                ["say", "-v", "Amélie", "-o", str(aiff), text],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(aiff), "-ar", "24000", "-ac", "1", "-b:a", "48k", str(out_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        return out_path.exists() and out_path.stat().st_size > 512
    except Exception:
        return False


async def synthesize_segments(
    segments: list[str],
    media_dir: Path,
    queue_id: str,
    voice: str = DEFAULT_TTS_VOICE,
) -> list[str]:
    """Generate `<queue_id>_1.mp3`, `<queue_id>_2.mp3` in parallel and return filenames."""
    clean_segs = [s.strip() for s in segments if s and s.strip()][:2]
    if not clean_segs:
        return []

    media_dir.mkdir(parents=True, exist_ok=True)

    async def build_one(idx: int, text: str) -> str | None:
        fname = f"{queue_id}_{idx}.mp3"
        out_path = media_dir / fname
        ok = await _synth_edge(text, out_path, voice)
        if not ok:
            ok = await asyncio.to_thread(_synth_macos_say, text, out_path)
        return fname if ok else None

    results = await asyncio.gather(*(build_one(i + 1, seg) for i, seg in enumerate(clean_segs)))
    return [f for f in results if f]
