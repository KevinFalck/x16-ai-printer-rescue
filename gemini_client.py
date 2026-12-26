"""Lightweight zero-dependency Gemini API client (kid-friendly STT + fast image generation)."""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

LANGUAGE_NAMES = {
    "0": "zh",
    "1": "en",
    "2": "zh",
    "3": "fr",
    "4": "de",
    "5": "es",
    "6": "it",
    "7": "ja",
    "8": "ko",
}

# gemini-3-flash-preview tested far more accurate on young children's French speech
DEFAULT_STT_MODELS = (
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
)

# gemini-3.1-flash-lite-image: ~2.6s (~0.03 EUR/drawing) vs gemini-3.1-flash-image: ~7.5-9.9s (~0.06 EUR)
# Override anytime via IMAGE_MODEL=gemini-3.1-flash-image in .env
DEFAULT_IMAGE_MODELS = (
    "gemini-3.1-flash-lite-image",
    "gemini-3.1-flash-image",
    "gemini-2.5-flash-image",
)


def load_env_file(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


class GeminiClient:
    def __init__(self, env_path: Path | None = None) -> None:
        base_env = load_env_file(env_path or (Path(__file__).parent / ".env"))
        self.api_key = os.environ.get("GEMINI_API_KEY") or base_env.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY missing (set in .env or environment).")

        custom_stt = os.environ.get("STT_MODEL") or base_env.get("STT_MODEL")
        custom_img = os.environ.get("IMAGE_MODEL") or base_env.get("IMAGE_MODEL")
        self.stt_models = (custom_stt, *DEFAULT_STT_MODELS) if custom_stt else DEFAULT_STT_MODELS
        self.image_models = (custom_img, *DEFAULT_IMAGE_MODELS) if custom_img else DEFAULT_IMAGE_MODELS
        raw_panels = os.environ.get("STORY_PANELS") or base_env.get("STORY_PANELS") or "3"
        try:
            self.story_panels = max(1, min(3, int(raw_panels)))
        except ValueError:
            self.story_panels = 3

    def _post_json(self, model: str, payload: dict, timeout: float) -> dict:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def transcribe_mp3(self, mp3_bytes: bytes, language_id: str = "3") -> str:
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            lang_hint = (
                "Cet audio est enregistré par un jeune ENFANT francophone qui dicte une idée de dessin à une imprimante. "
                "Il peut parler vite, mal articuler, zozoter ou répéter un mot. "
                "Comprends ce qu'il veut dessiner en français (corrige les bégaiements comme 'un un' ou 'et et', "
                "retire les hésitations 'euh', et résous les légères confusions phonétiques d'enfant pour retrouver "
                "des mots français naturels). N'invente rien qui ne soit pas dans l'audio. "
                "Réponds UNIQUEMENT par la description propre et courte en français à dessiner."
            )
        else:
            lang_hint = (
                f"This audio is spoken by a young child in language '{lang}' requesting a drawing. "
                "Handle slight mispronunciation and repetitions naturally without inventing content. "
                "Reply ONLY with the clean short drawing subject."
            )

        b64 = base64.b64encode(mp3_bytes).decode("ascii")
        payload = {
            "contents": [{
                "parts": [
                    {"text": lang_hint},
                    {"inline_data": {"mime_type": "audio/mp3", "data": b64}},
                ]
            }]
        }
        last_err: Exception | None = None
        for model in self.stt_models:
            try:
                data = self._post_json(model, payload, timeout=12.0)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = " ".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if text:
                    return text.strip("\"' ")
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"STT failed across models {self.stt_models}: {last_err}")

    def generate_story(self, subject: str, language_id: str = "3", num_panels: int | None = None) -> dict:
        """Generate a short, punchy kids' comic/BD script in JSON (title, characters_en, panels)."""
        count = max(1, min(3, num_panels if num_panels is not None else self.story_panels))
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            prompt = (
                f"Crée une mini bande dessinée (BD) drôle, dynamique et super simple pour un enfant de 5 à 8 ans "
                f"sur le thème : « {subject} ».\n"
                f"Consignes STRICTES (format imprimante thermique 58 mm, texte TRÈS court et GROS) :\n"
                f"- Exactement {count} cases (début, péripétie rigolote, chute joyeuse).\n"
                "- title : titre court et accrocheur (2 à 5 mots max).\n"
                "- characters_en : description visuelle TRÈS précise en anglais du ou des héros (pour qu'ils soient "
                "identiques dans chaque case, ex: 'a cute little pirate cat named Sullivan wearing a bandana and striped shirt').\n"
                "- Pour chaque case :\n"
                "  * scene_en : action et décor simples en anglais (sans texte, sans bulles).\n"
                "  * bubble : UNE seule bulle de dialogue rigolote et très courte en français (8 mots MAX, phrases simples !).\n"
                "  * caption : mini bandeau optionnel (0 à 4 mots max, sinon \"\").\n"
                "  * sfx : onomatopée courte optionnelle en MAJUSCULES (ex: \"SPLASH !\", \"MIAM !\", \"AHOY !\", ou \"\").\n"
                "  * side : alterne \"left\", \"right\", \"left\".\n"
                "- Contenu bienveillant (si l'enfant parle de 'chasser', transforme en 'observer / retrouver').\n"
                "Réponds UNIQUEMENT en JSON valide sans markdown :\n"
                '{"title": "...", "characters_en": "...", "panels": [{"scene_en": "...", "caption": "...", "bubble": "...", "sfx": "...", "side": "left"}]}'
            )
        else:
            prompt = (
                f"Create a short, funny {count}-panel kids' comic strip (ages 5-8) about: '{subject}'. "
                "Keep each speech bubble VERY short (max 8 words) and easy to read. "
                'Reply ONLY with valid JSON: {"title": "...", "characters_en": "...", '
                '"panels": [{"scene_en": "...", "caption": "", "bubble": "...", "sfx": "BOOM!", "side": "left"}]}'
            )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        last_err: Exception | None = None
        for model in self.stt_models:
            try:
                data = self._post_json(model, payload, timeout=16.0)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw_txt = "".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if raw_txt.startswith("```"):
                    raw_txt = raw_txt.strip("`").lstrip("json").strip()
                parsed = json.loads(raw_txt)
                raw_panels = parsed.get("panels")
                if parsed.get("title") and isinstance(raw_panels, list) and raw_panels:
                    panels: list[dict[str, str]] = []
                    for i, p in enumerate(raw_panels[:count]):
                        if not isinstance(p, dict):
                            continue
                        default_side = "left" if i % 2 == 0 else "right"
                        side = str(p.get("side", default_side)).strip().lower()
                        if side not in ("left", "right"):
                            side = default_side
                        panels.append({
                            "scene_en": str(p.get("scene_en", "")).strip(),
                            "caption": str(p.get("caption", "")).strip(),
                            "bubble": str(p.get("bubble", "")).strip(),
                            "sfx": str(p.get("sfx", "")).strip().upper()[:14],
                            "side": side,
                        })
                    if panels:
                        return {
                            "title": str(parsed["title"]).strip(),
                            "characters_en": str(parsed.get("characters_en", "")).strip(),
                            "panels": panels,
                        }
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"Story generation failed across models {self.stt_models}: {last_err}")

    def generate_knowledge_card(self, subject: str, language_id: str = "3") -> dict:
        """Generate a fun, accurate educational flashcard (title, 3 facts, takeaway)."""
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            prompt = (
                f"Crée une carte de connaissance ludique, claire et exacte pour un enfant de 6 à 10 ans "
                f"sur le sujet : « {subject} ».\n"
                "Réponds UNIQUEMENT en JSON valide sans markdown :\n"
                '{"title": "Titre court", "facts": ["Fait 1 (15 mots max)", "Fait 2 (15 mots max)", "Fait 3 (15 mots max)"], "takeaway": "Phrase courte à retenir"}'
            )
        else:
            prompt = (
                f"Create a fun, accurate educational flashcard for kids ages 6-10 about: '{subject}'. "
                'Reply ONLY with valid JSON: {"title": "...", "facts": ["...", "...", "..."], "takeaway": "..."}'
            )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        last_err: Exception | None = None
        for model in self.stt_models:
            try:
                data = self._post_json(model, payload, timeout=14.0)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw_txt = "".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if raw_txt.startswith("```"):
                    raw_txt = raw_txt.strip("`").lstrip("json").strip()
                parsed = json.loads(raw_txt)
                if parsed.get("title") and isinstance(parsed.get("facts"), list):
                    return {
                        "title": str(parsed["title"]).strip(),
                        "facts": [str(x).strip() for x in parsed["facts"] if str(x).strip()][:4],
                        "takeaway": str(parsed.get("takeaway", "")).strip(),
                    }
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"Knowledge card generation failed across models {self.stt_models}: {last_err}")

    def generate_image(self, prompt: str) -> tuple[bytes, str, str]:
        """Returns (image_bytes, mime_type, model_used)."""
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE"]},
        }
        last_err: Exception | None = None
        for model in self.image_models:
            try:
                data = self._post_json(model, payload, timeout=25.0)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                for p in parts:
                    inl = p.get("inlineData") or p.get("inline_data")
                    if inl and inl.get("data"):
                        raw = base64.b64decode(inl["data"])
                        mime = inl.get("mimeType") or inl.get("mime_type") or "image/jpeg"
                        return raw, mime, model
                last_err = RuntimeError(f"No image part returned by {model}")
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"Image generation failed across models {self.image_models}: {last_err}")
