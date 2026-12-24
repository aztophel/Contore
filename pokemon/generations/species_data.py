from __future__ import annotations

import json
from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING

from config import DATA_DIR

from pokemon.dex.items_repo import MEGA_STONES
from pokemon.dex.species import get_default_repository as get_species_repo

from . import base_stats as _base_stats

if TYPE_CHECKING:
    from pokemon.dex.species import Species

_DATA_FILE = DATA_DIR / "generation_species_data.json"
_MODERN = 7


@lru_cache(maxsize=1)
def _table() -> dict[str, dict[str, dict]]:
    try:
        return json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def overlay(species: Species, generation: int | None) -> Species:
    if generation is None:
        return species
    from pokemon.dex.species import AbilitySlot

    row = _table().get(str(generation), {}).get(str(species.id), {})
    changes: dict = {}
    stats = _base_stats.base_stats_override(generation, species.id)
    if stats:
        changes["base_stats"] = {**species.base_stats, **stats}
    if "forms" in row:
        for attr in ("forms", "mega_forms"):
            current = getattr(species, attr)
            patched = tuple(
                replace(f, base_stats={**f.base_stats, **row["forms"][f.slug].get("base_stats", {})}) if f.slug in row["forms"] else f
                for f in current
            )
            if patched != current:
                changes[attr] = patched
    if generation >= _MODERN:
        return replace(species, **changes) if changes else species
    for field, key in (("base_experience", "base_experience"), ("catch_rate", "catch_rate"), ("hatch_counter", "hatch_counter")):
        if key in row:
            changes[field] = row[key]
    if "effort_yield" in row:
        changes["effort_yield"] = dict(row["effort_yield"])
    if "egg_groups" in row:
        changes["egg_groups"] = tuple(row["egg_groups"])

    if generation <= 2:
        changes["abilities"] = ()
    else:
        regular = [a.name for a in species.abilities if not a.is_hidden]
        hidden = next((a.name for a in species.abilities if a.is_hidden), None)
        if "abilities" in row:
            regular = list(row["abilities"])
        if "hidden_ability" in row:
            hidden = row["hidden_ability"]
        if generation <= 4:
            hidden = None
        slots = tuple(AbilitySlot(name) for name in regular) + ((AbilitySlot(hidden, True),) if hidden else ())
        if slots != species.abilities:
            changes["abilities"] = slots
    if generation <= 7 and species.mega_forms:
        allowed = _gen6_mega_slugs()
        kept = tuple(f for f in changes.get("mega_forms", species.mega_forms) if f.slug in allowed or species.id == 384)
        if kept != species.mega_forms:
            changes["mega_forms"] = kept
    return replace(species, **changes) if changes else species


@lru_cache(maxsize=1)
def _gen6_mega_slugs() -> frozenset[str]:
    repo = get_species_repo()
    slugs = set()
    for stone in MEGA_STONES.values():
        if stone.get("gen") != 6:
            continue
        species = repo.get(stone["species_id"])
        if species is not None:
            slugs.add(f"{species.name.lower().replace(' ', '-')}-{stone.get('form_suffix') or 'mega'}")
    return frozenset(slugs)
