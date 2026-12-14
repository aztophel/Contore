from __future__ import annotations

from collections.abc import Iterable, Mapping

from discord.app_commands import AppCommandError, Choice

_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _code(index: int) -> str:
    return _DIGITS[index] if index < len(_DIGITS) else _code(index // len(_DIGITS)) + _DIGITS[index % len(_DIGITS)]


class InvalidChoice(AppCommandError):
    def __init__(self, value: str, options: Iterable[str]):
        self.value = value
        super().__init__(f"{value!r} is not one of: {', '.join(options)}")


class ChoiceSet:
    def __init__(self, options: Iterable[str] | Mapping[str, str]):
        self.labels: dict[str, str] = dict(options) if isinstance(options, Mapping) else {key: key for key in options}
        self._lookup: dict[str, str] = {}
        for key, label in self.labels.items():
            self._lookup[key.casefold()] = key
            self._lookup[label.casefold()] = key
        for index, key in enumerate(self.labels):
            self._lookup[_code(index)] = key

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(self.labels)

    @property
    def choices(self) -> list[Choice[str]]:
        return [Choice(name=label[:100], value=_code(index)) for index, label in enumerate(self.labels.values())]

    def resolve(self, value: str | None) -> str | None:
        if value is None:
            return None
        key = self._lookup.get(value.strip().casefold())
        if key is None:
            raise InvalidChoice(value, self.labels.values())
        return key
