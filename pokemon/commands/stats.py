from __future__ import annotations

import json

from pokemon.commands.repository import parse_ivs
from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.species import Species
from pokemon.dex.stat_keys import STAT_KEYS

STAT_LABEL: dict[str, str] = {
    "hp": "HP", "attack": "Attack", "defense": "Defense",
    "special-attack": "Sp. Atk", "special-defense": "Sp. Def", "speed": "Speed"
}


def calc_max_hp(base_hp: int, level: int, iv: int, ev: int = 0) -> int:
    return int((2 * base_hp + iv + ev // 4) * level / 100) + level + 10


def iv_avg_percent(ivs: dict) -> float:
    if not ivs:
        return 0.0
    return sum(ivs.get(k, 0) for k in STAT_KEYS) / (31 * len(STAT_KEYS)) * 100


def calc_stat(base: int, level: int, iv: int, ev: int = 0) -> int:
    return int((2 * base + iv + ev // 4) * level / 100) + 5


def calc_stat_with_nature(base: int, level: int, iv: int, ev: int, stat: str, nature: str) -> int:
    value = calc_stat(base, level, iv, ev)
    mods = NATURE_MODS.get(nature)
    if mods:
        boosted, lowered = mods
        if stat == boosted:
            value = int(value * 1.1)
        elif stat == lowered:
            value = int(value * 0.9)
    return value


def pokemon_max_hp(p: dict, species: Species) -> int:
    if p["species_id"] == 292:  # Shedinja
        return 1
    evs = p.get("evs")
    evs = json.loads(evs) if isinstance(evs, str) else (evs or {})
    ivs = parse_ivs(p.get("ivs"))
    return calc_max_hp(species.base_stats.get("hp", 1), p["level"], ivs["hp"], evs.get("hp", 0))


def pokemon_stats(p: dict, species: Species) -> dict[str, int]:
    evs = p.get("evs")
    evs = json.loads(evs) if isinstance(evs, str) else (evs or {})
    ivs = parse_ivs(p.get("ivs"))
    nature = p.get("nature", "Hardy")
    level = p["level"]
    out = {"hp": pokemon_max_hp(p, species)}
    for stat in STAT_KEYS:
        if stat == "hp":
            continue
        out[stat] = calc_stat_with_nature(
            species.base_stats.get(stat, 1), level, ivs[stat], evs.get(stat, 0), stat, nature)
    return out
