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
            "Cute minimalist sticky-note memo design in crisp black-and-white ink featuring: {subject}. "
            "Clean thin hand-drawn rounded frame on pure white background with a small charming illustration "
            "and neat horizontal memo lines or blank writing space inside, high contrast for a 58mm thermal printer, "
            "no text unless explicitly requested."
        ),
    ),
    9: StylePreset(
        key="knowledge_card",
        label_fr="Cartes de connaissance",
        prompt_template=(
            "Clean educational black-and-white flashcard illustration in French about: {subject}. "
            "Crisp thin rounded card border on pure white background, clear central line-art diagram/icon "
            "of the subject, short accurate French title at top in clean bold sans-serif lettering, "
            "minimal clear French visual labels, high contrast, designed for a 58mm thermal printer."
        ),
    ),
    10: StylePreset(
        key="storybook",
        label_fr="Livre d'images d'histoire",
        prompt_template=(
            "Whimsical children's storybook black-and-white pen-and-ink illustration of: {subject}. "
            "Charming cozy narrative scene with clear foreground character and delicate crisp background details, "
            "high contrast black ink on pure bright white background, optimized for a 58mm thermal printer, no text."
        ),
    ),
}

DEFAULT_STYLE_ID = 1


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
