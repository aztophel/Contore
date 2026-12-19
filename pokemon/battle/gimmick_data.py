from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .move_spec import MoveCategory

Z_MOVES: dict[str, tuple[str, str]] = {
    "Normal": ("breakneck-blitz", "Breakneck Blitz"), "Fighting": ("all-out-pummeling", "All-Out Pummeling"),
    "Flying": ("supersonic-skystrike", "Supersonic Skystrike"), "Poison": ("acid-downpour", "Acid Downpour"),
    "Ground": ("tectonic-rage", "Tectonic Rage"), "Rock": ("continental-crush", "Continental Crush"),
    "Bug": ("savage-spin-out", "Savage Spin-Out"), "Ghost": ("never-ending-nightmare", "Never-Ending Nightmare"),
    "Steel": ("corkscrew-crash", "Corkscrew Crash"), "Fire": ("inferno-overdrive", "Inferno Overdrive"),
    "Water": ("hydro-vortex", "Hydro Vortex"), "Grass": ("bloom-doom", "Bloom Doom"),
    "Electric": ("gigavolt-havoc", "Gigavolt Havoc"), "Psychic": ("shattered-psyche", "Shattered Psyche"),
    "Ice": ("subzero-slammer", "Subzero Slammer"), "Dragon": ("devastating-drake", "Devastating Drake"),
    "Dark": ("black-hole-eclipse", "Black Hole Eclipse"), "Fairy": ("twinkle-tackle", "Twinkle Tackle")
}

Z_CRYSTAL_TYPES = {
    "Normalium Z": "Normal", "Fightinium Z": "Fighting", "Flyinium Z": "Flying", "Poisonium Z": "Poison",
    "Groundium Z": "Ground", "Rockium Z": "Rock", "Buginium Z": "Bug", "Ghostium Z": "Ghost", "Steelium Z": "Steel",
    "Firium Z": "Fire", "Waterium Z": "Water", "Grassium Z": "Grass", "Electrium Z": "Electric",
    "Psychium Z": "Psychic", "Icium Z": "Ice", "Dragonium Z": "Dragon", "Darkinium Z": "Dark", "Fairium Z": "Fairy"
}
SIGNATURE_Z = {
    "Pikanium Z": dict(species_id=25, base="volt-tackle", slug="catastropika", name="Catastropika", type="Electric", category=MoveCategory.PHYSICAL, power=210, contact=True),
    "Snorlium Z": dict(species_id=143, base="giga-impact", slug="pulverizing-pancake", name="Pulverizing Pancake", type="Normal", category=MoveCategory.PHYSICAL, power=210, contact=True),
    "Mewnium Z": dict(species_id=151, base="psychic", slug="genesis-supernova", name="Genesis Supernova", type="Psychic", category=MoveCategory.SPECIAL, power=185, terrain="psychic"),
    "Eevium Z": dict(species_id=133, base="last-resort", slug="extreme-evoboost", name="Extreme Evoboost", type="Normal", category=MoveCategory.STATUS, power=None, boost={ "atk": 2, "def": 2, "spa": 2, "spd": 2, "spe": 2 })
}

MAX_MOVES: dict[str, tuple[str, str, tuple]] = {
    "Normal": ("max-strike", "Max Strike", ("foes", "spe", -1)),
    "Fighting": ("max-knuckle", "Max Knuckle", ("side", "atk", 1)),
    "Flying": ("max-airstream", "Max Airstream", ("side", "spe", 1)),
    "Poison": ("max-ooze", "Max Ooze", ("side", "spa", 1)),
    "Ground": ("max-quake", "Max Quake", ("side", "spd", 1)),
    "Rock": ("max-rockfall", "Max Rockfall", ("weather", "sand")),
    "Bug": ("max-flutterby", "Max Flutterby", ("foes", "spa", -1)),
    "Ghost": ("max-phantasm", "Max Phantasm", ("foes", "def", -1)),
    "Steel": ("max-steelspike", "Max Steelspike", ("side", "def", 1)),
    "Fire": ("max-flare", "Max Flare", ("weather", "sun")),
    "Water": ("max-geyser", "Max Geyser", ("weather", "rain")),
    "Grass": ("max-overgrowth", "Max Overgrowth", ("terrain", "grassy")),
    "Electric": ("max-lightning", "Max Lightning", ("terrain", "electric")),
    "Psychic": ("max-mindstorm", "Max Mindstorm", ("terrain", "psychic")),
    "Ice": ("max-hailstorm", "Max Hailstorm", ("weather", "hail")),
    "Dragon": ("max-wyrmwind", "Max Wyrmwind", ("foes", "atk", -1)),
    "Dark": ("max-darkness", "Max Darkness", ("foes", "spd", -1)),
    "Fairy": ("max-starfall", "Max Starfall", ("terrain", "misty"))
}
MAX_GUARD_SLUG, MAX_GUARD_NAME = "max-guard", "Max Guard"
MAX_GUARD_BYPASS = frozenset({
    "acupressure", "after-you", "ally-switch", "aromatherapy", "aromatic-mist", "coaching", "confide", "copycat",
    "curse", "decorate", "doom-desire", "feint", "future-sight", "heal-bell", "hold-hands", "howl", "jungle-healing",
    "life-dew", "mean-look", "perish-song", "play-nice", "power-trick", "roar", "role-play", "tearful-look"
})
DYNAMAX_IMMUNE_TO = frozenset({
    "roar", "whirlwind", "dragon-tail", "circle-throw", "encore", "disable", "instruct", "torment",
    "low-kick", "grass-knot", "heavy-slam", "heat-crash", "sky-drop", "fissure", "guillotine", "horn-drill", "sheer-cold"
})

DYNAMAX_DOUBLE_DAMAGE = frozenset({ "behemoth-blade", "behemoth-bash", "dynamax-cannon" })

GEAR = { "z": "Z-Power Ring", "dynamax": "Dynamax Band", "tera": "Tera Orb" }
TERA_TYPES = tuple(Z_MOVES)


DYNAMAX_TURNS = 3
DYNAMAX_MAX_LEVEL = 10


CANNOT_DYNAMAX_SPECIES = frozenset({ 888, 889, 890 })


MAX_CANDY = "Dynamax Candy"
MAX_SOUP = "Dynamax Soup"
TERA_SHARD = "Tera Shard"
TERA_SHARDS_PER_CHANGE = 50

TERAPAGOS_ID = 1024
OGERPON_ID = 1017
STELLAR = "Stellar"

_OGERPON_MASK_TYPES = {
    "wellspring": "Water", "hearthflame": "Fire", "cornerstone": "Rock"
}


OFF_TYPE_TERA_CHANCE = 1 / 30


def dynamax_hp_ratio(level: int) -> float:
    return 1.5 + max(0, min(DYNAMAX_MAX_LEVEL, int(level))) * 0.05


def max_move_power(bp: int | None, type_name: str) -> int:
    if not bp:
        return 100
    if type_name in ("Fighting", "Poison"):
        steps = ((150, 100), (110, 95), (75, 90), (65, 85), (55, 80), (45, 75))
        default = 70
    else:
        steps = ((150, 150), (110, 140), (75, 130), (65, 120), (55, 110), (45, 100))
        default = 90
    return next((power for floor, power in steps if bp >= floor), default)


@dataclass(frozen=True)
class GMaxMove:
    slug: str
    name: str
    type_name: str
    effect: tuple
    fixed_power: int | None = None
    ignores_ability: bool = False
    breaks_protect: bool = False


def _g(slug: str, name: str, type_name: str, *effect, **kw) -> GMaxMove:
    return GMaxMove(slug, name, type_name, tuple(effect), **kw)


GMAX_MOVES: dict[str, GMaxMove] = {m.slug: m for m in (
    _g("g-max-befuddle", "G-Max Befuddle", "Bug", "foe_status_random", ("sleep", "paralysis", "poison")),
    _g("g-max-cannonade", "G-Max Cannonade", "Water", "foe_dot", "Water"),
    _g("g-max-centiferno", "G-Max Centiferno", "Fire", "foe_bind", "Fire Spin"),
    _g("g-max-chi-strike", "G-Max Chi Strike", "Fighting", "allies_crit"),
    _g("g-max-cuddle", "G-Max Cuddle", "Normal", "foe_attract"),
    _g("g-max-depletion", "G-Max Depletion", "Dragon", "foe_pp", 2),
    _g("g-max-drum-solo", "G-Max Drum Solo", "Grass", fixed_power=160, ignores_ability=True),
    _g("g-max-finale", "G-Max Finale", "Fairy", "allies_heal"),
    _g("g-max-fireball", "G-Max Fireball", "Fire", fixed_power=160, ignores_ability=True),
    _g("g-max-foam-burst", "G-Max Foam Burst", "Water", "foes", "spe", -2),
    _g("g-max-gold-rush", "G-Max Gold Rush", "Normal", "foe_confuse"),
    _g("g-max-gravitas", "G-Max Gravitas", "Psychic", "gravity"),
    _g("g-max-hydrosnipe", "G-Max Hydrosnipe", "Water", fixed_power=160, ignores_ability=True),
    _g("g-max-malodor", "G-Max Malodor", "Poison", "foe_status", "poison"),
    _g("g-max-meltdown", "G-Max Meltdown", "Steel", "foe_torment"),
    _g("g-max-one-blow", "G-Max One Blow", "Dark", breaks_protect=True),
    _g("g-max-rapid-flow", "G-Max Rapid Flow", "Water", breaks_protect=True),
    _g("g-max-replenish", "G-Max Replenish", "Normal", "replenish"),
    _g("g-max-resonance", "G-Max Resonance", "Ice", "aurora_veil"),
    _g("g-max-sandblast", "G-Max Sandblast", "Ground", "foe_bind", "Sand Tomb"),
    _g("g-max-smite", "G-Max Smite", "Fairy", "foe_confuse"),
    _g("g-max-snooze", "G-Max Snooze", "Dark", "target_yawn"),
    _g("g-max-steelsurge", "G-Max Steelsurge", "Steel", "foe_hazard", "steelsurge"),
    _g("g-max-stonesurge", "G-Max Stonesurge", "Water", "foe_hazard", "stealth-rock"),
    _g("g-max-stun-shock", "G-Max Stun Shock", "Electric", "foe_status_random", ("paralysis", "poison")),
    _g("g-max-sweetness", "G-Max Sweetness", "Grass", "side_cure"),
    _g("g-max-tartness", "G-Max Tartness", "Grass", "foes", "eva", -1),
    _g("g-max-terror", "G-Max Terror", "Ghost", "foe_trap"),
    _g("g-max-vine-lash", "G-Max Vine Lash", "Grass", "foe_dot", "Grass"),
    _g("g-max-volcalith", "G-Max Volcalith", "Rock", "foe_dot", "Rock"),
    _g("g-max-volt-crash", "G-Max Volt Crash", "Electric", "foe_status", "paralysis"),
    _g("g-max-wildfire", "G-Max Wildfire", "Fire", "foe_dot", "Fire"),
    _g("g-max-wind-rage", "G-Max Wind Rage", "Flying", "clear_field")
)}

GMAX_SPECIES: dict[int, dict[str | None, str]] = {
    3: { "*": "g-max-vine-lash" }, 6: { "*": "g-max-wildfire" }, 9: { "*": "g-max-cannonade" },
    12: { "*": "g-max-befuddle" }, 25: { "*": "g-max-volt-crash" }, 52: { None: "g-max-gold-rush" },
    68: { "*": "g-max-chi-strike" }, 94: { "*": "g-max-terror" }, 99: { "*": "g-max-foam-burst" },
    131: { "*": "g-max-resonance" }, 133: { "*": "g-max-cuddle" }, 143: { "*": "g-max-replenish" },
    569: { "*": "g-max-malodor" }, 809: { "*": "g-max-meltdown" }, 812: { "*": "g-max-drum-solo" },
    815: { "*": "g-max-fireball" }, 818: { "*": "g-max-hydrosnipe" }, 823: { "*": "g-max-wind-rage" },
    826: { "*": "g-max-gravitas" }, 834: { "*": "g-max-stonesurge" }, 839: { "*": "g-max-volcalith" },
    841: { "*": "g-max-tartness" }, 842: { "*": "g-max-sweetness" }, 844: { "*": "g-max-sandblast" },
    849: { "*": "g-max-stun-shock" }, 851: { "*": "g-max-centiferno" }, 858: { "*": "g-max-smite" },
    861: { "*": "g-max-snooze" }, 869: { "*": "g-max-finale" }, 879: { "*": "g-max-steelsurge" },
    884: { "*": "g-max-depletion" },
    892: { None: "g-max-one-blow", "urshifu-rapid-strike": "g-max-rapid-flow" }
}


def gmax_move_for(species_id: int, form_slug: str | None) -> GMaxMove | None:
    options = GMAX_SPECIES.get(species_id)
    if not options:
        return None
    slug = options.get(form_slug) or options.get("*")
    return GMAX_MOVES.get(slug) if slug else None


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


def roll_wild_tera_type(species: Any, form_slug: str | None = None, rng: random.Random | None = None) -> str:
    fixed = fixed_tera_type(species, form_slug)
    if fixed:
        return fixed
    rng = rng or random
    native = _native_types(species, form_slug)
    if rng.random() < OFF_TYPE_TERA_CHANCE:
        return rng.choice([t for t in TERA_TYPES if t not in native])
    return rng.choice(native)


def default_tera_type(species: Any, form_slug: str | None, seed: int) -> str | None:
    fixed = fixed_tera_type(species, form_slug)
    if fixed:
        return fixed
    types = _native_types(species, form_slug)
    return types[seed % len(types)] if types else None
