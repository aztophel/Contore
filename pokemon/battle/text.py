from __future__ import annotations

import functools
import inspect
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator, TypeVar

from core import i18n

from pokemon.dex.stat_keys import STAGE_KEYS

PREFIX = "pokemon.battle."

_language: ContextVar[str] = ContextVar("battle_language", default=i18n.DEFAULT_LANGUAGE)

F = TypeVar("F", bound=Callable[..., Any])


def bt(key: str, /, **fmt: Any) -> str:
    return i18n.tr(_language.get(), PREFIX + key, **fmt)


def bt_in(lang: str, key: str, /, **fmt: Any) -> str:
    return i18n.tr(lang, PREFIX + key, **fmt)


def bt_join(*parts: str) -> str:
    return i18n.join_sentences(_language.get(), *parts)


def bt_sep() -> str:
    return i18n.sentence_separator(_language.get())


def current_language() -> str:
    return _language.get()


@contextmanager
def battle_language(code: str) -> Iterator[None]:
    token = _language.set(code)
    try:
        yield
    finally:
        _language.reset(token)


def in_battle_language(fn: F) -> F:
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def async_wrapper(self, *args, **kwargs):
            with battle_language(self.lang):
                return await fn(self, *args, **kwargs)
        return async_wrapper

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with battle_language(self.lang):
            return fn(self, *args, **kwargs)
    return wrapper


STATUS_KEYS = frozenset({ "burn", "freeze", "paralysis", "poison", "bad_poison", "sleep" })


def stat_name(key: str) -> str:
    return bt(f"stats.name.{key}") if key in STAGE_KEYS else key.upper()


def status_name(status: str) -> str:
    return bt(f"status.name.{status}") if status in STATUS_KEYS else status.replace("_", " ").title()
