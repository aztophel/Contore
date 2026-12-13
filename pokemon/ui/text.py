from __future__ import annotations

from typing import Any

from core import i18n

PREFIX = "pokemon.ui."


def ut(lang: str, key: str, /, **fmt: Any) -> str:
    return i18n.tr(lang, PREFIX + key, **fmt)


async def ut_user(user_id: int | None, key: str, /, **fmt: Any) -> str:
    return i18n.tr(await i18n.get_user_language(user_id), PREFIX + key, **fmt)
