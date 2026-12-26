"""Render crisp 384px-wide typographic thermal cards: Comic/BD Story, Knowledge Card, and Post-it."""
from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH = 384

FONT_REGULAR_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

FONT_BOLD_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for w in words[1:]:
        candidate = f"{current} {w}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = w
    lines.append(current)
    return lines


def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_outer: float, r_inner: float, fill: int = 255) -> None:
    """Draw a crisp 5-pointed vector star (never relies on font Unicode glyphs)."""
    pts = []
    for i in range(10):
        angle = math.radians(-90 + i * 36)
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    draw.polygon(pts, fill=fill)


def _draw_starburst(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    spikes: int = 12,
    fill: int = 255,
    outline: int = 0,
    width: int = 3,
) -> None:
    """Draw a crisp comic SFX starburst badge."""
    pts = []
    for i in range(spikes * 2):
        angle = math.radians(i * (180.0 / spikes) - 90)
        scale = 1.0 if i % 2 == 0 else 0.72
        pts.append((cx + rx * scale * math.cos(angle), cy + ry * scale * math.sin(angle)))
    draw.polygon(pts, fill=fill, outline=outline)
    # Re-stroke polygon edges for crisp thick thermal outline
    for i in range(len(pts)):
        draw.line([pts[i], pts[(i + 1) % len(pts)]], fill=outline, width=width)


def _draw_speech_bubble(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    tail_side: str = "left",
    tail_h: int = 16,
    points_down: bool = True,
) -> None:
    """Draw a bold comic speech bubble with a clean pointer tail."""
    r = 18
    # White interior + thick rounded outline
    draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=255, outline=0, width=3)

    if tail_h <= 0:
        return

    w = x1 - x0
    if tail_side == "right":
        tx_base_l = x1 - min(78, int(w * 0.28))
        tx_base_r = tx_base_l + 20
        tx_tip = tx_base_r + 10
    elif tail_side == "center":
        mid = (x0 + x1) // 2
        tx_base_l = mid - 11
        tx_base_r = mid + 11
        tx_tip = mid
    else:
        tx_base_l = x0 + min(56, int(w * 0.18))
        tx_base_r = tx_base_l + 20
        tx_tip = tx_base_l - 8

    if points_down:
        # Erase overlapping bottom border segment cleanly, then draw V-tail
        draw.line([(tx_base_l + 2, y1 - 1), (tx_base_r - 2, y1 - 1)], fill=255, width=6)
        draw.polygon([(tx_base_l, y1 - 2), (tx_tip, y1 + tail_h), (tx_base_r, y1 - 2)], fill=255)
        draw.line([(tx_base_l, y1 - 1), (tx_tip, y1 + tail_h)], fill=0, width=3)
        draw.line([(tx_tip, y1 + tail_h), (tx_base_r, y1 - 1)], fill=0, width=3)


def _prepare_cover(img_bytes: bytes, target_w: int = 336, max_h: int = 270, threshold: int = 182) -> Image.Image:
    with Image.open(io.BytesIO(img_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        inv = ImageOps.invert(im)
        bbox = inv.point(lambda p: 255 if p > 35 else 0).getbbox()
        if bbox:
            pad = 8
            im = im.crop((
                max(0, bbox[0] - pad),
                max(0, bbox[1] - pad),
                min(im.width, bbox[2] + pad),
                min(im.height, bbox[3] + pad),
            ))
        scale = min(target_w / float(im.width), max_h / float(im.height))
        new_w = max(1, int(round(im.width * scale)))
        new_h = max(1, int(round(im.height * scale)))
        im = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
        im = ImageOps.autocontrast(im, cutoff=1)
        im = im.point(lambda p: 0 if p < threshold else 255, mode="L")
        return im


def _to_jpeg(canvas: Image.Image) -> bytes:
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="JPEG", quality=94, optimize=True)
    return buf.getvalue()


def render_story_card(
    title: str,
    panels: list[dict[str, str]],
    panel_images: list[bytes | None] | None = None,
    width: int = WIDTH,
) -> bytes:
    """Render a bold, kid-friendly 384px BD (comic strip) with big speech bubbles & minimal text."""
    pad_x = 12
    panel_w = width - pad_x * 2
    imgs = panel_images or []

    font_tag = _load_font(FONT_BOLD_CANDIDATES, 16)
    font_title = _load_font(FONT_BOLD_CANDIDATES, 27)
    font_caption = _load_font(FONT_BOLD_CANDIDATES, 18)
    font_bubble = _load_font(FONT_BOLD_CANDIDATES, 23)
    font_num = _load_font(FONT_BOLD_CANDIDATES, 18)
    font_sfx = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_end = _load_font(FONT_BOLD_CANDIDATES, 21)

    scratch = ImageDraw.Draw(Image.new("L", (width, 100), 255))
    title_lines = _wrap_text(scratch, (title.strip() or "MINI BD").upper(), font_title, panel_w - 16)[:2]

    # Pre-measure every panel so canvas height is exact
    prepared: list[dict] = []
    total_h = 14 + 34 + 12 + len(title_lines) * 33 + 14

    for idx, p in enumerate(panels):
        caption = str(p.get("caption", "")).strip()
        bubble = str(p.get("bubble", "")).strip()
        sfx = str(p.get("sfx", "")).strip().upper()
        side = str(p.get("side", "left" if idx % 2 == 0 else "right")).strip().lower()
        if side not in ("left", "right"):
            side = "left" if idx % 2 == 0 else "right"

        raw_img = imgs[idx] if idx < len(imgs) else None
        art = _prepare_cover(raw_img, target_w=panel_w - 14, max_h=265) if raw_img else None

        bubble_max_w = panel_w - 46
        b_lines = _wrap_text(scratch, bubble, font_bubble, bubble_max_w) if bubble else []
        cap_lines = _wrap_text(scratch, caption, font_caption, panel_w - 28)[:2] if caption else []

        b_h = (len(b_lines) * 28 + 24) if b_lines else 0
        # Slight horizontal hug for short bubbles so they look like authentic comic bubbles!
        if b_lines:
            widest = max(scratch.textbbox((0, 0), ln, font=font_bubble)[2] for ln in b_lines)
            bw = min(panel_w - 8, max(168, widest + 38))
        else:
            bw = 0

        tail_h = 14 if (b_lines and art is not None) else 0
        cap_h = (len(cap_lines) * 22 + 12) if cap_lines else 0
        art_h = (art.height + 16) if art is not None else 0

        # Add clean breathing room inside panel block
        if art is None and b_lines:
            block_h = cap_h + (8 if cap_h else 0) + b_h + (28 if sfx else 10)
        else:
            block_h = cap_h + (6 if cap_h else 0) + b_h + tail_h + (2 if tail_h else 0) + art_h

        prepared.append({
            "idx": idx + 1,
            "cap_lines": cap_lines,
            "cap_h": cap_h,
            "b_lines": b_lines,
            "b_w": bw,
            "b_h": b_h,
            "tail_h": tail_h,
            "sfx": sfx,
            "side": side,
            "art": art,
            "art_h": art_h,
        })
        total_h += block_h + 18

    total_h += 58  # FIN ! banner + clean white bottom margin

    canvas = Image.new("L", (width, total_h), 255)
    draw = ImageDraw.Draw(canvas)

    # 1. Header ribbon + BIG comic title
    cur = 14
    draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + 32], radius=10, fill=0)
    tag = "MINI BD"
    tb = draw.textbbox((0, 0), tag, font=font_tag)
    draw.text(((width - (tb[2] - tb[0])) // 2, cur + 6), tag, fill=255, font=font_tag)
    _draw_star(draw, pad_x + 24, cur + 16, 7.5, 3.2, fill=255)
    _draw_star(draw, width - pad_x - 24, cur + 16, 7.5, 3.2, fill=255)
    cur += 44

    for line in title_lines:
        lb = draw.textbbox((0, 0), line, font=font_title)
        draw.text(((width - (lb[2] - lb[0])) // 2, cur), line, fill=0, font=font_title)
        cur += 33
    cur += 6
    draw.line([(pad_x + 24, cur), (width - pad_x - 24, cur)], fill=0, width=3)
    cur += 12

    # 2. Comic Panels (Case 1, Case 2, Case 3...)
    for item in prepared:
        side = item["side"]

        # Optional short caption bar
        if item["cap_lines"]:
            cap_h = item["cap_h"]
            draw.rectangle([pad_x, cur, width - pad_x, cur + cap_h], fill=255, outline=0, width=2)
            cy = cur + 6
            for ln in item["cap_lines"]:
                lb = draw.textbbox((0, 0), ln, font=font_caption)
                draw.text(((width - (lb[2] - lb[0])) // 2, cy), ln, fill=0, font=font_caption)
                cy += 22
            cur += cap_h + 6

        # Big rounded speech bubble pointing down into the illustration
        if item["b_lines"]:
            bw = item["b_w"]
            bh = item["b_h"]
            if side == "right":
                bx1 = width - pad_x
                bx0 = bx1 - bw
            else:
                bx0 = pad_x
                bx1 = bx0 + bw
            _draw_speech_bubble(
                draw,
                bx0,
                cur,
                bx1,
                cur + bh,
                tail_side=side,
                tail_h=item["tail_h"],
                points_down=(item["art"] is not None),
            )
            ty = cur + 11
            for ln in item["b_lines"]:
                lb = draw.textbbox((0, 0), ln, font=font_bubble)
                draw.text((bx0 + (bw - (lb[2] - lb[0])) // 2, ty), ln, fill=0, font=font_bubble)
                ty += 28
            cur += bh + item["tail_h"] + (2 if item["tail_h"] else 6)

        # Panel art frame (with numbered corner badge + optional SFX starburst!)
        art = item["art"]
        if art is not None:
            frame_h = item["art_h"]
            fx0, fy0, fx1, fy1 = pad_x, cur, width - pad_x, cur + frame_h
            draw.rounded_rectangle([fx0, fy0, fx1, fy1], radius=10, fill=255, outline=0, width=3)
            canvas.paste(art, (fx0 + (panel_w - art.width) // 2, fy0 + 8))

            # Numbered case badge (top-left)
            draw.ellipse([fx0 + 7, fy0 + 7, fx0 + 35, fy0 + 35], fill=0, outline=255, width=2)
            ns = str(item["idx"])
            draw.text((fx0 + 21, fy0 + 21), ns, fill=255, font=font_num, anchor="mm")

            # Optional comic SFX starburst (top-right)
            sfx = item["sfx"]
            if sfx:
                sb = draw.textbbox((0, 0), sfx, font=font_sfx)
                sw = sb[2] - sb[0]
                rx = max(44, sw * 0.68 + 14)
                ry = 22
                cx = fx1 - rx - 4
                cy = fy0 + 24
                _draw_starburst(draw, cx, cy, rx, ry, spikes=11, fill=255, outline=0, width=2)
                draw.text((cx, cy), sfx, fill=0, font=font_sfx, anchor="mm")

            cur += frame_h + 18
        else:
            # Text-only fallback if image call failed or STORY_PANELS=1 on panel 2/3
            sfx = item["sfx"]
            if sfx:
                sb = draw.textbbox((0, 0), sfx, font=font_sfx)
                sw = sb[2] - sb[0]
                cx = width - pad_x - max(46, sw // 2 + 18) if side == "left" else pad_x + max(46, sw // 2 + 18)
                cy = cur + 10
                _draw_starburst(draw, cx, cy, max(44, sw * 0.68 + 12), 18, spikes=10, fill=255, outline=0, width=2)
                draw.text((cx, cy), sfx, fill=0, font=font_sfx, anchor="mm")
                cur += 28
            cur += 12

    # 3. Clean comic ending banner + white bottom breathing room
    draw.line([(pad_x + 10, cur + 13), (width // 2 - 48, cur + 13)], fill=0, width=3)
    draw.line([(width // 2 + 48, cur + 13), (width - pad_x - 10, cur + 13)], fill=0, width=3)
    fin = "FIN !"
    fb = draw.textbbox((0, 0), fin, font=font_end)
    draw.text(((width - (fb[2] - fb[0])) // 2, cur), fin, fill=0, font=font_end)
    return _to_jpeg(canvas)


def render_knowledge_card(
    title: str,
    facts: list[str],
    takeaway: str,
    cover_bytes: bytes | None = None,
    width: int = WIDTH,
) -> bytes:
    """High-contrast 384px educational flashcard in crisp, big French text."""
    pad_x = 18
    max_text_w = width - pad_x * 2

    font_tag = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_title = _load_font(FONT_BOLD_CANDIDATES, 26)
    font_fact = _load_font(FONT_REGULAR_CANDIDATES, 21)
    font_lbl = _load_font(FONT_BOLD_CANDIDATES, 17)

    scratch = ImageDraw.Draw(Image.new("L", (width, 100), 255))
    title_lines = _wrap_text(scratch, title.strip() or "Découverte", font_title, max_text_w - 16)
    fact_blocks = [_wrap_text(scratch, f.strip(), font_fact, max_text_w - 40) for f in facts[:4] if f.strip()]
    take_lines = _wrap_text(scratch, takeaway.strip(), font_fact, max_text_w - 28) if takeaway.strip() else []
    cover_img = _prepare_cover(cover_bytes, target_w=width - 52, max_h=270) if cover_bytes else None

    y = 20 + 44 + len(title_lines) * 32 + 14
    if cover_img is not None:
        y += cover_img.height + 24
    for lines in fact_blocks:
        y += max(28, len(lines) * 26) + 14
    if take_lines:
        y += 30 + len(take_lines) * 26 + 26
    y += 30

    canvas = Image.new("L", (width, y), 255)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([8, 8, width - 8, y - 8], radius=14, outline=0, width=3)

    cur = 20
    draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + 32], radius=8, fill=0)
    tag = "LE SAVAIS-TU ?"
    tb = draw.textbbox((0, 0), tag, font=font_tag)
    draw.text(((width - (tb[2] - tb[0])) // 2, cur + 6), tag, fill=255, font=font_tag)
    cur += 44

    for line in title_lines:
        lb = draw.textbbox((0, 0), line, font=font_title)
        draw.text(((width - (lb[2] - lb[0])) // 2, cur), line, fill=0, font=font_title)
        cur += 32
    cur += 8

    if cover_img is not None:
        box_x0 = (width - cover_img.width) // 2 - 6
        box_x1 = box_x0 + cover_img.width + 12
        draw.rounded_rectangle([box_x0, cur, box_x1, cur + cover_img.height + 12], radius=10, outline=0, width=2)
        canvas.paste(cover_img, (box_x0 + 6, cur + 6))
        cur += cover_img.height + 24

    for idx, lines in enumerate(fact_blocks, 1):
        draw.ellipse([pad_x, cur + 1, pad_x + 26, cur + 27], fill=0)
        draw.text((pad_x + 13, cur + 14), str(idx), fill=255, font=font_lbl, anchor="mm")
        fy = cur
        for line in lines:
            draw.text((pad_x + 36, fy), line, fill=0, font=font_fact)
            fy += 26
        cur = max(cur + 28, fy) + 14

    if take_lines:
        box_h = 30 + len(take_lines) * 26 + 14
        draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + box_h], radius=8, outline=0, width=2)
        lbl = "À RETENIR"
        mb = draw.textbbox((0, 0), lbl, font=font_lbl)
        draw.text(((width - (mb[2] - mb[0])) // 2, cur + 6), lbl, fill=0, font=font_lbl)
        ty = cur + 30
        for line in take_lines:
            lb = draw.textbbox((0, 0), line, font=font_fact)
            draw.text(((width - (lb[2] - lb[0])) // 2, ty), line, fill=0, font=font_fact)
            ty += 26

    return _to_jpeg(canvas)


def render_postit_card(
    note_text: str,
    cover_bytes: bytes | None = None,
    width: int = WIDTH,
) -> bytes:
    """Cute sticky-note memo card with big text, mini doodle, and dotted writing lines."""
    pad_x = 22
    max_text_w = width - pad_x * 2

    font_tag = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_note = _load_font(FONT_BOLD_CANDIDATES, 24)

    scratch = ImageDraw.Draw(Image.new("L", (width, 100), 255))
    note_lines = _wrap_text(scratch, note_text.strip() or "Ma note", font_note, max_text_w - 16)
    cover_img = _prepare_cover(cover_bytes, target_w=200, max_h=170) if cover_bytes else None

    y = 24 + 38 + len(note_lines) * 30 + 14
    if cover_img is not None:
        y += cover_img.height + 16
    y += 5 * 34 + 34

    canvas = Image.new("L", (width, y), 255)
    draw = ImageDraw.Draw(canvas)

    x0, y0, x1, y1 = 10, 10, width - 10, y - 10
    fold = 28
    draw.polygon([(x0, y0), (x1, y0), (x1, y1 - fold), (x1 - fold, y1), (x0, y1)], fill=255, outline=0, width=4)
    draw.polygon([(x1 - fold, y1), (x1 - fold, y1 - fold), (x1, y1 - fold)], fill=255, outline=0, width=3)

    cur = 24
    draw.rectangle([width // 2 - 64, 0, width // 2 + 64, 18], fill=255, outline=0, width=2)
    tag = "POST-IT"
    tb = draw.textbbox((0, 0), tag, font=font_tag)
    draw.text(((width - (tb[2] - tb[0])) // 2, cur), tag, fill=0, font=font_tag)
    cur += 30

    for line in note_lines:
        lb = draw.textbbox((0, 0), line, font=font_note)
        draw.text(((width - (lb[2] - lb[0])) // 2, cur), line, fill=0, font=font_note)
        cur += 30
    cur += 8

    if cover_img is not None:
        canvas.paste(cover_img, ((width - cover_img.width) // 2, cur))
        cur += cover_img.height + 16

    for _ in range(5):
        cur += 26
        for dx in range(pad_x + 4, width - pad_x - 4, 10):
            draw.line([(dx, cur), (min(dx + 5, width - pad_x - 4), cur)], fill=0, width=2)
        cur += 8

    return _to_jpeg(canvas)
