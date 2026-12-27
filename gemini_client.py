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
        raw_panels = os.environ.get("STORY_PANELS") or base_env.get("STORY_PANELS") or "4"
        try:
            self.story_panels = max(1, min(6, int(raw_panels)))
        except ValueError:
            self.story_panels = 4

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
        """Generate a rich, funny kids' comic/BD script in JSON (title, characters_en, panels, ending)."""
        count = max(1, min(6, num_panels if num_panels is not None else self.story_panels))
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            prompt = (
                f"Crée une vraie petite bande dessinée (BD) drôle, rythmée et captivante pour un enfant de 5 à 8 ans "
                f"sur le thème : « {subject} ».\n"
                f"Consignes STRICTES (format BD thermique 58 mm, facile et super agréable à lire) :\n"
                f"- Exactement {count} cases formant une vraie aventure complète : "
                "Case 1 (départ / mission), Case 2 (rencontre avec un allié ou indice drôle), "
                "Case 3 (péripétie rigolote / petit obstacle surprise), Case 4 (réussite et chute joyeuse) !\n"
                "- title : titre court et fun (2 à 5 mots max).\n"
                "- characters_en : description visuelle PRÉCISE en anglais du héros ET de son allié éventuel "
                "(pour garder la même apparence dans toutes les cases, sans gros aplats sombres/noirs, ex: 'Sullivan, a cheerful 6-year-old boy pirate "
                "with a bandana, striped shirt and wooden sword; and Coco, a tiny friendly parrot').\n"
                "- ending : petite phrase de fin rigolote ou morale douce (6 à 12 mots max).\n"
                "- Pour chaque case :\n"
                "  * scene_en : action vivante et décor détaillé en anglais (sans texte, sans bulles).\n"
                "  * caption : cartouche narratif court en haut de la case (6 à 10 mots, raconte vraiment l'histoire !).\n"
                "  * bubble : bulle principale vivante et drôle en français (6 à 12 mots max).\n"
                "  * bubble2 : DEUXIÈME petite bulle de réponse d'un autre personnage (ou du héros qui s'exclame) "
                "sur au moins 2 cases (5 à 9 mots max, sinon \"\").\n"
                "  * sfx : onomatopée courte en MAJUSCULES (ex: \"SPLASH !\", \"AHOY !\", \"CRAC !\", \"MIAM !\", \"YOUPI !\").\n"
                "  * side : alterne \"left\", \"right\", \"left\", \"right\".\n"
                "- Contenu bienveillant (si l'enfant parle de 'chasser', transforme en 'observer / retrouver').\n"
                "Réponds UNIQUEMENT en JSON valide sans markdown :\n"
                '{"title": "...", "characters_en": "...", "ending": "...", '
                '"panels": [{"scene_en": "...", "caption": "...", "bubble": "...", "bubble2": "...", "sfx": "...", "side": "left"}]}'
            )
        else:
            prompt = (
                f"Create a lively, complete {count}-panel kids' comic strip (ages 5-8) about: '{subject}'. "
                "Include a real beginning, a funny friend/clue, a playful twist, and a happy ending. "
                "Include short captions (6-10 words), expressive speech bubbles (6-12 words), "
                "and optional reply bubbles (bubble2) on at least 2 panels. "
                'Reply ONLY with valid JSON: {"title": "...", "characters_en": "...", "ending": "...", '
                '"panels": [{"scene_en": "...", "caption": "...", "bubble": "...", "bubble2": "...", "sfx": "BOOM!", "side": "left"}]}'
            )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        last_err: Exception | None = None
        for model in self.stt_models:
            try:
                data = self._post_json(model, payload, timeout=18.0)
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
                            "bubble2": str(p.get("bubble2", "")).strip(),
                            "sfx": str(p.get("sfx", "")).strip().upper()[:14],
                            "side": side,
                        })
                    if panels:
                        return {
                            "title": str(parsed["title"]).strip(),
                            "characters_en": str(parsed.get("characters_en", "")).strip(),
                            "ending": str(parsed.get("ending", "")).strip(),
                            "panels": panels,
                        }
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"Story generation failed across models {self.stt_models}: {last_err}")

    def generate_knowledge_card(self, subject: str, language_id: str = "3") -> dict:
        """Generate a rich, collectible kids' encyclopedia flashcard with stats, facts, wow-fact & upside-down quiz."""
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            prompt = (
                f"Crée une SUPER fiche encyclopédie illustrée pour un enfant de 6 à 10 ans (style Images Doc / Curionautes) "
                f"sur le sujet : « {subject} ».\n"
                "Consignes : informations 100 % exactes, passionnantes, vivantes et accessibles.\n"
                "Réponds UNIQUEMENT en JSON valide sans markdown avec ces clés exactes :\n"
                "{\n"
                '  "title": "Titre court (2 à 4 mots)",\n'
                '  "subtitle": "Catégorie courte (ex: Mammifère marin • Océans)",\n'
                '  "stats": [\n'
                '    {"label": "MOT CLÉ 1", "value": "Court (ex: 12 m)"},\n'
                '    {"label": "MOT CLÉ 2", "value": "Court (ex: 8 t)"},\n'
                '    {"label": "MOT CLÉ 3", "value": "1 mot (ex: Carnivore)"}\n'
                "  ],\n"
                '  "facts": [\n'
                '    "Fait passionnant 1 (15 à 24 mots, clair et précis)",\n'
                '    "Fait passionnant 2 (15 à 24 mots)",\n'
                '    "Fait passionnant 3 (15 à 24 mots)",\n'
                '    "Fait passionnant 4 (15 à 24 mots)"\n'
                "  ],\n"
                '  "wow_fact": "Un record ou secret incroyable qui épate (12 à 20 mots)",\n'
                '  "quiz": {"question": "Question rigolote et facile ? (10 à 16 mots)", "answer": "Réponse courte (1 à 5 mots)"},\n'
                '  "takeaway": "Phrase courte à retenir (8 à 14 mots)"\n'
                "}"
            )
        else:
            prompt = (
                f"Create a rich, accurate kids' encyclopedia card (ages 6-10) about: '{subject}'. "
                'Reply ONLY with valid JSON: {"title": "...", "subtitle": "...", '
                '"stats": [{"label": "...", "value": "..."}, {"label": "...", "value": "..."}, {"label": "...", "value": "..."}], '
                '"facts": ["...", "...", "...", "..."], "wow_fact": "...", '
                '"quiz": {"question": "...", "answer": "..."}, "takeaway": "..."}'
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
                if parsed.get("title") and isinstance(parsed.get("facts"), list):
                    stats_clean = []
                    for st in (parsed.get("stats") or [])[:3]:
                        if isinstance(st, dict) and st.get("label") and st.get("value"):
                            stats_clean.append({
                                "label": str(st["label"]).strip().upper()[:12],
                                "value": str(st["value"]).strip()[:14],
                            })
                    q_raw = parsed.get("quiz") if isinstance(parsed.get("quiz"), dict) else {}
                    quiz_clean = {
                        "question": str(q_raw.get("question", "")).strip(),
                        "answer": str(q_raw.get("answer", "")).strip(),
                    }
                    return {
                        "title": str(parsed["title"]).strip(),
                        "subtitle": str(parsed.get("subtitle", "")).strip(),
                        "stats": stats_clean,
                        "facts": [str(x).strip() for x in parsed["facts"] if str(x).strip()][:4],
                        "wow_fact": str(parsed.get("wow_fact", "")).strip(),
                        "quiz": quiz_clean,
                        "takeaway": str(parsed.get("takeaway", "")).strip(),
                    }
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
        raise RuntimeError(f"Knowledge card generation failed across models {self.stt_models}: {last_err}")

    def generate_narration(self, subject: str, style_label: str = "Dessin simple", language_id: str = "3") -> list[str]:
        """Return 2 short, cheerful spoken French sentences describing the drawing being printed."""
        lang = LANGUAGE_NAMES.get(str(language_id), "fr")
        if lang == "fr":
            fallback = [
                f"C'est parti ! Je prépare ton dessin : {subject}.",
                "Sors vite tes crayons pour le colorier !",
            ]
            prompt = (
                f"Tu es la voix joyeuse et chaleureuse d'une mini-imprimante magique pour un enfant de 6 ans. "
                f"Tu es en train d'imprimer un « {style_label} » de : « {subject} ». "
                "Écris EXACTEMENT 2 phrases courtes, enthousiastes et très simples à lire à voix haute "
                "(10 à 14 mots max par phrase, français naturel, sans emoji ni guillemets).\n"
                'Réponds UNIQUEMENT en JSON valide : ["Phrase 1", "Phrase 2"]'
            )
        else:
            fallback = [f"Here comes your drawing: {subject}!", "Grab your crayons and have fun coloring!"]
            prompt = (
                f"You are a cheerful kids' thermal printer voice. Printing '{style_label}' of '{subject}'. "
                'Reply ONLY with a JSON array of 2 very short enthusiastic sentences (max 12 words each): ["...", "..."]'
            )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        try:
            data = self._post_json(self.stt_models[0], payload, timeout=3.5)
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw_txt = "".join(p.get("text", "") for p in parts if p.get("text")).strip()
            if raw_txt.startswith("```"):
                raw_txt = raw_txt.strip("`").lstrip("json").strip()
            parsed = json.loads(raw_txt)
            if isinstance(parsed, list):
                cleaned = [str(x).strip() for x in parsed if str(x).strip()][:2]
                if cleaned:
                    return cleaned
        except Exception:
            pass
        return fallback

    def rewrite_prompt_visually(self, prompt: str) -> str:
        """Convert a blocked prompt (e.g. brand/IP names) into an original concrete visual description."""
        instruction = (
            "Rewrite this black-and-white kids' coloring-page drawing prompt into a concrete, original, "
            "generic visual description with NO brand names, NO copyrighted character names, NO studio names, "
            "and NO franchise names. Describe simple visual features (appearance, pose, outfit, environment) "
            "while keeping the fun kid-friendly action and ALL thermal-printer style rules intact. "
            "Reply ONLY with the rewritten prompt text, nothing else.\n\n"
            f"Prompt:\n{prompt}"
        )
        payload = {"contents": [{"parts": [{"text": instruction}]}]}
        for model in self.stt_models:
            try:
                data = self._post_json(model, payload, timeout=10.0)
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = " ".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if text and text != prompt:
                    return text
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError):
                continue
        return prompt

    def generate_image(self, prompt: str, allow_rewrite: bool = True) -> tuple[bytes, str, str]:
        """Returns (image_bytes, mime_type, model_used). Auto-rewrites once if model returns empty image."""
        def _try_models(text_prompt: str) -> tuple[tuple[bytes, str, str] | None, bool, Exception | None]:
            saw_empty_image = False
            last_err: Exception | None = None
            payload = {
                "contents": [{"parts": [{"text": text_prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            }
            for model in self.image_models:
                try:
                    data = self._post_json(model, payload, timeout=25.0)
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    for p in parts:
                        inl = p.get("inlineData") or p.get("inline_data")
                        if inl and inl.get("data"):
                            raw = base64.b64decode(inl["data"])
                            mime = inl.get("mimeType") or inl.get("mime_type") or "image/jpeg"
                            return (raw, mime, model), False, None
                    # First model returned no image (often a proper-noun/brand refusal) -> break fast to rewrite
                    saw_empty_image = True
                    last_err = RuntimeError(f"No image part returned by {model}")
                    if allow_rewrite:
                        break
                except urllib.error.HTTPError as exc:
                    last_err = exc
                    # Never swallow billing/auth errors
                    if exc.code in (401, 402, 403):
                        raise
                    continue
                except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                    last_err = exc
                    continue
            return None, saw_empty_image, last_err

        res, saw_empty, err = _try_models(prompt)
        if res is not None:
            return res

        if allow_rewrite and saw_empty:
            print("🔄 Reformulation visuelle auto (nom protégé / image vide)...", flush=True)
            rewritten = self.rewrite_prompt_visually(prompt)
            if rewritten and rewritten != prompt:
                res2, _empty2, err2 = _try_models(rewritten)
                if res2 is not None:
                    return (res2[0], res2[1], res2[2])
                err = err2 or err

        raise RuntimeError(f"Image generation failed across models {self.image_models}: {err}")
