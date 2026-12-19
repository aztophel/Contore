"""Display names for alternate forms, written the way the games and fans write them.

``form_display_name("Charizard", "charizard-mega-x")`` is ``"Mega Charizard X"``;
``form_display_name("Ninetales", "ninetales-alola")`` is ``"Alolan Ninetales"``;
``form_display_name("Deerling", "deerling-spring")`` is ``"Deerling (Spring Form)"``.
"""
from __future__ import annotations

import re

_REGION_ADJECTIVE = {"alola": "Alolan", "galar": "Galarian", "hisui": "Hisuian", "paldea": "Paldean"}
_PREFIX = {"mega": "Mega", "primal": "Primal", "gmax": "Gigantamax"}

# Forms that read best with a descriptor in front of the species name.
_BEFORE_SPECIES = {
    "Rotom": "{x} Rotom",
    "Kyurem": "{x} Kyurem",
    "Necrozma": "{x} Necrozma",
    "Calyrex": "{x} Rider Calyrex",
    "Ursaluna": "{x} Ursaluna",
    "Hoopa": "Hoopa {x}",
}
# How the descriptor is worded in brackets, for species where it isn't simply "<X> Form".
_BRACKET = {
    "Deoxys": "{x} Forme",
    "Dialga": "{x} Forme", "Palkia": "{x} Forme", "Giratina": "{x} Forme", "Shaymin": "{x} Forme",
    "Tornadus": "{x} Forme", "Thundurus": "{x} Forme", "Landorus": "{x} Forme", "Enamorus": "{x} Forme",
    "Meloetta": "{x} Forme", "Aegislash": "{x} Forme",
    "Burmy": "{x} Cloak", "Wormadam": "{x} Cloak",
    "Shellos": "{x} Sea", "Gastrodon": "{x} Sea",
    "Darmanitan": "{x} Mode", "Morpeko": "{x} Mode",
    "Arceus": "{x}-type",
    "Basculegion": "{x}", "Meowstic": "{x}", "Indeedee": "{x}", "Oinkologne": "{x}",
    "Vivillon": "{x} Pattern",
    "Flabebe": "{x} Flower", "Floette": "{x} Flower", "Florges": "{x} Flower",
    "Pumpkaboo": "{x} Size", "Gourgeist": "{x} Size",
    "Oricorio": "{x} Style", "Urshifu": "{x} Style",
    "Genesect": "{x} Drive",
    "Rockruff": "{x}",
    "Squawkabilly": "{x}",
    "Koraidon": "{x}", "Miraidon": "{x}", "Ogerpon": "{x}",
    "Zacian": "{x}", "Zamazenta": "{x}",
    "Zarude": "{x}", "Greninja": "{x}", "Maushold": "{x}",
    "Unown": "{x}", "Magearna": "{x} Color", "Eiscue": "{x} Face",
}
# (species, form suffix) -> the label shown in brackets, where the slug can't be turned into a label mechanically.
_LABELS = {
    ("Unown", "exclamation"): "!",
    ("Unown", "question"): "?",
    ("Arceus", "unknown"): "???",
    ("Basculin", "blue-striped"): "Blue-Striped Form",
    ("Basculin", "white-striped"): "White-Striped Form",
    ("Dudunsparce", "three-segment"): "Three-Segment Form",
    ("Maushold", "family-of-three"): "Family of Three",
    ("Miraidon", "low-power-mode"): "Low-Power Mode",
    ("Oricorio", "pom-pom"): "Pom-Pom Style",
    ("Oricorio", "pau"): "Pa'u Style",
    ("Greninja", "battle-bond"): "Battle Bond",
    ("Zacian", "crowned"): "Crowned Sword",
    ("Zamazenta", "crowned"): "Crowned Shield",
    ("Necrozma", "dusk"): "Dusk Mane",
    ("Necrozma", "dawn"): "Dawn Wings",
    ("Zygarde", "10"): "10% Forme",
    ("Zygarde", "10-power-construct"): "10% Forme, Power Construct",
    ("Zygarde", "50-power-construct"): "50% Forme, Power Construct",
    ("Zygarde", "complete"): "Complete Forme",
    ("Vivillon", "poke-ball"): "Poké Ball Pattern",
    ("Minior", "orange-meteor"): "Orange Meteor Form",
    ("Minior", "yellow-meteor"): "Yellow Meteor Form",
    ("Minior", "green-meteor"): "Green Meteor Form",
    ("Minior", "blue-meteor"): "Blue Meteor Form",
    ("Minior", "indigo-meteor"): "Indigo Meteor Form",
    ("Minior", "violet-meteor"): "Violet Meteor Form",
    ("Terapagos", "terastal"): "Terastal Form",
    ("Terapagos", "stellar"): "Stellar Form",
}
_CORE_COLOURS = {"red", "orange", "yellow", "green", "blue", "indigo", "violet"}


def _words(slug: str) -> str:
    return " ".join(part.capitalize() for part in slug.split("-"))


def form_suffix(species_name: str, slug: str) -> str:
    """What's left of a form's slug once the species' own name is removed ("charizard-mega-x" -> "mega-x")."""
    target = re.sub(r"[^a-z0-9]", "", species_name.lower())
    parts = slug.split("-")
    built = ""
    for index, part in enumerate(parts):
        built += re.sub(r"[^a-z0-9]", "", part)
        if built == target:
            return "-".join(parts[index + 1:])
    raise ValueError(f"{slug!r} doesn't start with {species_name!r}")


def form_display_name(species_name: str, slug: str) -> str:
    suffix = form_suffix(species_name, slug)
    if not suffix:
        return species_name

    head, _, rest = suffix.partition("-")
    if head in _PREFIX and head != "gmax" and rest in ("x", "y", "z"):
        return f"{_PREFIX[head]} {species_name} {rest.upper()}"
    if suffix in _PREFIX:
        return f"{_PREFIX[suffix]} {species_name}"

    if head in _REGION_ADJECTIVE:
        regional = f"{_REGION_ADJECTIVE[head]} {species_name}"
        if not rest:
            return regional
        if species_name == "Darmanitan":
            return f"{regional} ({_words(rest)} Mode)"
        return f"{regional} ({_words(rest)})"

    words = _LABELS.get((species_name, suffix)) or _words(suffix)
    if species_name in _BEFORE_SPECIES:
        return _BEFORE_SPECIES[species_name].format(x=words)
    if species_name == "Greninja" and suffix == "ash":
        return "Ash-Greninja"
    if species_name == "Minior" and suffix in _CORE_COLOURS:
        return f"{species_name} ({words} Core)"
    if (species_name, suffix) in _LABELS:
        return f"{species_name} ({words})"
    return f"{species_name} ({_BRACKET.get(species_name, '{x} Form').format(x=words)})"
