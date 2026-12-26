"""Art style definitions and thermal-printer image post-processing for X16."""
from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageEnhance, ImageOps


@dataclass(frozen=True)
class StylePreset:
    key: str
    label_fr: str
    prompt_template: str


# Default netType mapping (1..10). Update IDs cleanly if testing reveals a different order.
STYLES: dict[int, StylePreset] = {
    1: StylePreset(
        key="simple_drawing",
        label_fr="Dessin simple",
        prompt_template=(
            "Cute minimalist simple black-and-white doodle drawing of: {subject}. "
            "Very clean bold black ink outlines on a pure solid white background, "
            "simple shapes, generous white space, zero gray shading, zero hatching, "
            "no text, no border, centered, ideal for a 58mm thermal sticker printer."
        ),
    ),
    2: StylePreset(
        key="line_art",
        label_fr="Art linéaire",
        prompt_template=(
            "Elegant crisp black-and-white vector line art illustration of: {subject}. "
            "Refined uniform black ink contours on a pure solid white background, "
            "high contrast coloring-book quality, clean fine details, no solid gray fills, "
            "no gradients, no text, no border, centered, optimized for a 58mm thermal printer."
        ),
    ),
    3: StylePreset(
        key="sketch",
        label_fr="Esquisse",
        prompt_template=(
            "Expressive black-and-white pencil sketch illustration of: {subject}. "
            "Clean graphite strokes and light artistic cross-hatching on a pure bright white background, "
            "high contrast suitable for thermal printing, crisp focal lines, no dark messy muddiness, "
            "no text, no border, centered."
        ),
    ),
    4: StylePreset(
        key="anime",
        label_fr="Animé",
        prompt_template=(
            "High-quality Japanese anime / manga black-and-white ink illustration of: {subject}. "
            "Crisp dynamic ink lines, expressive anime eyes/details, pure solid white background, "
            "subtle clean comic screentone accents kept high contrast for a 58mm thermal printer, "
            "no text, no speech bubbles, centered."
        ),
    ),
    5: StylePreset(
        key="cartoon",
        label_fr="Dessin animé",
        prompt_template=(
            "Charming playful cartoon illustration in crisp black-and-white ink of: {subject}. "
            "Thick rounded cheerful black outlines on a pure solid white background, expressive character, "
            "high contrast coloring-book aesthetic, minimal clean shading, no text, no border, centered, "
            "optimized for a 58mm thermal printer."
        ),
    ),
    6: StylePreset(
        key="ink_painting",
        label_fr="Peinture à l'encre",
        prompt_template=(
            "Traditional East Asian sumi-e ink brush painting in pure black ink on solid bright white paper of: {subject}. "
            "Confident calligraphic brushstrokes, minimalist negative space, graceful high-contrast silhouette, "
            "clean enough for a 58mm thermal printer without muddy gray background, no red seal, no text."
        ),
    ),
    7: StylePreset(
        key="paper_cut",
        label_fr="Découpage papier",
        prompt_template=(
            "Cute simple black-and-white coloring-book illustration of: {subject}. "
            "One cohesive centered subject with thick clean bold black ink outlines and pure solid white interior, "
            "simple friendly shapes easy for a child to color and cut out, zero background clutter, zero gray shading, "
            "do NOT draw any scissors, dashed lines, or border frame (the app adds the exact scissor-cut outline automatically), "
            "no text, centered on a pure solid white background."
        ),
    ),
    8: StylePreset(
        key="post_it",
        label_fr="Post-it",
        prompt_template=(
            "Small cute minimalist black-and-white doodle icon illustrating: {subject}. "
            "Very simple bold clean outlines on pure solid white background, unshaded interiors, "
            "no frame, no text, no lines, centered (the app adds the sticky-note frame and lines)."
        ),
    ),
    9: StylePreset(
        key="knowledge_card",
        label_fr="Cartes de connaissance",
        prompt_template=(
            "Rich detailed accurate black-and-white kids' encyclopedia illustration of: {subject}. "
            "Crisp bold black ink outlines on pure solid white background, clean unshaded white interiors, "
            "do NOT fill animals, objects, or water in solid black, charming natural-history book style, "
            "no text, no labels, no border (text is typeset separately)."
        ),
    ),
    10: StylePreset(
        key="storybook",
        label_fr="Livre d'images d'histoire",
        prompt_template=(
            "Cute children's comic-book panel black-and-white ink illustration of: {subject}. "
            "Bold expressive clean black outlines on a pure solid white background, minimal shading, "
            "coloring-friendly clear shapes, no text, no speech bubbles, no letters, no border, centered, "
            "optimized for a 58mm thermal printer."
        ),
    ),
    12: StylePreset(
        key="storybook",
        label_fr="Livre d'images d'histoire",
        prompt_template=(
            "Cute children's comic-book panel black-and-white ink illustration of: {subject}. "
            "Bold expressive clean black outlines on a pure solid white background, minimal shading, "
            "coloring-friendly clear shapes, no text, no speech bubbles, no letters, no border, centered, "
            "optimized for a 58mm thermal printer."
        ),
    ),
}

# Confirmed/assigned netType IDs with custom deterministic Pillow post-processing
PAPERCUT_NET_TYPES = {"7"}
POSTIT_NET_TYPES = {"8"}
KNOWLEDGE_NET_TYPES = {"9"}
STORY_NET_TYPES = {"10", "12"}


def _trace_outer_contour(mask_img: Image.Image) -> list[tuple[int, int]]:
    """Trace the ordered outer boundary of a binary (0/255) silhouette using Moore-neighbor tracing."""
    w, h = mask_img.size
    px = mask_img.load()
    start = None
    for y in range(h):
        for x in range(w):
            if px[x, y] > 128:
                start = (x, y)
                break
        if start:
            break
    if not start:
        return []

    dirs = [(-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1)]
    contour: list[tuple[int, int]] = []
    cur = start
    prev_dir = 0
    max_steps = w * h
    for _ in range(max_steps):
        contour.append(cur)
        found = False
        for k in range(8):
            d = (prev_dir + 1 + k) % 8
            nx, ny = cur[0] + dirs[d][0], cur[1] + dirs[d][1]
            if 0 <= nx < w and 0 <= ny < h and px[nx, ny] > 128:
                prev_dir = (d + 4) % 8
                cur = (nx, ny)
                found = True
                break
        if not found or cur == start:
            break
    return contour


def _draw_scissors_icon(draw, cx: float, cy: float, angle_deg: float = -35.0) -> None:
    """Draw a cute, crisp tiny scissors icon right on the dashed cut line."""
    import math
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)

    def rot(dx: float, dy: float) -> tuple[float, float]:
        return (cx + dx * ca - dy * sa, cy + dx * sa + dy * ca)

    draw.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], fill=255)
    draw.line([rot(-3, -4), rot(13, -1)], fill=0, width=2)
    draw.line([rot(-3, 4), rot(13, 1)], fill=0, width=2)
    px, py = rot(2, 0)
    draw.ellipse([px - 2, py - 2, px + 2, py + 2], fill=0)
    for dy in (-6.5, 6.5):
        hx, hy = rot(-8, dy)
        draw.ellipse([hx - 4.5, hy - 4.5, hx + 4.5, hy + 4.5], fill=255, outline=0, width=2)


def render_papercut_outline(img_bytes: bytes, target_width: int = 384, quality: int = 94) -> bytes:
    """Render a clean coloring-book drawing surrounded by a smooth dashed scissor-cut contour + scissors icon."""
    import math
    from PIL import ImageDraw, ImageFilter

    margin = 24
    max_art_w = target_width - margin * 2
    max_art_h = 420

    with Image.open(io.BytesIO(img_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        inv = ImageOps.invert(im)
        bbox = inv.point(lambda p: 255 if p > 40 else 0).getbbox()
        if bbox:
            pad = 6
            im = im.crop((
                max(0, bbox[0] - pad),
                max(0, bbox[1] - pad),
                min(im.width, bbox[2] + pad),
                min(im.height, bbox[3] + pad),
            ))
        scale = min(max_art_w / float(im.width), max_art_h / float(im.height))
        new_w = max(1, int(round(im.width * scale)))
        new_h = max(1, int(round(im.height * scale)))
        im = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
        im = ImageOps.autocontrast(im, cutoff=1)
        im = im.point(lambda p: 0 if p < 185 else 255, mode="L")

    canvas_h = new_h + margin * 2 + 10
    canvas = Image.new("L", (target_width, canvas_h), 255)
    ox = (target_width - new_w) // 2
    oy = margin + 4
    canvas.paste(im, (ox, oy))

    # Build smooth sticker-style dilated silhouette around the drawing
    fg = canvas.point(lambda p: 255 if p < 128 else 0, mode="L")
    sil = fg.filter(ImageFilter.GaussianBlur(radius=9)).point(lambda p: 255 if p > 6 else 0, mode="L")
    sil = sil.filter(ImageFilter.GaussianBlur(radius=5)).point(lambda p: 255 if p > 20 else 0, mode="L")
    # Keep a safe 3px border so the dashed contour never clips off the 384px printable width
    sil_draw = ImageDraw.Draw(sil)
    sil_draw.rectangle([0, 0, target_width - 1, 2], fill=0)
    sil_draw.rectangle([0, canvas_h - 3, target_width - 1, canvas_h - 1], fill=0)
    sil_draw.rectangle([0, 0, 2, canvas_h - 1], fill=0)
    sil_draw.rectangle([target_width - 3, 0, target_width - 1, canvas_h - 1], fill=0)

    contour = _trace_outer_contour(sil)
    out_draw = ImageDraw.Draw(canvas)
    if len(contour) > 30:
        pts = [contour[0]]
        acc = 0.0
        for p in contour[1:]:
            dx = p[0] - pts[-1][0]
            dy = p[1] - pts[-1][1]
            acc += math.hypot(dx, dy)
            if acc >= 4.0:
                pts.append(p)
                acc = 0.0
        dash_len = 2  # ~8px dash
        gap_len = 2   # ~8px gap
        period = dash_len + gap_len
        for i in range(0, len(pts), period):
            seg = pts[i : i + dash_len + 1]
            if len(seg) >= 2:
                out_draw.line(seg, fill=0, width=3)

        sc_idx = min(len(pts) - 1, int(len(pts) * 0.78))
        sx, sy = pts[sc_idx]
        p_prev = pts[(sc_idx - 2) % len(pts)]
        p_next = pts[(sc_idx + 2) % len(pts)]
        ang = math.degrees(math.atan2(p_next[1] - p_prev[1], p_next[0] - p_prev[0]))
        _draw_scissors_icon(out_draw, max(18, min(target_width - 18, sx)), max(18, min(canvas_h - 18, sy)), angle_deg=ang)
    else:
        x0, y0, x1, y1 = 10, 10, target_width - 10, canvas_h - 10
        for x in range(x0, x1, 14):
            out_draw.line([(x, y0), (min(x + 8, x1), y0)], fill=0, width=3)
            out_draw.line([(x, y1), (min(x + 8, x1), y1)], fill=0, width=3)
        for y in range(y0, y1, 14):
            out_draw.line([(x0, y), (x0, min(y + 8, y1))], fill=0, width=3)
            out_draw.line([(x1, y), (x1, min(y + 8, y1))], fill=0, width=3)
        _draw_scissors_icon(out_draw, x0 + 24, y0, angle_deg=0)

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()

DEFAULT_STYLE_ID = 1


def build_comic_panel_prompt(characters_en: str, scene_en: str, panel_index: int = 1) -> str:
    """Build a consistent, text-free black-and-white BD panel illustration prompt."""
    chars = (characters_en or "a cute friendly hero").strip()
    scene = (scene_en or "having a joyful adventure").strip()
    return (
        f"Single square black-and-white children's comic-book (BD) panel illustration (#{panel_index}). "
        f"Characters: {chars}. "
        f"Action/scene: {scene}. "
        "Style: charming European kids' comic ink drawing, bold crisp black outlines on a pure solid white background, "
        "expressive faces and poses, very clean open white areas easy to color, zero gray wash, zero muddy shading. "
        "Do NOT fill characters, animals, clothes, or water in solid black — keep all interiors pure white inside crisp outlines. "
        "STRICTLY NO text, NO words, NO letters, NO numbers, NO speech bubbles, NO sound effects, NO outer frame border."
    )


def get_style(net_type: int | str | None) -> StylePreset:
    try:
        sid = int(str(net_type).strip())
    except (ValueError, TypeError):
        sid = DEFAULT_STYLE_ID
    return STYLES.get(sid, STYLES[DEFAULT_STYLE_ID])


def build_image_prompt(subject: str, net_type: int | str | None) -> tuple[str, StylePreset]:
    preset = get_style(net_type)
    clean_subject = subject.strip() or "un petit chat mignon"
    return preset.prompt_template.format(subject=clean_subject), preset


def optimize_for_thermal(img_bytes: bytes, target_width: int = 384, quality: int = 92) -> bytes:
    """Resize and boost contrast for crisp 58mm thermal printer output (JPEG)."""
    with Image.open(io.BytesIO(img_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        if im.width > target_width:
            ratio = target_width / float(im.width)
            new_height = max(1, int(round(im.height * ratio)))
            im = im.resize((target_width, new_height), Image.Resampling.LANCZOS)
        # Mild contrast + white background push for clean black lines without losing sketch tones
        im = ImageOps.autocontrast(im, cutoff=1)
        im = ImageEnhance.Contrast(im).enhance(1.35)
        im = ImageEnhance.Sharpness(im).enhance(1.25)
        rgb = im.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()
