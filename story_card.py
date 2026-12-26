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
    ending: str = "",
    width: int = WIDTH,
) -> bytes:
    """Render a rich, kid-friendly 384px BD (comic strip) with narration boxes, 1–2 speech bubbles & SFX."""
    pad_x = 12
    panel_w = width - pad_x * 2
    imgs = panel_images or []

    font_tag = _load_font(FONT_BOLD_CANDIDATES, 16)
    font_title = _load_font(FONT_BOLD_CANDIDATES, 26)
    font_caption = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_bubble = _load_font(FONT_BOLD_CANDIDATES, 22)
    font_bubble2 = _load_font(FONT_BOLD_CANDIDATES, 20)
    font_num = _load_font(FONT_BOLD_CANDIDATES, 18)
    font_sfx = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_end_note = _load_font(FONT_BOLD_CANDIDATES, 18)
    font_end = _load_font(FONT_BOLD_CANDIDATES, 21)

    scratch = ImageDraw.Draw(Image.new("L", (width, 100), 255))
    title_lines = _wrap_text(scratch, (title.strip() or "MINI BD").upper(), font_title, panel_w - 16)[:2]
    ending_lines = _wrap_text(scratch, ending.strip(), font_end_note, panel_w - 30) if ending.strip() else []

    def measure_bubble(text: str, font: ImageFont.ImageFont, line_h: int) -> tuple[list[str], int, int]:
        if not text:
            return [], 0, 0
        lines = _wrap_text(scratch, text, font, panel_w - 48)
        widest = max(scratch.textbbox((0, 0), ln, font=font)[2] for ln in lines)
        bw = min(panel_w - 10, max(164, widest + 34))
        bh = len(lines) * line_h + 22
        return lines, bw, bh

    # Pre-measure every panel so canvas height is exact
    prepared: list[dict] = []
    total_h = 14 + 34 + 10 + len(title_lines) * 32 + 16

    for idx, p in enumerate(panels):
        caption = str(p.get("caption", "")).strip()
        bubble = str(p.get("bubble", "")).strip()
        bubble2 = str(p.get("bubble2", "")).strip()
        sfx = str(p.get("sfx", "")).strip().upper()
        side = str(p.get("side", "left" if idx % 2 == 0 else "right")).strip().lower()
        if side not in ("left", "right"):
            side = "left" if idx % 2 == 0 else "right"
        side2 = "right" if side == "left" else "left"

        raw_img = imgs[idx] if idx < len(imgs) else None
        art = _prepare_cover(raw_img, target_w=panel_w - 14, max_h=245) if raw_img else None

        cap_lines = _wrap_text(scratch, caption, font_caption, panel_w - 24)[:2] if caption else []
        b1_lines, b1_w, b1_h = measure_bubble(bubble, font_bubble, 27)
        b2_lines, b2_w, b2_h = measure_bubble(bubble2, font_bubble2, 25)

        cap_h = (len(cap_lines) * 21 + 12) if cap_lines else 0
        b1_tail = 12 if (b1_lines and (b2_lines or art is not None)) else 0
        b2_tail = 13 if (b2_lines and art is not None) else 0
        art_h = (art.height + 16) if art is not None else 0

        block_h = 0
        if cap_h:
            block_h += cap_h + 6
        if b1_lines:
            block_h += b1_h + b1_tail + (4 if b2_lines else (2 if b1_tail else 6))
        if b2_lines:
            block_h += b2_h + b2_tail + (2 if b2_tail else 6)
        if art is not None:
            block_h += art_h
        elif sfx:
            block_h += 28

        prepared.append({
            "idx": idx + 1,
            "cap_lines": cap_lines,
            "cap_h": cap_h,
            "b1_lines": b1_lines,
            "b1_w": b1_w,
            "b1_h": b1_h,
            "b1_tail": b1_tail,
            "b2_lines": b2_lines,
            "b2_w": b2_w,
            "b2_h": b2_h,
            "b2_tail": b2_tail,
            "sfx": sfx,
            "side": side,
            "side2": side2,
            "art": art,
            "art_h": art_h,
        })
        total_h += block_h + 18

    if ending_lines:
        total_h += len(ending_lines) * 23 + 30
    total_h += 58  # FIN ! banner + clean white bottom margin

    canvas = Image.new("L", (width, total_h), 255)
    draw = ImageDraw.Draw(canvas)

    # 1. Header ribbon + BIG comic title
    cur = 14
    draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + 32], radius=10, fill=0)
    tag = "MINI BD"
    draw.text((width // 2, cur + 16), tag, fill=255, font=font_tag, anchor="mm")
    _draw_star(draw, pad_x + 24, cur + 16, 7.5, 3.2, fill=255)
    _draw_star(draw, width - pad_x - 24, cur + 16, 7.5, 3.2, fill=255)
    cur += 42

    for line in title_lines:
        draw.text((width // 2, cur + 15), line, fill=0, font=font_title, anchor="mm")
        cur += 32
    cur += 4
    draw.line([(pad_x + 28, cur), (width - pad_x - 28, cur)], fill=0, width=2)
    cur += 12

    def draw_bubble_block(lines: list[str], bw: int, bh: int, bside: str, tail_h: int, font: ImageFont.ImageFont, line_h: int, points_down: bool) -> int:
        if bside == "right":
            bx1 = width - pad_x
            bx0 = bx1 - bw
        else:
            bx0 = pad_x
            bx1 = bx0 + bw
        _draw_speech_bubble(draw, bx0, cur, bx1, cur + bh, tail_side=bside, tail_h=tail_h, points_down=points_down)
        center_x = bx0 + bw // 2
        ty = cur + 11 + line_h // 2
        for ln in lines:
            draw.text((center_x, ty), ln, fill=0, font=font, anchor="mm")
            ty += line_h
        return bh + tail_h

    # 2. Comic Panels (Case 1..N)
    for item in prepared:
        # Narration box (cartouche BD, crisp 2px outline to avoid heavy black bars)
        if item["cap_lines"]:
            cap_h = item["cap_h"]
            draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + cap_h], radius=5, fill=255, outline=0, width=2)
            cy = cur + 6 + 10
            for ln in item["cap_lines"]:
                draw.text((width // 2, cy), ln, fill=0, font=font_caption, anchor="mm")
                cy += 21
            cur += cap_h + 6

        # Primary speech bubble
        if item["b1_lines"]:
            used = draw_bubble_block(
                item["b1_lines"], item["b1_w"], item["b1_h"], item["side"],
                item["b1_tail"], font_bubble, 27,
                points_down=(item["b2_lines"] != [] or item["art"] is not None),
            )
            cur += used + (4 if item["b2_lines"] else (2 if item["b1_tail"] else 6))

        # Optional reply bubble on opposite side (true 2-character BD exchange!)
        if item["b2_lines"]:
            used = draw_bubble_block(
                item["b2_lines"], item["b2_w"], item["b2_h"], item["side2"],
                item["b2_tail"], font_bubble2, 25,
                points_down=(item["art"] is not None),
            )
            cur += used + (2 if item["b2_tail"] else 6)

        # Panel art frame (with numbered corner badge + optional SFX starburst!)
        art = item["art"]
        if art is not None:
            frame_h = item["art_h"]
            fx0, fy0, fx1, fy1 = pad_x, cur, width - pad_x, cur + frame_h
            draw.rounded_rectangle([fx0, fy0, fx1, fy1], radius=10, fill=255, outline=0, width=2)
            canvas.paste(art, (fx0 + (panel_w - art.width) // 2, fy0 + 8))

            # Numbered case badge (top-left)
            draw.ellipse([fx0 + 7, fy0 + 7, fx0 + 35, fy0 + 35], fill=0, outline=255, width=2)
            draw.text((fx0 + 21, fy0 + 21), str(item["idx"]), fill=255, font=font_num, anchor="mm")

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
            sfx = item["sfx"]
            if sfx:
                sb = draw.textbbox((0, 0), sfx, font=font_sfx)
                sw = sb[2] - sb[0]
                cx = width - pad_x - max(46, sw // 2 + 18) if item["side"] == "left" else pad_x + max(46, sw // 2 + 18)
                cy = cur + 10
                _draw_starburst(draw, cx, cy, max(44, sw * 0.68 + 12), 18, spikes=10, fill=255, outline=0, width=2)
                draw.text((cx, cy), sfx, fill=0, font=font_sfx, anchor="mm")
                cur += 28
            cur += 12

    # 3. Optional closing punchline / mini moral box
    if ending_lines:
        eb_h = len(ending_lines) * 23 + 18
        draw.rounded_rectangle([pad_x + 8, cur, width - pad_x - 8, cur + eb_h], radius=10, fill=255, outline=0, width=2)
        ey = cur + 9 + 11
        for ln in ending_lines:
            draw.text((width // 2, ey), ln, fill=0, font=font_end_note, anchor="mm")
            ey += 23
        cur += eb_h + 12

    # 4. Clean comic ending banner + white bottom breathing room
    draw.line([(pad_x + 12, cur + 13), (width // 2 - 48, cur + 13)], fill=0, width=2)
    draw.line([(width // 2 + 48, cur + 13), (width - pad_x - 12, cur + 13)], fill=0, width=2)
    draw.text((width // 2, cur + 13), "FIN !", fill=0, font=font_end, anchor="mm")
    return _to_jpeg(canvas)


def render_knowledge_card(
    title: str,
    facts: list[str],
    takeaway: str,
    cover_bytes: bytes | None = None,
    subtitle: str = "",
    stats: list[dict[str, str]] | None = None,
    wow_fact: str = "",
    quiz: dict[str, str] | None = None,
    width: int = WIDTH,
) -> bytes:
    """Rich, collectible 384px encyclopedia card with big illustration, stats grid, facts, wow-box & upside-down quiz."""
    pad_x = 16
    inner_w = width - pad_x * 2

    font_tag = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_title = _load_font(FONT_BOLD_CANDIDATES, 28)
    font_sub = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_stat_lbl = _load_font(FONT_BOLD_CANDIDATES, 14)
    font_stat_val = _load_font(FONT_BOLD_CANDIDATES, 18)
    font_fact = _load_font(FONT_REGULAR_CANDIDATES, 21)
    font_lbl = _load_font(FONT_BOLD_CANDIDATES, 17)
    font_wow = _load_font(FONT_BOLD_CANDIDATES, 20)
    font_quiz_ans = _load_font(FONT_BOLD_CANDIDATES, 17)

    scratch = ImageDraw.Draw(Image.new("L", (width, 100), 255))
    title_lines = _wrap_text(scratch, title.strip().upper() or "DÉCOUVERTE", font_title, inner_w - 14)[:2]
    sub_lines = _wrap_text(scratch, subtitle.strip(), font_sub, inner_w - 14)[:2] if subtitle.strip() else []
    stat_items = [s for s in (stats or [])[:3] if s.get("label") and s.get("value")]
    fact_blocks = [_wrap_text(scratch, f.strip(), font_fact, inner_w - 40) for f in facts[:4] if f.strip()]
    wow_lines = _wrap_text(scratch, wow_fact.strip(), font_wow, inner_w - 28) if wow_fact.strip() else []
    q_text = str((quiz or {}).get("question", "")).strip()
    q_ans = str((quiz or {}).get("answer", "")).strip()
    q_lines = _wrap_text(scratch, q_text, font_wow, inner_w - 28) if q_text else []
    take_lines = _wrap_text(scratch, takeaway.strip(), font_fact, inner_w - 28) if takeaway.strip() else []
    cover_img = _prepare_cover(cover_bytes, target_w=inner_w - 12, max_h=330) if cover_bytes else None

    # Measure total height accurately
    y = 20 + 44 + len(title_lines) * 34
    if sub_lines:
        y += len(sub_lines) * 22 + 8
    y += 10
    if cover_img is not None:
        y += cover_img.height + 24
    if stat_items:
        y += 62 + 16
    for lines in fact_blocks:
        y += max(30, len(lines) * 26) + 16
    if wow_lines:
        y += 32 + len(wow_lines) * 26 + 32
    if q_lines:
        q_ans_h = 42 if q_ans else 0
        y += 32 + len(q_lines) * 26 + q_ans_h + 30
    if take_lines:
        y += 30 + len(take_lines) * 26 + 30
    y += 28

    canvas = Image.new("L", (width, y), 255)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([7, 7, width - 7, y - 7], radius=14, outline=0, width=3)

    # 1. Header ribbon + stars + BIG title + subtitle
    cur = 20
    draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + 34], radius=9, fill=0)
    draw.text((width // 2, cur + 17), "FICHE DÉCOUVERTE", fill=255, font=font_tag, anchor="mm")
    _draw_star(draw, pad_x + 22, cur + 17, 7.5, 3.2, fill=255)
    _draw_star(draw, width - pad_x - 22, cur + 17, 7.5, 3.2, fill=255)
    cur += 44

    for line in title_lines:
        draw.text((width // 2, cur + 15), line, fill=0, font=font_title, anchor="mm")
        cur += 34
    if sub_lines:
        for line in sub_lines:
            draw.text((width // 2, cur + 10), line, fill=0, font=font_sub, anchor="mm")
            cur += 22
        cur += 8
    cur += 8

    # 2. Big crisp illustration
    if cover_img is not None:
        box_x0 = (width - cover_img.width) // 2 - 6
        box_x1 = box_x0 + cover_img.width + 12
        draw.rounded_rectangle([box_x0, cur, box_x1, cur + cover_img.height + 12], radius=10, outline=0, width=2)
        canvas.paste(cover_img, (box_x0 + 6, cur + 6))
        cur += cover_img.height + 24

    # 3. 3-column mini stats grid (ID-card feel!)
    if stat_items:
        n = len(stat_items)
        gap = 8
        box_w = (inner_w - gap * (n - 1)) // n
        box_h = 62
        for i, st in enumerate(stat_items):
            bx0 = pad_x + i * (box_w + gap)
            bx1 = bx0 + box_w
            draw.rounded_rectangle([bx0, cur, bx1, cur + box_h], radius=8, fill=255, outline=0, width=2)
            draw.line([(bx0 + 6, cur + 24), (bx1 - 6, cur + 24)], fill=0, width=1)
            cx = (bx0 + bx1) // 2
            lbl_s = st["label"][:12]
            val_s = st["value"]
            draw.text((cx, cur + 13), lbl_s, fill=0, font=font_stat_lbl, anchor="mm")
            # Auto-fit stat value font so it never overflows the box edges
            fit_font = font_stat_val
            for fsz in (18, 16, 14, 12):
                cand = _load_font(FONT_BOLD_CANDIDATES, fsz)
                if draw.textbbox((0, 0), val_s, font=cand)[2] <= box_w - 10:
                    fit_font = cand
                    break
                fit_font = cand
            draw.text((cx, cur + 43), val_s, fill=0, font=fit_font, anchor="mm")
        cur += box_h + 16

    # 4. Numbered facts (bigger 21px text, generous breathing room)
    for idx, lines in enumerate(fact_blocks, 1):
        draw.ellipse([pad_x, cur + 1, pad_x + 28, cur + 29], fill=0)
        draw.text((pad_x + 14, cur + 15), str(idx), fill=255, font=font_lbl, anchor="mm")
        fy = cur
        for line in lines:
            draw.text((pad_x + 38, fy), line, fill=0, font=font_fact)
            fy += 26
        cur = max(cur + 30, fy) + 16

    # 5. Highlighted "FAIT INCROYABLE !" callout box
    if wow_lines:
        box_h = 34 + len(wow_lines) * 26 + 14
        draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + box_h], radius=10, outline=0, width=2)
        draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + 28], radius=9, fill=0)
        draw.rectangle([pad_x, cur + 16, width - pad_x, cur + 28], fill=0)
        draw.text((width // 2, cur + 14), "FAIT INCROYABLE !", fill=255, font=font_lbl, anchor="mm")
        _draw_star(draw, pad_x + 20, cur + 14, 6.5, 2.8, fill=255)
        _draw_star(draw, width - pad_x - 20, cur + 14, 6.5, 2.8, fill=255)
        wy = cur + 36
        for line in wow_lines:
            draw.text((width // 2, wy + 12), line, fill=0, font=font_wow, anchor="mm")
            wy += 26
        cur += box_h + 16

    # 6. Interactive MINI QUIZ with upside-down answer!
    if q_lines:
        q_ans_h = 42 if q_ans else 0
        box_h = 32 + len(q_lines) * 26 + q_ans_h + 14
        draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + box_h], radius=10, outline=0, width=2)
        draw.text((width // 2, cur + 16), "MINI QUIZ", fill=0, font=font_lbl, anchor="mm")
        qy = cur + 32
        for line in q_lines:
            draw.text((width // 2, qy + 12), line, fill=0, font=font_wow, anchor="mm")
            qy += 26
        if q_ans:
            qy += 6
            for dx in range(pad_x + 14, width - pad_x - 14, 9):
                draw.line([(dx, qy), (min(dx + 4, width - pad_x - 14), qy)], fill=0, width=1)
            # Render answer upside-down on a tiny strip so the kid has to flip the paper to peek!
            ans_strip = Image.new("L", (inner_w - 20, 26), 255)
            adraw = ImageDraw.Draw(ans_strip)
            adraw.text((ans_strip.width // 2, 13), f"Rép. : {q_ans}", fill=0, font=font_quiz_ans, anchor="mm")
            canvas.paste(ans_strip.rotate(180), (pad_x + 10, qy + 10))
        cur += box_h + 16

    # 7. Takeaway closing box
    if take_lines:
        box_h = 30 + len(take_lines) * 26 + 14
        draw.rounded_rectangle([pad_x, cur, width - pad_x, cur + box_h], radius=9, outline=0, width=2)
        draw.text((width // 2, cur + 15), "À RETENIR", fill=0, font=font_lbl, anchor="mm")
        ty = cur + 31
        for line in take_lines:
            draw.text((width // 2, ty + 12), line, fill=0, font=font_fact, anchor="mm")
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
