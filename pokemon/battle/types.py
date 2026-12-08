from __future__ import annotations

from pokemon.dex.type_chart import TYPE_CHART

from ..generations.ruleset import GenerationRuleset

ALL_TYPES: tuple[str, ...] = (
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting", "Poison",
    "Ground", "Flying", "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark",
    "Steel", "Fairy"
)


def single_type_effectiveness(
    attacking_type: str,
    defending_type: str,
    *,
    ruleset: GenerationRuleset | None = None,
) -> float:
    if ruleset is not None:
        override = ruleset.type_chart_overrides.get((attacking_type, defending_type))
        if override is not None:
            return override
    return TYPE_CHART.get(attacking_type, {}).get(defending_type, 1.0)


def type_effectiveness(
    attacking_type: str,
    defending_types: list[str] | tuple[str, ...],
    *,
    ruleset: GenerationRuleset | None = None,
) -> float:
    mult = 1.0
    for dt in defending_types:
        if dt == "Typeless":
            continue
        mult *= single_type_effectiveness(attacking_type, dt, ruleset=ruleset)
    return mult
