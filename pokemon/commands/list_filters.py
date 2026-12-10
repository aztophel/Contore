# TODO: this does not need to be its own file
from __future__ import annotations

import re
from functools import lru_cache

from discord import Interaction
from discord.app_commands import Choice

from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo

POKEMON_TYPES = ("Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting", "Poison", "Ground", "Flying",
                 "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy")
RARITIES = ("Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythical")

EGG_GROUP_NAMES = {
    "monster": "Monster", "water1": "Water 1", "water2": "Water 2", "water3": "Water 3", "bug": "Bug", "flying": "Flying",
    # TODO: Field should be Ground egg group prior to gen 4
    "ground": "Field", "fairy": "Fairy", "plant": "Grass", "humanshape": "Human-Like", "mineral": "Mineral",
    "indeterminate": "Amorphous", "ditto": "Ditto", "dragon": "Dragon", "no-eggs": "Undiscovered"
}
_EGG_GROUP_ALIASES = {"field": "ground", "grass": "plant", "humanlike": "humanshape", "amorphous": "indeterminate", "undiscovered": "no-eggs", "noeggs": "no-eggs"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _split(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,/&+]", text) if part.strip()]


def _egg_group_key(name: str) -> str | None:
    n = _norm(name)
    n = _EGG_GROUP_ALIASES.get(n, n)
    return next((k for k in EGG_GROUP_NAMES if _norm(k) == n), None)


def _types_of(pokemon: dict, species: Species) -> tuple[str, ...]:
    form = species.form(pokemon["form"]) if pokemon.get("form") else None
    return tuple(form.types) if form else species.types


@lru_cache(maxsize=1)
def _all_ability_names() -> list[str]:
    return sorted({slot.name for sp in get_species_repo().all() for slot in sp.abilities})


def apply_filters(
    pokemon: list[dict], *, generation: int | None, types: str | None, ability: str | None,
    egg_groups: str | None, rarity: str | None
) -> tuple[list[dict], str | None]:
    wanted_types: list[str] = []
    if types:
        for part in _split(types):
            match = next((t for t in POKEMON_TYPES if t.lower() == part.lower()), None)
            if match is None:
                return [], f"`{part}` isn't a type."
            wanted_types.append(match)
        if len(wanted_types) > 2:
            return [], "Pokémon only have up to two types."

    wanted_groups: list[str] = []
    if egg_groups:
        for part in _split(egg_groups):
            key = _egg_group_key(part)
            if key is None:
                return [], f"`{part}` isn't an egg group. They are: {', '.join(EGG_GROUP_NAMES.values())}."
            wanted_groups.append(key)
        if len(wanted_groups) > 2:
            return [], "Pokémon only have up to two egg groups."

    wanted_rarity = None
    if rarity:
        wanted_rarity = next((r for r in RARITIES if r.lower() == rarity.strip().lower()), None)
        if wanted_rarity is None:
            return [], f"`{rarity}` isn't a rarity. They are: {', '.join(RARITIES)}."

    wanted_ability = _norm(ability) if ability else None
    if wanted_ability and not any(_norm(a) == wanted_ability for a in _all_ability_names()):
        return [], f"I don't know an ability called `{ability}`."

    repo = get_species_repo()
    matches = []
    for p in pokemon:
        sp = repo.get(p["species_id"])
        if sp is None:
            continue
        if generation is not None and sp.generation_introduced != generation:
            continue
        if wanted_types and not all(t in _types_of(p, sp) for t in wanted_types):
            continue
        if wanted_ability and _norm(p.get("ability") or "") != wanted_ability:
            continue
        if wanted_groups and not all(g in sp.egg_groups for g in wanted_groups):
            continue
        if wanted_rarity and sp.rarity != wanted_rarity.lower():
            continue
        matches.append(p)
    return matches, None


def _csv_autocomplete(options: list[str]):
    async def autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
        head, sep, tail = current.rpartition(",")
        prefix = f"{head.strip()}, " if sep else ""
        taken = {_norm(x) for x in _split(head)}
        query = _norm(tail)
        found = [o for o in options if _norm(o) not in taken and query in _norm(o)]
        return [Choice(name=(prefix + o)[:100], value=(prefix + o)[:100]) for o in found[:25]]
    return autocomplete


type_autocomplete = _csv_autocomplete(list(POKEMON_TYPES))
egg_group_autocomplete = _csv_autocomplete(sorted(EGG_GROUP_NAMES.values()))


async def ability_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    q = _norm(current)
    return [Choice(name=a, value=a) for a in _all_ability_names() if q in _norm(a)][:25]


async def rarity_autocomplete(ctx: Interaction, current: str) -> list[Choice[str]]:
    return [Choice(name=r, value=r) for r in RARITIES if current.lower() in r.lower()]
