from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from config import DATA_DIR
from pokemon.generations import ruleset as _ruleset_module
from pokemon.generations.ruleset import ALL_GENERATIONS

DEFAULT_AVAILABILITY_PATH = (
    DATA_DIR / "generation_availability.json"
)

_loaded = False


def _excluded_for(min_gen_by_slug: dict[str, int], generation_number: int) -> frozenset[str]:
    return frozenset(
        slug for slug, min_gen in min_gen_by_slug.items() if min_gen > generation_number
    )


def load_availability(path: Path | str = DEFAULT_AVAILABILITY_PATH) -> dict:
    path = Path(path)
    if not path.exists():
        return { "species": {}, "moves": {}, "abilities": {} }
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def apply(availability: dict | None = None) -> None:
    if availability is None:
        availability = load_availability()

    move_min_gen: dict[str, int] = availability.get("moves", {})
    ability_min_gen: dict[str, int] = availability.get("abilities", {})

    for number, gen_ruleset in list(ALL_GENERATIONS.items()):
        patched = replace(
            gen_ruleset,
            excluded_moves=_excluded_for(move_min_gen, number),
            excluded_abilities=_excluded_for(ability_min_gen, number),
        )
        ALL_GENERATIONS[number] = patched
        attr_name = f"GEN_{number}"
        if getattr(_ruleset_module, attr_name, None) is not None:
            setattr(_ruleset_module, attr_name, patched)

    _ruleset_module.DEFAULT_GENERATION = ALL_GENERATIONS[_ruleset_module.DEFAULT_GENERATION.number]


def ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    apply()
    _loaded = True


def is_loaded() -> bool:
    return _loaded


def summary() -> dict[int, dict[str, int]]:
    ensure_loaded()
    out: dict[int, dict[str, int]] = {}
    for number, gen_ruleset in ALL_GENERATIONS.items():
        out[number] = {
            "excluded_moves": len(gen_ruleset.excluded_moves),
            "excluded_abilities": len(gen_ruleset.excluded_abilities)
        }
    return out
