from __future__ import annotations

import json

from pokemon.commands.repository import parse_ivs
from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.species import Species, get_default_repository as get_species_repo
from pokemon.dex.stat_keys import STAT_KEYS, SHORT_TO_LONG
from pokemon.generations.old_stats import old_stat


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


def form_base_stats(p: dict, species: Species) -> dict[str, int]:
    slug = p.get("form")
    form = species.form(slug) if slug else None
    return form.base_stats if form is not None and form.base_stats else species.base_stats


def form_types(p: dict, species: Species) -> list[str]:
    slug = p.get("form")
    form = species.form(slug) if slug else None
    return list(form.types) if form is not None and form.types else list(species.types)


def _short_keys(values: dict) -> dict:
    return { SHORT_TO_LONG.get(k, k): v for k, v in values.items() }


def pokemon_max_hp(p: dict, species: Species, generation: int | None = None) -> int:
    if p["species_id"] == 292: # Shedinja
        return 1
    evs = p.get("evs")
    evs = json.loads(evs) if isinstance(evs, str) else (evs or {})
    ivs = parse_ivs(p.get("ivs"))
    if generation is not None and generation <= 2:
        species = get_species_repo().for_generation(species.id, generation) or species
        return old_stat(form_base_stats(p, species).get("hp", 1), p["level"], _short_keys(ivs), _short_keys(evs), "hp")
    return calc_max_hp(form_base_stats(p, species).get("hp", 1), p["level"], ivs["hp"], evs.get("hp", 0))


def pokemon_stats(p: dict, species: Species, generation: int | None = None) -> dict[str, int]:
    evs = p.get("evs")
    evs = json.loads(evs) if isinstance(evs, str) else (evs or {})
    ivs = parse_ivs(p.get("ivs"))
    nature = p.get("nature", "Hardy")
    level = p["level"]
    out = { "hp": pokemon_max_hp(p, species, generation) }
    if generation is not None and generation <= 2:
        species = get_species_repo().for_generation(species.id, generation) or species
        base = form_base_stats(p, species)
        short_ivs, short_evs = _short_keys(ivs), _short_keys(evs)
        for stat in STAT_KEYS:
            if stat != "hp":
                out[stat] = old_stat(base.get(stat, 1), level, short_ivs, short_evs, SHORT_TO_LONG[stat])
        return out
    base = form_base_stats(p, species)
    for stat in STAT_KEYS:
        if stat == "hp":
            continue
        out[stat] = calc_stat_with_nature(base.get(stat, 1), level, ivs[stat], evs.get(stat, 0), stat, nature)
    return out
