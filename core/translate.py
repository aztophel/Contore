from __future__ import annotations

import asyncio

from deep_translator import GoogleTranslator

try:
    # code -> display name. deep_translator ships the table, so this needs no extra dependency
    from deep_translator.constants import GOOGLE_LANGUAGES_TO_CODES
    LANGUAGES: dict[str, str] = {code.lower(): name for name, code in GOOGLE_LANGUAGES_TO_CODES.items()}
except ImportError:
    LANGUAGES = {}

try:
    from langdetect import detect as _detect_lang
except ImportError:
    _detect_lang = None


def looks_like_translation_failure(text: str) -> bool:
    """The Google backend sometimes returns an HTML error page instead of raising."""
    if not text or not text.strip():
        return True
    return text.strip().lower().startswith(("<!doctype html", "<html"))


def language_name(code: str) -> str:
    name = LANGUAGES.get(code.lower())
    return name.title() if name else code.upper()


async def translate_to_english(text: str) -> tuple[str, str]:
    """Returns (english_text, detected_source_language_code). Raises RuntimeError if the backend keeps failing.
    The source code falls back to "en" if langdetect is missing or can't tell."""
    def _do() -> str:
        return GoogleTranslator(source="auto", target="en").translate(text)

    translated = None
    last_exc = None
    for attempt in range(3):
        try:
            candidate = await asyncio.to_thread(_do)
        except Exception as exc:
            candidate = None
            last_exc = exc
        if candidate and not looks_like_translation_failure(candidate):
            translated = candidate
            break
        await asyncio.sleep(1.0 * (attempt + 1))

    if translated is None:
        raise RuntimeError("translation backend returned an error page") from last_exc

    src = "en"
    if _detect_lang is not None:
        try:
            src = await asyncio.to_thread(_detect_lang, text)
        except Exception:
            pass
    return translated, src
