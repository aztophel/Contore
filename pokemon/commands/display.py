from __future__ import annotations

import re
from unicodedata import normalize

from discord import PartialEmoji

from pokemon.dex.items_repo import find_item
from pokemon.dex.species import get_default_repository as get_species_repo

SHINY = "<:shiny:1519556990429565140>"
MALE = "<:male:1519155469795463252>"
FEMALE = "<:female:1519155454784049212>"
HEALTHY = "<:healthy:1519552426992996352>"
FAINTED = "<:fainted:1519552447477973003>"
HOLDING_ITEM = "<:holding_item:1535552388767678545>"
POTION_EMOJI = "<:potion:1519185975195074730>"
REVIVE_EMOJI = "<:revive:1519185994769891471>"

STATUS_EMOJI: dict[str, str] = {
    "burn": "🔥", "paralysis": "⚡", "sleep": "💤",
    "freeze": "🧊", "poison": "☠️", "bad_poison": "💜",
}

TYPE_EMOJI: dict[str, str] = {
    "Normal": "<:type_normal:1518559897799622706>", "Fighting": "<:type_fighting:1518559901398470798>",
    "Flying": "<:type_flying:1518559906620248245>", "Poison": "<:type_poison:1518559912513372170>",
    "Ground": "<:type_ground:1518559916825251850>", "Rock": "<:type_rock:1518559921233199178>",
    "Bug": "<:type_bug:1518559925578760264>", "Ghost": "<:type_ghost:1518559929508560896>",
    "Steel": "<:type_steel:1518559933979824248>", "Fire": "<:type_fire:1518559938253684767>",
    "Water": "<:type_water:1518559943232323615>", "Grass": "<:type_grass:1518559948542574662>",
    "Electric": "<:type_electric:1518559952497676288>", "Psychic": "<:type_psychic:1518559956293521428>",
    "Ice": "<:type_ice:1518559961137938564>", "Dragon": "<:type_dragon:1518559966116450387>",
    "Dark": "<:type_dark:1518559970835042314>", "Fairy": "<:type_fairy:1518559975318884393>",
    "Typeless": "<:type_typeless:1543587296153174116>",
}

_POKEMON_EMOJIS: dict[tuple[int, bool, str | None], object] = {}
_EGG_EMOJI: list[str] = ["🥚"]


def egg_emoji() -> str:
    return _EGG_EMOJI[0]


async def load_pokemon_emojis(bot) -> None:
    emojis = await bot.fetch_application_emojis()
    by_name = {e.name: e for e in emojis}
    if "egg" in by_name:
        _EGG_EMOJI[0] = str(by_name["egg"])
    for sp in get_species_repo().all():
        for slug in (None, *(f.slug for f in sp.forms)):
            base = slug or sp.name
            emoji = by_name.get(_emoji_name(base))
            shiny_emoji = by_name.get(_emoji_name("s_" + base))
            if emoji:
                _POKEMON_EMOJIS[(sp.id, False, slug)] = emoji
            if shiny_emoji:
                _POKEMON_EMOJIS[(sp.id, True, slug)] = shiny_emoji


def _emoji_name(text: str) -> str:
    base = normalize("NFKD", text).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-zA-Z0-9_]+", "_", base.replace("-", "_").replace("'", "")).strip("_")
    name = re.sub(r"_+", "_", base.strip("_"))
    if len(name) < 2:
        name = (name + "_x")[:2]
    return name[:32].lower()


def pokemoji(p: dict) -> PartialEmoji | str:
    cosmetic_sid = p.get("cosmetic_species_id")
    if cosmetic_sid:
        return _POKEMON_EMOJIS.get(
            (cosmetic_sid, bool(p["shiny"]), p.get("cosmetic_form")),
            _POKEMON_EMOJIS.get((cosmetic_sid, bool(p["shiny"]), None), "❔"))
    return _POKEMON_EMOJIS.get(
        (p["species_id"], bool(p["shiny"]), p.get("form")),
        _POKEMON_EMOJIS.get((p["species_id"], bool(p["shiny"]), None), "❔"))


def species_emoji(species_id: int, shiny: bool = False, form_slug: str | None = None) -> PartialEmoji | str:
    return _POKEMON_EMOJIS.get((species_id, shiny, form_slug), _POKEMON_EMOJIS.get((species_id, shiny, None), "❔"))


def poketypes(types: tuple[str, ...] | list[str]) -> str:
    return " / ".join(f"{TYPE_EMOJI.get(t, '❔')} **{t}**" for t in (types or ["?"]))


def gender_str(gender: str) -> str | None:
    return MALE if gender == "male" else FEMALE if gender == "female" else None


def get_pronouns(gender: str) -> dict[str, str]:
    if gender == "male":
        return {"s": "he", "S": "He", "o": "him", "O": "Him", "p": "his", "P": "His"}
    if gender == "female":
        return {"s": "she", "S": "She", "o": "her", "O": "Her", "p": "her", "P": "Her"}
    return {"s": "it", "S": "It", "o": "it", "O": "It", "p": "its", "P": "Its"}


def pokemon_display_name(p: dict) -> str:
    species = get_species_repo().get(p["species_id"])
    base_name = "Unknown"
    if species:
        form = species.form(p.get("form"))
        base_name = form.name if form else species.name
    base = p.get("nickname") or base_name
    return f"{SHINY + ' ' if p['shiny'] else ''}{base}"


def pokedisplay(p: dict) -> str:
    return f"**{pokemoji(p)} {pokemon_display_name(p)}**"


def pokedisplay_naked(p: dict) -> str:
    return f"{pokemoji(p)} {pokemon_display_name(p)}"


def item_display(item: str) -> str:
    info = find_item(item)
    emoji = info.emoji if info else "🎁"
    return f"**{emoji} {item}**"


def item_display_plural(item: str) -> str:
    info = find_item(item)
    emoji = info.emoji if info else "🎁"
    return f"**{emoji} {item}{'s' if item[-1] != 's' else ''}**"
