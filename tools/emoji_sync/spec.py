from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

GROUP_ORDER = { "literal": 0, "species": 1, "shiny": 2, "mega": 3, "shiny_mega": 4, "form": 5, "shiny_form": 6 }


@dataclass(frozen=True)
class PokemonKey:
    species_id: int
    species_name: str
    form_slug: str | None
    shiny: bool


@dataclass
class EmojiSpec:
    name: str
    group: str
    order: int = 0
    refs: set[str] = field(default_factory=set)
    legacy_ids: set[int] = field(default_factory=set)
    animated: bool = False
    pokemon: PokemonKey | None = None

    @property
    def sort_key(self) -> tuple[int, int, str]:
        return (GROUP_ORDER[self.group], self.order, self.name)


@dataclass(frozen=True)
class Source:
    kind: str
    detail: str
    path: Path | None = None
    url: str | None = None
    crop: bool = False


@dataclass(frozen=True)
class Missing:
    reason: str
    optional: bool = False
