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
            "Folk art black-and-white paper-cut silhouette illustration of: {subject}. "
            "Bold crisp cut-out shapes, decorative clean white negative-space patterns inside solid black forms, "
            "pure white background, maximum binary contrast, ideal for a 58mm thermal printer, no text."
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

# Confirmed/assigned netType IDs that render crisp Pillow French typography + parallel Gemini art
POSTIT_NET_TYPES = {"8"}
KNOWLEDGE_NET_TYPES = {"9"}
STORY_NET_TYPES = {"10", "12"}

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
