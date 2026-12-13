from __future__ import annotations

import asyncio
import logging

import aiohttp

try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None

try:
    from deep_translator.constants import GOOGLE_LANGUAGES_TO_CODES
    LANGUAGES: dict[str, str] = {code.lower(): name for name, code in GOOGLE_LANGUAGES_TO_CODES.items()}
except ImportError:
    LANGUAGES = {}

try:
    from langdetect import DetectorFactory, detect as _detect_lang
    DetectorFactory.seed = 0
except ImportError:
    _detect_lang = None

log = logging.getLogger(__name__)

GTX_URL = "https://translate.googleapis.com/translate_a/single"
CHUNK_LIMIT = 4500
_TIMEOUT = aiohttp.ClientTimeout(total=8)


def looks_like_translation_failure(text: str | None) -> bool:
    if not text or not text.strip():
        return True
    return text.strip().lower().startswith(("<!doctype html", "<html"))


def language_name(code: str) -> str:
    name = LANGUAGES.get(code.lower())
    if name is None and "-" in code:
        name = LANGUAGES.get(code.lower().split("-")[0])
    return name.title() if name else code.upper()


def _chunks(text: str, limit: int = CHUNK_LIMIT) -> list[str]:
    out: list[str] = []
    cur = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def _parse_gtx(payload: object) -> tuple[str, str]:
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        raise ValueError("unexpected translation response shape")
    translated = "".join(seg[0] for seg in payload[0] if isinstance(seg, list) and seg and isinstance(seg[0], str))
    detected = payload[2] if len(payload) > 2 and isinstance(payload[2], str) else ""
    return translated, detected


async def _gtx(session: aiohttp.ClientSession, text: str) -> tuple[str, str]:
    params = { "client": "gtx", "sl": "auto", "tl": "en", "dt": "t", "dj": "0" }
    async with session.post(GTX_URL, params=params, data={ "q": text }) as resp:
        if resp.status != 200:
            raise RuntimeError(f"translation endpoint returned HTTP {resp.status}")
        return _parse_gtx(await resp.json(content_type=None))


async def _translate_gtx(text: str) -> tuple[str, str]:
    parts: list[str] = []
    detected = ""
    async with aiohttp.ClientSession(timeout=_TIMEOUT, headers={ "User-Agent": "Mozilla/5.0" }) as session:
        for chunk in _chunks(text):
            translated, lang = await _gtx(session, chunk)
            parts.append(translated)
            detected = detected or lang
    return "\n".join(parts), detected


async def _translate_scraper(text: str) -> tuple[str, str]:
    if GoogleTranslator is None:
        raise RuntimeError("deep_translator is not installed")
    parts: list[str] = []
    for chunk in _chunks(text):
        result = await asyncio.to_thread(lambda c=chunk: GoogleTranslator(source="auto", target="en").translate(c))
        parts.append(result if result is not None else chunk)
    return "\n".join(parts), ""


async def translate_to_english(text: str) -> tuple[str, str]:
    errors: list[str] = []
    translated: str | None = None
    src = ""
    for backend in (_translate_gtx, _translate_scraper):
        for attempt in range(2):
            try:
                candidate, lang = await backend(text)
            except Exception as exc:
                log.warning("%s attempt %d failed: %r", backend.__name__, attempt + 1, exc)
                errors.append(f"{backend.__name__}: {exc!r}")
                await asyncio.sleep(0.5)
                continue
            if looks_like_translation_failure(candidate):
                errors.append(f"{backend.__name__}: empty or error-page response")
                continue
            translated, src = candidate, lang
            break
        if translated is not None:
            break

    if translated is None:
        raise RuntimeError("all translation backends failed: " + "; ".join(errors))

    if not src and _detect_lang is not None:
        try:
            src = await asyncio.to_thread(_detect_lang, text)
        except Exception:
            pass
    return translated, src or "en"
