from __future__ import annotations

import re
from dataclasses import dataclass

from pokemon.dex.gamedata import move_text

_DISPLAY_NAME_OVERRIDES: dict[str, str] = {
    "u-turn": "U-turn",
    "x-scissor": "X-Scissor",
    "will-o-wisp": "Will-O-Wisp",
    "soft-boiled": "Soft-Boiled",
    "double-edge": "Double-Edge",
    "self-destruct": "Self-Destruct",
    "freeze-dry": "Freeze-Dry",
    "lock-on": "Lock-On",
    "wake-up-slap": "Wake-Up Slap",
    "kings-shield": "King's Shield",
    "forests-curse": "Forest's Curse",
    "trick-or-treat": "Trick-or-Treat",
    "topsy-turvy": "Topsy-Turvy",
    "baby-doll-eyes": "Baby-Doll Eyes",
    "power-up-punch": "Power-Up Punch"
}


def display_name(slug: str) -> str:
    if slug in _DISPLAY_NAME_OVERRIDES:
        return _DISPLAY_NAME_OVERRIDES[slug]
    return re.sub(r"[^a-z0-9]+", " ", slug.lower()).strip().title()


@dataclass(frozen=True, slots=True)
class MoveText:
    slug: str
    flavor_text: str | None = None
    short_description: str | None = None
    targets: str | None = None
    notes: tuple[str, ...] = ()

    @property
    def description(self) -> str | None:
        """The most useful single line: Showdown's short mechanical description, else the in-game flavor text."""
        return self.short_description or self.flavor_text


def get_move_text(slug: str) -> MoveText:
    text = move_text(slug)
    return MoveText(slug=slug, flavor_text=text.get("flavor"), short_description=text.get("short"),
                    targets=text.get("targets"), notes=tuple(text.get("notes", ())))
