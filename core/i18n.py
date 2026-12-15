from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from config import OWNER_ID

import core.db as db
from core import hyl

LOCALES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "locales")

DEFAULT_LANGUAGE = "en"


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str
    flag: str
    font: str = "latin"  # latin | greek | cyrillic | cjk | hangul
    discord_locales: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"{self.name} ({self.native})" if self.native != self.name else self.name


LANGUAGES: dict[str, Language] = {l.code: l for l in [
    Language("en", "English", "English", "🇬🇧"),
    Language("es", "Spanish", "Español", "🇪🇸", discord_locales=("es-ES", "es-419")),
    Language("fr", "French", "Français", "🇫🇷", discord_locales=("fr",)),
    Language("de", "German", "Deutsch", "🇩🇪", discord_locales=("de",)),
    Language("no", "Norwegian", "Norsk", "🇳🇴", discord_locales=("no",)),
    Language("sv", "Swedish", "Svenska", "🇸🇪", discord_locales=("sv-SE",)),
    Language("nl", "Dutch", "Nederlands", "🇳🇱", discord_locales=("nl",)),
    Language("ru", "Russian", "Русский", "🇷🇺", font="cyrillic", discord_locales=("ru",)),
    Language("el", "Greek", "Ελληνικά", "🇬🇷", font="greek", discord_locales=("el",)),
    Language("zh", "Chinese (Simplified)", "简体中文", "🇨🇳", font="cjk", discord_locales=("zh-CN",)),
    Language("ja", "Japanese", "日本語", "🇯🇵", font="cjk", discord_locales=("ja",)),
    Language("ko", "Korean", "한국어", "🇰🇷", font="hangul", discord_locales=("ko",)),
    Language("leet", "l337 sp34k", "l337 sp34k", "💾"),
    Language("shakespeare", "Shakespearean", "Shakespearean", "🎭"),
    Language("lolcat", "LOLCATS", "LOLCATS", "🐱"),
    Language("pirate", "Pirate speak", "Pirate speak", "🏴‍☠️"),
    Language("uwu", "UwU speak", "UwU speak", "🥺")
]}


def get_language(code: str | None) -> Language:
    return LANGUAGES.get(code or DEFAULT_LANGUAGE) or LANGUAGES[DEFAULT_LANGUAGE]


def available_languages() -> list[Language]:
    return [l for l in LANGUAGES.values() if l.code == DEFAULT_LANGUAGE or os.path.isfile(os.path.join(LOCALES_DIR, f"{l.code}.hyl"))]


_catalogs: dict[str, dict[str, str]] = {}
_lists: dict[str, dict[str, list[str]]] = {}
_warned: set[tuple[str, str]] = set()


def _catalog(code: str) -> dict[str, str]:
    cat = _catalogs.get(code)
    if cat is None:
        parsed = hyl.load(os.path.join(LOCALES_DIR, f"{code}.hyl"))
        for w in parsed.warnings:
            print(f"[i18n] {code}.hyl {w}")
        cat = _catalogs[code] = parsed.texts()
        _lists[code] = {e.key: e.value for e in parsed.entries if isinstance(e.value, list)}
    return cat


def _warn_once(code: str, key: str, problem: str) -> None:
    if (code, key) not in _warned:
        _warned.add((code, key))
        print(f"[i18n] {problem} {key!r} ({code})")


def tr(code: str, key: str, /, **fmt: Any) -> str:
    text = _catalog(code).get(key)
    if text is None:
        text = _catalog(DEFAULT_LANGUAGE).get(key)
        if text is None:
            _warn_once(code, key, "no such key")
            return key
    try:
        return text.format(**fmt)
    except (IndexError, KeyError, ValueError):
        _warn_once(code, key, "bad placeholders in")
        return text


_FIRST, _SECOND = "\x00", "\x01"


def sentence_separator(code: str) -> str:
    joined = tr(code, "text.join_sentences", first=_FIRST, second=_SECOND)
    start, end = joined.find(_FIRST), joined.find(_SECOND)
    return joined[start + 1:end] if 0 <= start < end else " "


def join_sentences(code: str, *parts: str) -> str:
    return sentence_separator(code).join(p for p in parts if p)


def lookup(code: str, key: str, /) -> str | None:
    return _catalog(code).get(key)


def catalog_keys(code: str) -> list[str]:
    return [*_catalog(code), *_lists[code]]


def tr_list(code: str, key: str, /) -> list[str]:
    _catalog(code)
    items = _lists[code].get(key)
    if items is None:
        _catalog(DEFAULT_LANGUAGE)
        items = _lists[DEFAULT_LANGUAGE].get(key)
        if items is None:
            _warn_once(code, key, "no such list")
            return [key]
    return items


async def t(user_id: int | None, key: str, /, **fmt: Any) -> str:
    return tr(await get_user_language(user_id), key, **fmt)


async def t_list(user_id: int | None, key: str, /) -> list[str]:
    return tr_list(await get_user_language(user_id), key)


_user_lang: dict[int, str] = {}


async def get_user_language(user_id: int | None) -> str:
    if user_id is None:
        return DEFAULT_LANGUAGE
    code = _user_lang.get(user_id)
    if code is not None:
        return code
    try:
        stored = await db.db_get_user_language(user_id)
    except Exception:
        return DEFAULT_LANGUAGE
    code = stored if stored in {l.code for l in available_languages()} else DEFAULT_LANGUAGE
    _user_lang[user_id] = code
    return code


_guild_lang: dict[int, str] = {}


async def get_guild_language(guild_id: int | None) -> str:
    if guild_id is None:
        return DEFAULT_LANGUAGE
    code = _guild_lang.get(guild_id)
    if code is not None:
        return code
    try:
        stored = await db.db_get_guild_language(guild_id)
    except Exception:
        return DEFAULT_LANGUAGE
    code = stored if stored in {l.code for l in available_languages()} else DEFAULT_LANGUAGE
    _guild_lang[guild_id] = code
    return code


async def set_guild_language(guild_id: int, code: str) -> None:
    if code not in {l.code for l in available_languages()}:
        raise ValueError(f"no catalogue for language {code!r}")
    await db.db_set_guild_language(guild_id, code)
    _guild_lang[guild_id] = code


async def get_public_language(guild_id: int | None, user_id: int | None = None) -> str:
    if guild_id is None:
        return await get_user_language(user_id)
    return await get_guild_language(guild_id)


async def t_guild(guild_id: int | None, key: str, /, **fmt: Any) -> str:
    return tr(await get_guild_language(guild_id), key, **fmt)


async def get_owner_language() -> str:
    return await get_user_language(OWNER_ID)


async def t_owner(key: str, /, **fmt: Any) -> str:
    return tr(await get_owner_language(), key, **fmt)


async def set_user_language(user_id: int, code: str) -> None:
    if code not in {l.code for l in available_languages()}:
        raise ValueError(f"no catalogue for language {code!r}")
    await db.db_set_user_language(user_id, code)
    _user_lang[user_id] = code
