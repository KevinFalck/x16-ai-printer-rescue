#!/usr/bin/env python3
"""Local replacement server for Shenzhen X16 / Audio Print-D355 thermal printer.

Features:
- Instant dynamic toggle between 'gemini' and 'official' mode via .active_mode (switch_mode.sh).
- Handles JieLi AC7911B embedded HTTP quirks (bare CR before headers).
- Replaces dead/broken FrogToSea services (AiComment /getTime & /toSpeech, ai_audio ASR)
  with Gemini STT (gemini-3-flash-preview) and Image Generation (gemini-3.1-flash-lite-image)
  supporting all 10 thermal-printer art styles (including 3-panel BD stories, flashcards & post-its).
- Serves generated JPEG images over plain HTTP on /files/<id>.jpg.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import py_compile
import signal
import socket
import sys
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from gemini_client import GeminiClient, load_env_file
from story_card import render_knowledge_card, render_postit_card, render_story_card
from tts_helper import get_tts_voice, is_tts_enabled, synthesize_segments
from usage_stats import format_summary_line, record_usage
from styles import (
    KNOWLEDGE_NET_TYPES,
    PAPERCUT_NET_TYPES,
    POSTIT_NET_TYPES,
    STORY_NET_TYPES,
    build_comic_panel_prompt,
    build_image_prompt,
    optimize_for_thermal,
    render_papercut_outline,
)

BASE_DIR = Path(__file__).resolve().parent
MODE_FILE = BASE_DIR / ".active_mode"
BLE_PYTHON = BASE_DIR / ".venv" / "bin" / "python"
BLE_PRINTER_SCRIPT = BASE_DIR / "ble_printer.py"
DITHER_STYLES = {"3", "4", "6"}  # Esquisse, Animé, Peinture à l'encre

# Official FrogToSea microservice map: key -> (local_port, scheme, upstream_host, upstream_port)
SERVICE_MAP: dict[str, tuple[int, str, str, int]] = {
    "errorBank":      (18765, "http", "36.248.221.170", 8765),
    "aiTextProblem":  (19007, "http", "36.248.221.40",  9007),
    "aiVideoProblem": (19007, "http", "36.248.221.40",  9007),
    "codekey":        (18311, "http", "36.248.221.40",  8311),
    "AiTranslate":    (16800, "http", "36.248.221.170", 6800),
    "rtosGetAuth":    (18081, "http", "36.248.221.203", 8081),
    "rtosWebSocket":  (19000, "ws",   "36.248.221.203", 9000),
    "uploadStream":   (18966, "http", "3.144.26.214",   8966),
    "digitalHuman":   (15653, "http", "36.248.221.170", 5653),
    "SLMs":           (18105, "http", "36.248.221.43",  8105),
    "LLMs":           (16001, "http", "124.237.232.168", 6000),
    "yiShuZhao":      (18250, "http", "36.248.221.200", 8250),
    "hairDesign":     (18250, "http", "36.248.221.200", 8250),
    "tuYa":           (18250, "http", "36.248.221.200", 8250),
    "backGround":     (18250, "http", "36.248.221.200", 8250),
    "AiEdit":         (18550, "http", "36.248.221.200", 8550),
    "AiComment":      (16059, "http", "3.144.26.214",   6059),
    "textToPic":      (16712, "http", "36.248.221.200", 6712),
    "styleFilter":    (16000, "http", "36.248.221.200", 6000),
    "beautyFilter":   (13407, "http", "36.248.221.170", 3407),
    "ai_audio":       (18510, "http", "3.144.26.214",   8510),
}


def get_active_mode() -> str:
    try:
        m = MODE_FILE.read_text(encoding="utf-8").strip().lower()
        return m if m in ("gemini", "official") else "gemini"
    except FileNotFoundError:
        return "gemini"


def build_http_response(
    body: bytes,
    status: str = "200 OK",
    content_type: str = "application/json; charset=UTF-8",
    extra_headers: list[str] | None = None,
    head_only: bool = False,
) -> bytes:
    date_str = dt.datetime.now(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    headers = [
        f"HTTP/1.1 {status}",
        "Server: TornadoServer/6.5.10",
        f"Content-Type: {content_type}",
        f"Date: {date_str}",
        f"Content-Length: {len(body)}",
    ]
    if extra_headers:
        headers.extend(extra_headers)
    headers.extend(["", ""])
    head = "\r\n".join(headers).encode("ascii")
    return head if head_only else head + body


def parse_http_request_head(raw_head: bytes) -> tuple[str, str, dict[str, str], str]:
    """Parse HTTP request line and headers, tolerating JieLi's bare CR header delimiters."""
    text = raw_head.decode("utf-8", errors="replace")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    req_line = lines[0].strip() if lines else ""
    parts = req_line.split(" ", 2)
    method = parts[0].upper() if len(parts) >= 1 else "GET"
    target = parts[1] if len(parts) >= 2 else "/"
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line.strip() or ":" not in line:
            continue
        k, v = line.split(":", 1)
        headers[k.strip().lower()] = v.strip()
    return method, target, headers, req_line


async def read_full_http_request(
    reader: asyncio.StreamReader,
    header_timeout: float = 5.0,
    body_timeout: float = 10.0,
    max_body: int = 8 * 1024 * 1024,
) -> tuple[str, str, dict[str, str], bytes, bytes]:
    buf = bytearray()
    header_end = -1
    sep_len = 4
    deadline = time.monotonic() + header_timeout
    while header_end == -1:
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        try:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=rem)
        except asyncio.TimeoutError:
            break
        if not chunk:
            break
        buf.extend(chunk)
        idx = buf.find(b"\r\n\r\n")
        if idx != -1:
            header_end = idx
            sep_len = 4
            break
        idx2 = buf.find(b"\n\n")
        if idx2 != -1:
            header_end = idx2
            sep_len = 2
            break
        if len(buf) > 65536:
            break

    if header_end == -1:
        return "", "/", {}, b"", bytes(buf)

    raw_head = bytes(buf[:header_end])
    body = bytearray(buf[header_end + sep_len :])
    method, target, headers, _req_line = parse_http_request_head(raw_head)

    try:
        cl = int(headers.get("content-length", "0"))
    except ValueError:
        cl = 0
    cl = min(cl, max_body)

    body_deadline = time.monotonic() + body_timeout
    while len(body) < cl:
        rem = body_deadline - time.monotonic()
        if rem <= 0:
            break
        try:
            chunk = await asyncio.wait_for(reader.read(min(65536, cl - len(body))), timeout=rem)
        except asyncio.TimeoutError:
            break
        if not chunk:
            break
        body.extend(chunk)

    return method, target, headers, bytes(body), bytes(buf[: header_end + sep_len]) + bytes(body)


def extract_multipart_file(body: bytes, content_type: str) -> bytes | None:
    boundary = None
    for part in content_type.split(";"):
        p = part.strip()
        if p.lower().startswith("boundary="):
            boundary = p.split("=", 1)[1].strip().strip('"').encode("latin-1")
            break
    if not boundary:
        return None
    marker = b"--" + boundary
    sections = body.split(marker)
    for sec in sections:
        if b"Content-Disposition" not in sec or b"filename=" not in sec:
            continue
        for sep in (b"\r\n\r\n", b"\n\n"):
            h_end = sec.find(sep)
            if h_end != -1:
                payload = sec[h_end + len(sep) :]
                if payload.endswith(b"\r\n"):
                    payload = payload[:-2]
                elif payload.endswith(b"\n"):
                    payload = payload[:-1]
                return payload
    return None


@dataclass
class AsrJob:
    queue_id: str
    mp3_path: Path
    language_id: str
    text: str | None = None
    error: str | None = None
    done: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class ImageJob:
    queue_id: str
    prompt: str
    style_label: str
    img_path: Path | None = None
    audio_files: list[str] = field(default_factory=list)
    error: str | None = None
    done: asyncio.Event = field(default_factory=asyncio.Event)


class X16GeminiServer:
    def __init__(
        self,
        mac_ip: str,
        media_dir: Path,
        log_file: Path,
        gemini: GeminiClient,
        ble_auto_print: bool = True,
    ) -> None:
        self.mac_ip = mac_ip
        self.media_dir = media_dir
        self.log_file = log_file
        self.gemini = gemini
        self.ble_auto_print = ble_auto_print
        self.asr_jobs: dict[str, AsrJob] = {}
        self.img_jobs: dict[str, ImageJob] = {}
        self.recent_triggers: dict[tuple[str, str], tuple[float, Path, list[str]]] = {}
        self.ble_lock = asyncio.Lock()
        self.poll_counts: dict[str, int] = {}
        self.last_mp3_url: str = ""
        env_vals = load_env_file(BASE_DIR / ".env")
        self.is_print_flag = int(os.environ.get("X16_IS_PRINT") or env_vals.get("X16_IS_PRINT") or "0")
        self.tts_enabled = is_tts_enabled(env_vals)
        self.tts_voice = get_tts_voice(env_vals)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)

    async def _ble_print_file(
        self,
        image_path: Path,
        net_type: str,
        prompt: str,
        style_label: str,
        raw_strip: bool = False,
    ) -> None:
        if not self.ble_auto_print or not BLE_PYTHON.exists() or not BLE_PRINTER_SCRIPT.exists():
            return
        cmd = [str(BLE_PYTHON), str(BLE_PRINTER_SCRIPT), str(image_path)]
        if raw_strip:
            cmd.extend(["--raw-strip", "--max-height", "3200"])
        elif str(net_type).strip() in DITHER_STYLES:
            cmd.append("--dither")
        async with self.ble_lock:
            print(f"🖨️  Impression BLE en cours : « {prompt} » ({style_label})...", flush=True)
            t0 = time.monotonic()
            env_vals = load_env_file(BASE_DIR / ".env")
            ble_env = os.environ.copy()
            for k in ("BLE_ADDR", "BLE_DEVICE_NAME", "BLE_FEED_LINES"):
                if k not in ble_env and env_vals.get(k):
                    ble_env[k] = env_vals[k]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=ble_env,
            )
            out, err = await proc.communicate()
            elapsed = round(time.monotonic() - t0, 2)
            ok = proc.returncode == 0
            out_s = out.decode("utf-8", errors="replace").strip()
            err_s = err.decode("utf-8", errors="replace").strip()
            self._log({
                "service": "ble_print",
                "ok": ok,
                "rc": proc.returncode,
                "elapsed_s": elapsed,
                "file": image_path.name,
                "prompt": prompt,
                "netType": net_type,
                "stdout": out_s[:300],
                "stderr": err_s[:300],
            })
            if ok:
                print(f"✅ Imprimé en {elapsed}s : « {prompt} » ({style_label})", flush=True)
            else:
                print(f"❌ Échec BLE ({proc.returncode}) : {err_s[:240]}", flush=True)

    def _log(self, rec: dict) -> None:
        rec.setdefault("ts", dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"))
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    async def _send_and_close(self, writer: asyncio.StreamWriter, payload: bytes) -> None:
        try:
            writer.write(payload)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _passthrough(
        self,
        service: str,
        up_host: str,
        up_port: int,
        raw_req: bytes,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        s2c_bytes = 0
        try:
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(up_host, up_port), timeout=5.0)
        except Exception as exc:
            self._log({"service": service, "action": "passthrough_err", "upstream": f"{up_host}:{up_port}", "error": str(exc)})
            client_writer.close()
            return

        up_w.write(raw_req)
        await up_w.drain()

        async def pipe(r, w, count_s2c=False):
            nonlocal s2c_bytes
            try:
                while True:
                    chunk = await r.read(65536)
                    if not chunk:
                        break
                    if count_s2c:
                        s2c_bytes += len(chunk)
                    w.write(chunk)
                    await w.drain()
            except Exception:
                pass
            finally:
                try:
                    if w.can_write_eof():
                        w.write_eof()
                except Exception:
                    pass

        try:
            await asyncio.gather(pipe(client_reader, up_w, False), pipe(up_r, client_writer, True))
        finally:
            for w in (client_writer, up_w):
                w.close()
                try:
                    await w.wait_closed()
                except Exception:
                    pass
        self._log({"service": service, "action": "passthrough_ok", "upstream": f"{up_host}:{up_port}", "s2c_bytes": s2c_bytes})

    async def _serve_media(self, target: str, writer: asyncio.StreamWriter, method: str = "GET") -> bool:
        path = urllib.parse.urlparse(target).path
        if not path.startswith("/files/"):
            return False
        filename = Path(path.split("/files/", 1)[1]).name
        fpath = self.media_dir / filename
        if not fpath.exists() or not fpath.is_file():
            await self._send_and_close(writer, build_http_response(b'{"result":"error"}', status="404 Not Found"))
            self._log({"service": "media", "action": "not_found", "file": filename})
            return True
        raw = fpath.read_bytes()
        ctype = "image/jpeg" if filename.endswith((".jpg", ".jpeg")) else (
            "image/png" if filename.endswith(".png") else (
                "audio/mpeg" if filename.endswith(".mp3") else "application/octet-stream"
            )
        )
        head_only = method.upper() == "HEAD"
        await self._send_and_close(
            writer,
            build_http_response(
                raw,
                content_type=ctype,
                extra_headers=["Cache-Control: no-cache", "Accept-Ranges: bytes"],
                head_only=head_only,
            ),
        )
        if not head_only:
            if filename.endswith((".jpg", ".jpeg", ".png")):
                print(f"📺 Image téléchargée par l'imprimante (Wi-Fi) : {filename} ({len(raw)} o)", flush=True)
            elif filename.endswith(".mp3"):
                print(f"🔊 Audio français téléchargé par l'imprimante : {filename} ({len(raw)} o)", flush=True)
        self._log({"service": "media", "action": "served", "method": method, "file": filename, "bytes": len(raw)})
        return True

    async def handle_ctrl(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        method, target, _headers, _body, raw = await read_full_http_request(reader)
        mode = get_active_mode()
        if "getCtrlInfo" in target and mode == "gemini":
            payload = {"result": "ok"}
            for key, (lport, scheme, _uh, _up) in SERVICE_MAP.items():
                payload[key] = f"{scheme}://{self.mac_ip}:{lport}"
            body = json.dumps(payload).encode("utf-8")
            await self._send_and_close(writer, build_http_response(body, content_type="text/html; charset=UTF-8"))
            self._log({"service": "ctrl", "mode": mode, "action": "getCtrlInfo_gemini", "target": target})
            return
        self._log({"service": "ctrl", "mode": mode, "action": "forward_official", "target": target})
        await self._passthrough("ctrl", "47.83.165.42", 9246, raw, reader, writer)

    async def handle_ota(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        _m, target, _h, _b, raw = await read_full_http_request(reader)
        self._log({"service": "ota", "target": target})
        await self._passthrough("ota", "36.248.221.170", 4040, raw, reader, writer)

    async def handle_xwch_app(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        _m, target, _h, _b, raw = await read_full_http_request(reader)
        self._log({"service": "xwch_app", "port": 7425, "target": target})
        if get_active_mode() == "gemini" and target.startswith("/abc456"):
            # Try official auth quickly, fall back to local token so boot never blocks offline
            try:
                up_r, up_w = await asyncio.wait_for(asyncio.open_connection("120.27.29.129", 7425), timeout=3.0)
                up_w.write(raw)
                await up_w.drain()
                resp = await asyncio.wait_for(up_r.read(8192), timeout=3.0)
                up_w.close()
                if resp:
                    await self._send_and_close(writer, resp)
                    return
            except Exception:
                pass
            tok = uuid.uuid4().hex[:12]
            body = json.dumps({"result": "ok", "data": tok, "validTime": 100}).encode("utf-8")
            await self._send_and_close(writer, build_http_response(body, content_type="text/html; charset=UTF-8"))
            return
        await self._passthrough("xwch_app", "120.27.29.129", 7425, raw, reader, writer)

    async def _run_asr_job(self, job: AsrJob) -> None:
        t0 = time.monotonic()
        try:
            mp3 = job.mp3_path.read_bytes()
            text = await asyncio.to_thread(self.gemini.transcribe_mp3, mp3, job.language_id)
            job.text = text
            self._log({
                "service": "gemini_stt",
                "queueId": job.queue_id,
                "lang_id": job.language_id,
                "text": text,
                "elapsed_s": round(time.monotonic() - t0, 2),
            })
            print(f"🎤 Entendu ({round(time.monotonic() - t0, 1)}s) : « {text} »", flush=True)
        except Exception as exc:
            job.error = str(exc)
            self._log({"service": "gemini_stt", "queueId": job.queue_id, "error": str(exc)})
        finally:
            job.done.set()

    async def _run_image_job(self, job: ImageJob, net_type: str) -> None:
        t0 = time.monotonic()
        dedup_key = (job.prompt.strip().lower(), str(net_type).strip())
        now = time.monotonic()
        prev = self.recent_triggers.get(dedup_key)
        if prev and (now - prev[0] < 15.0) and prev[1].exists():
            job.img_path = prev[1]
            job.audio_files = list(prev[2])
            self._log({"service": "gemini_img", "action": "dedup_reuse", "queueId": job.queue_id, "file": prev[1].name, "prompt": job.prompt, "netType": net_type})
            job.done.set()
            return

        async def _build_audio(segments: list[str]) -> list[str]:
            if not self.tts_enabled:
                return []
            try:
                files = await synthesize_segments(segments, self.media_dir, job.queue_id, voice=self.tts_voice)
                if files:
                    job.audio_files = files
                    self._log({"service": "tts_fr", "queueId": job.queue_id, "voice": self.tts_voice, "files": files})
                return files
            except Exception as exc:
                self._log({"service": "tts_fr", "queueId": job.queue_id, "error": str(exc)})
                return []

        try:
            full_prompt, preset = build_image_prompt(job.prompt, net_type)
            job.style_label = preset.label_fr
            nt = str(net_type).strip()
            out_path = self.media_dir / f"{job.queue_id}.jpg"

            if nt in STORY_NET_TYPES:
                print(f"📖 Mini BD (netType={net_type}, {self.gemini.story_panels} cases) : « {job.prompt} »...", flush=True)
                story_res = await asyncio.to_thread(self.gemini.generate_story, job.prompt, "3")
                panels = story_res["panels"]
                chars_en = story_res.get("characters_en", "")
                panel_prompts = [
                    build_comic_panel_prompt(chars_en, p.get("scene_en") or job.prompt, i + 1)
                    for i, p in enumerate(panels)
                ]
                story_segs = [
                    f"Voici ta nouvelle bande dessinée : {story_res['title']} !",
                    story_res.get("ending") or "Amuse-toi bien à lire les bulles et à colorier !",
                ]
                audio_task = asyncio.create_task(_build_audio(story_segs))
                img_results = await asyncio.gather(
                    *(asyncio.to_thread(self.gemini.generate_image, pp) for pp in panel_prompts),
                    return_exceptions=True,
                )
                panel_images: list[bytes | None] = []
                used_models: list[str] = []
                ok_imgs = 0
                for res in img_results:
                    if isinstance(res, Exception):
                        panel_images.append(None)
                    else:
                        panel_images.append(res[0])
                        used_models.append(res[2])
                        ok_imgs += 1
                strip_jpg = await asyncio.to_thread(
                    render_story_card,
                    story_res["title"],
                    panels,
                    panel_images,
                    story_res.get("ending", ""),
                )
                await audio_task
                out_path.write_bytes(strip_jpg)
                job.img_path = out_path
                self.recent_triggers[dedup_key] = (time.monotonic(), out_path, list(job.audio_files))
                record_usage("story", used_models, job.prompt, net_type, text_calls=2)
                print(format_summary_line(), flush=True)
                self._log({
                    "service": "gemini_story",
                    "queueId": job.queue_id,
                    "netType": net_type,
                    "title": story_res["title"],
                    "panels": len(panels),
                    "panel_images_ok": ok_imgs,
                    "prompt": job.prompt,
                    "bytes": len(strip_jpg),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                })
                if self.ble_auto_print and get_active_mode() == "gemini":
                    asyncio.create_task(self._ble_print_file(out_path, net_type, story_res["title"], preset.label_fr, raw_strip=True))
            elif nt in KNOWLEDGE_NET_TYPES:
                print(f"💡 Carte de connaissance (netType={net_type}) : « {job.prompt} »...", flush=True)
                card_res, cover_res = await asyncio.gather(
                    asyncio.to_thread(self.gemini.generate_knowledge_card, job.prompt, "3"),
                    asyncio.to_thread(self.gemini.generate_image, full_prompt),
                    return_exceptions=True,
                )
                if isinstance(card_res, Exception):
                    raise card_res
                cover_bytes = None if isinstance(cover_res, Exception) else cover_res[0]
                k_models = [] if isinstance(cover_res, Exception) else [cover_res[2]]
                card_jpg = await asyncio.to_thread(
                    render_knowledge_card,
                    card_res["title"],
                    card_res["facts"],
                    card_res.get("takeaway", ""),
                    cover_bytes,
                    card_res.get("subtitle", ""),
                    card_res.get("stats", []),
                    card_res.get("wow_fact", ""),
                    card_res.get("quiz", {}),
                )
                k_segs = [
                    f"Voici ta fiche découverte sur {card_res['title']} !",
                    (f"Fait incroyable : {card_res['wow_fact']}" if card_res.get("wow_fact") else card_res.get("takeaway", "")),
                ]
                await _build_audio(k_segs)
                out_path.write_bytes(card_jpg)
                job.img_path = out_path
                self.recent_triggers[dedup_key] = (time.monotonic(), out_path, list(job.audio_files))
                record_usage("knowledge", k_models, job.prompt, net_type, text_calls=2)
                print(format_summary_line(), flush=True)
                self._log({
                    "service": "gemini_knowledge",
                    "queueId": job.queue_id,
                    "netType": net_type,
                    "title": card_res["title"],
                    "facts": len(card_res["facts"]),
                    "prompt": job.prompt,
                    "bytes": len(card_jpg),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                })
                if self.ble_auto_print and get_active_mode() == "gemini":
                    asyncio.create_task(self._ble_print_file(out_path, net_type, card_res["title"], preset.label_fr, raw_strip=True))
            elif nt in POSTIT_NET_TYPES:
                print(f"📝 Post-it (netType={net_type}) : « {job.prompt} »...", flush=True)
                cover_bytes = None
                p_models: list[str] = []
                try:
                    cover_bytes, _m, used = await asyncio.to_thread(self.gemini.generate_image, full_prompt)
                    p_models.append(used)
                except Exception:
                    pass
                note_jpg = await asyncio.to_thread(render_postit_card, job.prompt, cover_bytes)
                await _build_audio([f"Et voilà ton pense-bête : {job.prompt} !"])
                out_path.write_bytes(note_jpg)
                job.img_path = out_path
                self.recent_triggers[dedup_key] = (time.monotonic(), out_path, list(job.audio_files))
                record_usage("postit", p_models, job.prompt, net_type, text_calls=1)
                print(format_summary_line(), flush=True)
                self._log({
                    "service": "gemini_postit",
                    "queueId": job.queue_id,
                    "netType": net_type,
                    "prompt": job.prompt,
                    "bytes": len(note_jpg),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                })
                if self.ble_auto_print and get_active_mode() == "gemini":
                    asyncio.create_task(self._ble_print_file(out_path, net_type, job.prompt, preset.label_fr, raw_strip=True))
            elif nt in PAPERCUT_NET_TYPES:
                print(f"✂️  Découpage papier (netType={net_type}) : « {job.prompt} »...", flush=True)
                async def _narrate_and_synth() -> list[str]:
                    if not self.tts_enabled:
                        return []
                    segs = await asyncio.to_thread(self.gemini.generate_narration, job.prompt, preset.label_fr, "3")
                    return await _build_audio(segs)

                (raw_img, _mime, model_used), _aud = await asyncio.gather(
                    asyncio.to_thread(self.gemini.generate_image, full_prompt),
                    _narrate_and_synth(),
                )
                cut_jpg = await asyncio.to_thread(render_papercut_outline, raw_img, 384, 94)
                out_path.write_bytes(cut_jpg)
                job.img_path = out_path
                self.recent_triggers[dedup_key] = (time.monotonic(), out_path, list(job.audio_files))
                record_usage("papercut", [model_used], job.prompt, net_type, text_calls=1)
                print(format_summary_line(), flush=True)
                self._log({
                    "service": "gemini_papercut",
                    "queueId": job.queue_id,
                    "netType": net_type,
                    "model": model_used,
                    "prompt": job.prompt,
                    "bytes": len(cut_jpg),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                })
                if self.ble_auto_print and get_active_mode() == "gemini":
                    asyncio.create_task(self._ble_print_file(out_path, net_type, job.prompt, preset.label_fr, raw_strip=True))
            else:
                print(f"🎨 Génération Gemini ({preset.label_fr}, netType={net_type}) : « {job.prompt} »...", flush=True)
                async def _narrate_and_synth_draw() -> list[str]:
                    if not self.tts_enabled:
                        return []
                    segs = await asyncio.to_thread(self.gemini.generate_narration, job.prompt, preset.label_fr, "3")
                    return await _build_audio(segs)

                (raw_img, _mime, model_used), _aud = await asyncio.gather(
                    asyncio.to_thread(self.gemini.generate_image, full_prompt),
                    _narrate_and_synth_draw(),
                )
                thermal_jpg = await asyncio.to_thread(optimize_for_thermal, raw_img, 384, 92)
                out_path.write_bytes(thermal_jpg)
                job.img_path = out_path
                self.recent_triggers[dedup_key] = (time.monotonic(), out_path, list(job.audio_files))
                record_usage("drawing", [model_used], job.prompt, net_type, text_calls=1)
                print(format_summary_line(), flush=True)
                self._log({
                    "service": "gemini_img",
                    "queueId": job.queue_id,
                    "netType": net_type,
                    "style": preset.label_fr,
                    "model": model_used,
                    "prompt": job.prompt,
                    "bytes": len(thermal_jpg),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                })
                if self.ble_auto_print and get_active_mode() == "gemini":
                    asyncio.create_task(self._ble_print_file(out_path, net_type, job.prompt, preset.label_fr))
        except Exception as exc:
            job.error = str(exc)
            self._log({"service": "gemini_img", "queueId": job.queue_id, "netType": net_type, "error": str(exc)})
            print(f"❌ Échec génération : {exc}", flush=True)
        finally:
            job.done.set()

    async def handle_ai_audio(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        method, target, headers, body, _raw = await read_full_http_request(reader)
        if await self._serve_media(target, writer, method):
            return

        parsed = urllib.parse.urlparse(target)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if parsed.path.startswith("/uploadImage"):
            mp3 = extract_multipart_file(body, headers.get("content-type", ""))
            if not mp3:
                await self._send_and_close(writer, build_http_response(b'{"result":"error","msg":"no audio"}', "400 Bad Request"))
                self._log({"service": "ai_audio", "action": "upload_error", "body_len": len(body)})
                return
            qid = f"{int(time.time())}{uuid.uuid4().hex[:12]}"
            mp3_path = self.media_dir / f"{qid}.mp3"
            mp3_path.write_bytes(mp3)
            lang_id = headers.get("languageid", "3")
            job = AsrJob(queue_id=qid, mp3_path=mp3_path, language_id=lang_id)
            self.asr_jobs[qid] = job
            asyncio.create_task(self._run_asr_job(job))
            resp = json.dumps({
                "result": "ok",
                "ossPathName": f"./upload/{qid}voice.mp3",
                "queueId": qid,
                "url": f"http://{self.mac_ip}:18510/files/{qid}.mp3",
            }).encode("utf-8")
            self.last_mp3_url = f"http://{self.mac_ip}:18510/files/{qid}.mp3"
            await self._send_and_close(writer, build_http_response(resp, content_type="text/html; charset=UTF-8"))
            self._log({"service": "ai_audio", "action": "upload_ok", "queueId": qid, "mp3_bytes": len(mp3), "lang_id": lang_id})
            return

        if parsed.path.startswith("/aiModel") and qs.get("act", [""])[0] == "get_senseVoice_asr":
            qid = qs.get("queueId", [""])[0]
            job = self.asr_jobs.get(qid)
            if not job:
                resp = json.dumps({"result": "ok", "numberOfQueue": 0, "queueTime": 0, "queueId": qid, "data": [], "code": 4}).encode("utf-8")
                await self._send_and_close(writer, build_http_response(resp, content_type="text/html; charset=UTF-8"))
                return
            # Wait up to 4.5s so gemini-3-flash-preview returns the clean child-speech transcript on the first poll
            try:
                await asyncio.wait_for(job.done.wait(), timeout=4.5)
            except asyncio.TimeoutError:
                resp = json.dumps({"result": "ok", "numberOfQueue": 1, "queueTime": 2, "queueId": qid, "code": 1}).encode("utf-8")
                await self._send_and_close(writer, build_http_response(resp, content_type="text/html; charset=UTF-8"))
                self._log({"service": "ai_audio", "action": "asr_pending", "queueId": qid})
                return
            text = job.text or ""
            resp = json.dumps({
                "result": "ok",
                "numberOfQueue": 0,
                "queueTime": 0,
                "queueId": qid,
                "data": [{"text": text, "language": 3}],
                "code": 4,
            }).encode("utf-8")
            await self._send_and_close(writer, build_http_response(resp, content_type="text/html; charset=UTF-8"))
            self._log({"service": "ai_audio", "action": "asr_done", "queueId": qid, "text": text})
            return

        await self._send_and_close(writer, build_http_response(b'{"result":"ok"}'))
        self._log({"service": "ai_audio", "action": "other", "target": target})

    async def handle_aicomment(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        method, target, _headers, _body, _raw = await read_full_http_request(reader)
        if await self._serve_media(target, writer, method):
            return

        parsed = urllib.parse.urlparse(target)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if parsed.path.startswith("/getTime"):
            now = dt.datetime.now()
            epoch = int(now.timestamp())
            formatted = now.strftime("%Y-%m-%d %H:%M:%S")
            # Exact official FrogToSea /getTime? schema (captured Dec 27, 2026)
            resp = json.dumps({
                "status": "success",
                "ip": self.mac_ip,
                "timezone": "Europe/Paris",
                "localTime": formatted,
                "timestamp": epoch,
            }).encode("utf-8")
            await self._send_and_close(writer, build_http_response(resp))
            self._log({"service": "AiComment", "action": "getTime"})
            return

        if parsed.path.startswith("/toSpeech"):
            raw_txt = urllib.parse.unquote(qs.get("userTxt", [""])[0]).strip()
            user_txt = raw_txt.replace("|", " ").strip()
            net_type = qs.get("netType", ["1"])[0]
            mode = qs.get("mode", ["2"])[0]
            qid = qs.get("queueId", [""])[0].strip()

            self._log({
                "service": "AiComment",
                "action": "toSpeech_in",
                "target": target,
                "userTxt": user_txt,
                "raw_userTxt": raw_txt,
                "netType": net_type,
                "mode": mode,
                "queueId": qid,
            })

            job = self.img_jobs.get(qid) if qid else None
            if job is None:
                new_qid = qid or f"img_{int(time.time())}_{uuid.uuid4().hex[:8]}"
                job = ImageJob(queue_id=new_qid, prompt=user_txt, style_label="")
                self.img_jobs[new_qid] = job
                asyncio.create_task(self._run_image_job(job, net_type))

            # Exact official FrogToSea /toSpeech? schema (captured Dec 27, 2026):
            # Poll 0 -> queued (code=1); Poll 1+ -> stream audioData early & finish with code=4 + aiPicUrl + isPlay=1!
            def build_audio_data(files: list[str]) -> list[dict[str, str | int]]:
                return [
                    {"audioUrl": f"http://{self.mac_ip}:16059/files/{fname}", "textnum": idx}
                    for idx, fname in enumerate(files, 1)
                ]

            def queued_payload(queue_id: str, files: list[str] | None = None) -> dict:
                return {
                    "result": "ok",
                    "numberOfQueue": 1,
                    "queueTime": 1 if files else 0,
                    "queueId": queue_id,
                    "typeId": 0 if files else 3,
                    "data": [],
                    "audioData": build_audio_data(files or []),
                    "isPrint": 0,
                    "isPlay": 0,
                    "code": 1,
                }

            if not qid:
                resp_obj = queued_payload(job.queue_id, job.audio_files)
            else:
                try:
                    await asyncio.wait_for(job.done.wait(), timeout=3.5)
                except asyncio.TimeoutError:
                    resp_obj = queued_payload(job.queue_id, job.audio_files)
                    self._log({"service": "AiComment", "action": "toSpeech_pending", "queueId": job.queue_id, "audio_count": len(job.audio_files)})
                else:
                    if job.img_path and job.img_path.exists():
                        img_url = f"http://{self.mac_ip}:16059/files/{job.img_path.name}"
                        audio_list = build_audio_data(job.audio_files)
                        resp_obj = {
                            "result": "ok",
                            "numberOfQueue": 0,
                            "queueTime": 0,
                            "queueId": job.queue_id,
                            "typeId": 3,
                            "data": [{"aiPicUrl": img_url}],
                            "audioData": audio_list,
                            "isPrint": self.is_print_flag,
                            "isPlay": 1 if audio_list else 0,
                            "code": 4,
                        }
                        self._log({"service": "AiComment", "action": "toSpeech_done", "queueId": job.queue_id, "aiPicUrl": img_url, "audio_count": len(audio_list)})
                    else:
                        resp_obj = {
                            "result": "ok",
                            "numberOfQueue": 0,
                            "queueTime": 0,
                            "queueId": job.queue_id,
                            "typeId": 3,
                            "data": [],
                            "audioData": [],
                            "isPrint": 0,
                            "isPlay": 0,
                            "code": 4,
                        }
                        self._log({"service": "AiComment", "action": "toSpeech_empty", "queueId": job.queue_id, "error": job.error})
            resp = json.dumps(resp_obj).encode("utf-8")
            await self._send_and_close(writer, build_http_response(resp, content_type="application/json; charset=UTF-8"))
            return

        await self._send_and_close(writer, build_http_response(b'{"result":"ok"}'))
        self._log({"service": "AiComment", "action": "other", "target": target})

    def make_catchall(self, service: str, lport: int):
        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            method, target, _h, body, _raw = await read_full_http_request(reader)
            if await self._serve_media(target, writer, method):
                return
            self._log({
                "service": service,
                "port": lport,
                "action": "catchall",
                "target": target,
                "body_len": len(body),
                "body_preview": body[:512].decode("utf-8", errors="replace"),
            })
            await self._send_and_close(writer, build_http_response(b'{"result":"ok","code":200}'))
        return handler


async def run_server(args: argparse.Namespace) -> None:
    env_vals = load_env_file(BASE_DIR / ".env")
    ble_env_raw = (os.environ.get("BLE_AUTO_PRINT") or env_vals.get("BLE_AUTO_PRINT") or "true").strip().lower()
    ble_enabled = (not args.no_ble) and (ble_env_raw not in ("0", "false", "no", "off"))
    gemini = GeminiClient(BASE_DIR / ".env")
    srv = X16GeminiServer(
        args.mac_ip,
        Path(args.media_dir),
        Path(args.log_file),
        gemini,
        ble_auto_print=ble_enabled,
    )

    servers = [
        await asyncio.start_server(srv.handle_ctrl, "0.0.0.0", 9246, reuse_address=True),
        await asyncio.start_server(srv.handle_ota, "0.0.0.0", 4040, reuse_address=True),
        await asyncio.start_server(srv.handle_xwch_app, "0.0.0.0", 7425, reuse_address=True),
        await asyncio.start_server(srv.handle_ai_audio, "0.0.0.0", 18510, reuse_address=True),
        await asyncio.start_server(srv.handle_aicomment, "0.0.0.0", 16059, reuse_address=True),
    ]
    handled_ports = {9246, 4040, 7425, 18510, 16059}
    for name, (lport, _scheme, _uh, _up) in SERVICE_MAP.items():
        if lport not in handled_ports:
            handled_ports.add(lport)
            servers.append(await asyncio.start_server(srv.make_catchall(name, lport), "0.0.0.0", lport, reuse_address=True))

    stop = asyncio.Event()
    reload_flag = {"restart": False}
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    watched_files = [
        BASE_DIR / name
        for name in ("server.py", "gemini_client.py", "styles.py", "story_card.py", "tts_helper.py", "usage_stats.py", ".env")
    ]
    mtimes = {p: (p.stat().st_mtime if p.exists() else 0.0) for p in watched_files}

    async def watch_for_changes() -> None:
        while not stop.is_set():
            await asyncio.sleep(2.0)
            changed = None
            for p in watched_files:
                mt = p.stat().st_mtime if p.exists() else 0.0
                if mt != mtimes[p]:
                    changed = p
                    break
            if changed is None:
                continue
            await asyncio.sleep(0.4)
            # Syntax-check Python files before restarting so a half-saved edit never crashes the server
            syntax_ok = True
            for p in watched_files:
                if p.suffix == ".py" and p.exists():
                    try:
                        py_compile.compile(str(p), doraise=True)
                    except py_compile.PyCompileError as exc:
                        print(f"⚠️  Erreur syntaxe dans {p.name} — rechargement différé : {exc.msg}", flush=True)
                        syntax_ok = False
                        mtimes[p] = p.stat().st_mtime
                        break
            if not syntax_ok:
                continue
            print(f"♻️  Modification détectée ({changed.name}) — rechargement à chaud...", flush=True)
            # Wait briefly if a BLE print is actively streaming so we never cut a drawing in half
            waited = 0
            while srv.ble_lock.locked() and waited < 30:
                await asyncio.sleep(0.5)
                waited += 1
            reload_flag["restart"] = True
            stop.set()
            return

    watcher_task = asyncio.create_task(watch_for_changes())
    loaded_at = dt.datetime.now().strftime("%H:%M:%S")
    print(
        f"X16_GEMINI_SERVER READY mode={get_active_mode()} ble_auto_print={srv.ble_auto_print} "
        f"mac_ip={args.mac_ip} ports={len(handled_ports)} stt={gemini.stt_models[0]} "
        f"img={gemini.image_models[0]} loaded={loaded_at}",
        flush=True,
    )
    print(format_summary_line(), flush=True)
    await stop.wait()
    watcher_task.cancel()
    for s in servers:
        s.close()
    await asyncio.gather(*(s.wait_closed() for s in servers), return_exceptions=True)
    if reload_flag["restart"]:
        os.execv(sys.executable, [sys.executable, *sys.argv])
    print("X16_GEMINI_SERVER STOPPED", flush=True)


def detect_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main() -> None:
    env_vals = load_env_file(BASE_DIR / ".env")
    default_ip = os.environ.get("MAC_IP") or env_vals.get("MAC_IP") or detect_local_ip()
    p = argparse.ArgumentParser(description="Local Gemini + BLE replacement server for X16 AI thermal printers")
    p.add_argument("--mac-ip", default=default_ip, help="LAN IP of this host (auto-detected if omitted)")
    p.add_argument("--media-dir", default=str(BASE_DIR / "media"))
    p.add_argument("--log-file", default=str(BASE_DIR / "server.jsonl"))
    p.add_argument("--no-ble", action="store_true", help="Disable automatic BLE printing")
    args = p.parse_args()
    asyncio.run(run_server(args))


if __name__ == "__main__":
    main()
