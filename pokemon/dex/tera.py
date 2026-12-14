# TODO: this file is tiny, merge into something else
from __future__ import annotations

import random
from typing import Any

from pokemon.battle.gimmick_data import TERA_TYPES

TERAPAGOS_ID = 1024
OGERPON_ID = 1017
STELLAR = "Stellar"

_OGERPON_MASK_TYPES = {
    "wellspring": "Water", "hearthflame": "Fire", "cornerstone": "Rock"
}

LOCKED_TERA_SPECIES = frozenset({ TERAPAGOS_ID, OGERPON_ID })


def is_tera_locked(species_id: int) -> bool:
    return species_id in LOCKED_TERA_SPECIES


def _native_types(species: Any, form_slug: str | None) -> list[str]:
    form = species.form(form_slug) if form_slug else None
    return list(form.types if form is not None and form.types else species.types)


def fixed_tera_type(species: Any, form_slug: str | None = None) -> str | None:
    if species.id == TERAPAGOS_ID:
        return STELLAR
    if species.id == OGERPON_ID:
        slug = form_slug or ""
        for mask, tera in _OGERPON_MASK_TYPES.items():
            if mask in slug:
                return tera
        return "Grass"
    return None


def roll_tera_type(species: Any, form_slug: str | None = None, rng: random.Random | None = None) -> str | None:
    fixed = fixed_tera_type(species, form_slug)
    if fixed:
        return fixed
    types = _native_types(species, form_slug)
    return (rng or random).choice(types) if types else None


def default_tera_type(species: Any, form_slug: str | None, seed: int) -> str | None:
    fixed = fixed_tera_type(species, form_slug)
    if fixed:
        return fixed
    types = _native_types(species, form_slug)
    return types[seed % len(types)] if types else None


def valid_tera_choice(tera_type: str) -> bool:
    return tera_type in TERA_TYPES
