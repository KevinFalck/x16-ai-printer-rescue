#!/usr/bin/env python3
"""Direct BLE 51 78 (Cat Printer / PD01) image printer for Audio Print-D355.

Features:
- 4-side tight auto-crop + full 384px width scaling (big crisp coloring pages!).
- Robust pacing + AE02 flow-control support (never overflows JieLi print buffer).
- Optional Floyd-Steinberg dithering for sketches / ink paintings.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from bleak import BleakClient, BleakScanner
from PIL import Image, ImageOps

DEFAULT_ADDR = os.environ.get("BLE_ADDR", "").strip() or None
TARGET_NAME = os.environ.get("BLE_DEVICE_NAME", "Audio Print").strip()
DEFAULT_FEED_LINES = int(os.environ.get("BLE_FEED_LINES", "280"))
AE01 = "0000ae01-0000-1000-8000-00805f9b34fb"
AE02 = "0000ae02-0000-1000-8000-00805f9b34fb"

WIDTH = 384
BYTES_PER_ROW = WIDTH // 8  # 48

LATTICE_START = bytes([0xAA, 0x55, 0x17, 0x38, 0x44, 0x5F, 0x5F, 0x5F, 0x44, 0x38, 0x2C])
LATTICE_END = bytes([0xAA, 0x55, 0x17, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x17])


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def make_cmd(cmd: int, payload: bytes) -> bytes:
    ln = len(payload)
    return bytes([0x51, 0x78, cmd, 0x00, ln & 0xFF, (ln >> 8) & 0xFF]) + payload + bytes([crc8(payload), 0xFF])


def image_to_rows(
    image_path: Path,
    threshold: int = 180,
    dither: bool = False,
    pad: int = 8,
    max_height: int = 900,
    raw_strip: bool = False,
) -> list[bytes]:
    """Tight 4-side auto-crop & full 384px width scaling (or exact strip mode for story cards)."""
    with Image.open(image_path) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        if raw_strip:
            if im.width != WIDTH:
                new_h = max(1, int(round(im.height * (WIDTH / float(im.width)))))
                im = im.resize((WIDTH, new_h), Image.Resampling.LANCZOS)
            if im.height > max_height:
                new_w = max(1, int(round(im.width * (max_height / float(im.height)))))
                im = im.resize((new_w, max_height), Image.Resampling.LANCZOS)
                canvas = Image.new("L", (WIDTH, max_height), 255)
                canvas.paste(im, ((WIDTH - new_w) // 2, 0))
            else:
                canvas = im
        else:
            # 1. Crop ALL 4 sides tightly to content so the drawing fills the entire 58mm paper!
            inv = ImageOps.invert(im)
            mask = inv.point(lambda p: 255 if p > 35 else 0)
            bbox = mask.getbbox()
            if bbox:
                left, top, right, bot = bbox
                im = im.crop((
                    max(0, left - pad),
                    max(0, top - pad),
                    min(im.width, right + pad),
                    min(im.height, bot + pad),
                ))
            # 2. Scale proportionally to fill the FULL 384px printable width (minus tiny 6px safety border)
            target_w = WIDTH - 12
            scale = target_w / float(im.width)
            new_h = max(1, int(round(im.height * scale)))
            if new_h > max_height:
                scale = max_height / float(im.height)
                target_w = max(1, int(round(im.width * scale)))
                new_h = max_height
            im = im.resize((target_w, new_h), Image.Resampling.LANCZOS)

            # Center on a pure-white 384px canvas with generous bottom padding so the tear bar never cuts the art
            canvas = Image.new("L", (WIDTH, new_h + 48), 255)
            canvas.paste(im, ((WIDTH - target_w) // 2, 10))

        if dither:
            bw = canvas.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
        else:
            bw = canvas.point(lambda p: 0 if p < threshold else 255, mode="L").convert("1", dither=Image.Dither.NONE)

        pixels = bw.load()
        rows: list[bytes] = []
        for y in range(bw.height):
            row = bytearray(BYTES_PER_ROW)
            for x in range(WIDTH):
                if pixels[x, y] == 0:
                    row[x // 8] |= (1 << (x % 8))  # LSB-first for 51 78 protocol
            rows.append(bytes(row))
        return rows


async def resolve_address(addr: str | None) -> str:
    if addr:
        return addr
    keywords = tuple(k for k in (TARGET_NAME.lower(), "audio print", "x16") if k)
    devices = await BleakScanner.discover(timeout=6.0)
    for d in devices:
        name = (d.name or "").lower()
        if any(k in name for k in keywords):
            return d.address
    raise RuntimeError(
        f"No BLE printer matching {keywords} found. "
        "Ensure the printer is powered on and Bluetooth permission is granted, or set BLE_ADDR in .env."
    )


async def print_image_ble(
    image_path: Path,
    addr: str | None = DEFAULT_ADDR,
    energy: int = 18000,
    feed_lines: int = DEFAULT_FEED_LINES,
    dither: bool = False,
    max_height: int = 900,
    raw_strip: bool = False,
) -> dict:
    rows = image_to_rows(image_path, dither=dither, max_height=max_height, raw_strip=raw_strip)
    target = await resolve_address(addr)

    paused = False
    rx_msgs: list[str] = []

    def on_notify(_char, data: bytearray) -> None:
        nonlocal paused
        b = bytes(data)
        rx_msgs.append(b.hex())
        # 51 78 AE 01 01 00 10 ... = pause (buffer full), 00 = resume
        if len(b) >= 7 and b[0] == 0x51 and b[1] == 0x78 and b[2] == 0xAE:
            paused = (b[6] == 0x10)

    async def write_paced(client: BleakClient, payload: bytes, chunk_size: int, delay: float) -> None:
        for i in range(0, len(payload), chunk_size):
            wait_loops = 0
            while paused and wait_loops < 100:
                await asyncio.sleep(0.04)
                wait_loops += 1
            await client.write_gatt_char(AE01, payload[i : i + chunk_size], response=False)
            await asyncio.sleep(delay)

    async def write_rows_aligned(client: BleakClient, row_list: list[bytes], mtu_size: int) -> tuple[int, int]:
        """Send whole 56-byte 0xA2 frames per BLE write with density-aware pacing (prevents horizontal slices)."""
        frames = [make_cmd(0xA2, r) for r in row_list]
        frame_len = len(frames[0]) if frames else 56  # 6 + 48 + 2 = 56 bytes
        usable_mtu = max(20, mtu_size - 3)

        if usable_mtu < frame_len:
            # Tiny MTU fallback (23 bytes): stream cleanly with conservative pacing
            raw_all = b"".join(frames)
            await write_paced(client, raw_all, 20, 0.015)
            return usable_mtu, len(raw_all)

        # Max 2 whole row frames (112 B) per write: immune to frame-splitting & far safer over 2.4GHz BLE
        rows_per_write = max(1, min(2, usable_mtu // frame_len))
        total_bytes = 0
        for idx in range(0, len(frames), rows_per_write):
            wait_loops = 0
            while paused and wait_loops < 120:
                await asyncio.sleep(0.04)
                wait_loops += 1

            batch_frames = frames[idx : idx + rows_per_write]
            batch_rows = row_list[idx : idx + rows_per_write]
            pkt = b"".join(batch_frames)
            await client.write_gatt_char(AE01, pkt, response=False)
            total_bytes += len(pkt)

            # Density-aware delay: dark borders & bold text draw higher current and need slightly more head time
            max_dots = max(sum(b.bit_count() for b in r) for r in batch_rows)
            delay = 0.010 * len(batch_frames)
            if max_dots > 110:
                delay += 0.012
            elif max_dots > 65:
                delay += 0.006
            await asyncio.sleep(delay)

            # Periodic breather so JieLi RX ring buffer drains cleanly on long strips (zero dropped rows)
            sent = idx + len(batch_frames)
            if sent % 100 == 0 and sent < len(frames):
                await asyncio.sleep(0.06)

        return rows_per_write * frame_len, total_bytes

    async with BleakClient(target, timeout=12.0) as client:
        try:
            await client.start_notify(AE02, on_notify)
        except Exception:
            pass
        await asyncio.sleep(0.08)

        mtu = getattr(client, "mtu_size", 23) or 23
        chunk_size = max(20, min(180, mtu - 3))

        # 1. Init commands (state, quality, energy, drawing mode, lattice start)
        init_stream = b"".join([
            make_cmd(0xA3, b"\x00"),
            make_cmd(0xA4, bytes([0x32])),
            make_cmd(0xAF, energy.to_bytes(2, "little")),
            make_cmd(0xBE, b"\x00"),
            make_cmd(0xA6, LATTICE_START),
        ])
        await write_paced(client, init_stream, chunk_size, 0.015)
        await asyncio.sleep(0.10)

        # 2. Stream frame-aligned raster rows with adaptive thermal pacing
        aligned_chunk, total_bytes = await write_rows_aligned(client, rows, mtu)

        # 3. Feed paper cleanly past the tear blade (split into <=120-line 0xA1 packets in case firmware clamps single calls)
        await asyncio.sleep(0.30)
        remaining = max(0, feed_lines)
        while remaining > 0:
            step = min(120, remaining)
            await write_paced(client, make_cmd(0xA1, step.to_bytes(2, "little")), chunk_size, 0.025)
            await asyncio.sleep(0.08)
            remaining -= step
        await write_paced(client, make_cmd(0xA6, LATTICE_END), chunk_size, 0.025)
        await asyncio.sleep(1.0)

        return {
            "ok": True,
            "rows": len(rows),
            "bytes": total_bytes,
            "mtu": mtu,
            "chunk": aligned_chunk,
            "rx_count": len(rx_msgs),
            "rx_sample": rx_msgs[:5],
        }


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: ble_printer.py <image.jpg|png> [--dither] [--raw-strip] [--max-height N]")
        sys.exit(1)
    img = Path(sys.argv[1])
    args = sys.argv[2:]
    dither = "--dither" in args
    raw_strip = "--raw-strip" in args
    max_height = 3200 if raw_strip else 900
    if "--max-height" in args:
        idx = args.index("--max-height")
        if idx + 1 < len(args):
            max_height = int(args[idx + 1])
    res = asyncio.run(print_image_ble(img, dither=dither, max_height=max_height, raw_strip=raw_strip))
    print(res)


if __name__ == "__main__":
    main()
