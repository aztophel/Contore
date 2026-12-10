# TODO: this does not need to be its own file
from __future__ import annotations

ABILITY_TYPE_MODS: dict[str, dict[str, float]] = {
    "levitate": { "Ground": 0.0 },
    "volt-absorb": { "Electric": 0.0 },
    "lightning-rod": { "Electric": 0.0 },
    "motor-drive": { "Electric": 0.0 },
    "water-absorb": { "Water": 0.0 },
    "storm-drain": { "Water": 0.0 },
    "dry-skin": { "Water": 0.0, "Fire": 1.25 },
    "flash-fire": { "Fire": 0.0 },
    "well-baked-body": { "Fire": 0.0 },
    "sap-sipper": { "Grass": 0.0 },
    "earth-eater": { "Ground": 0.0 },
    "thick-fat": { "Fire": 0.5, "Ice": 0.5 },
    "heatproof": { "Fire": 0.5 },
    "water-bubble": { "Fire": 0.5 },
    "purifying-salt": { "Ghost": 0.5 },
    "fluffy": { "Fire": 2.0 }
}
SUPER_EFFECTIVE_REDUCERS = frozenset({ "filter", "solid-rock", "prism-armor" })
WONDER_GUARD = "wonder-guard"


def affects_type_chart(ability: str | None) -> bool:
    return bool(ability) and (ability in ABILITY_TYPE_MODS or ability in SUPER_EFFECTIVE_REDUCERS or ability == WONDER_GUARD)


def apply_ability(ability: str | None, attacking_type: str, base_multiplier: float) -> float:
    if ability is None:
        return base_multiplier
    if ability == WONDER_GUARD:
        return base_multiplier if base_multiplier > 1 else 0.0
    if ability in SUPER_EFFECTIVE_REDUCERS:
        return base_multiplier * 0.75 if base_multiplier > 1 else base_multiplier
    return base_multiplier * ABILITY_TYPE_MODS.get(ability, {}).get(attacking_type, 1.0)
