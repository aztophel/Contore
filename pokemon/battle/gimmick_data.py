from __future__ import annotations

from .move_spec import MoveCategory

DYNAMAX_TURNS = 3
DYNAMAX_LEVEL_RATIO = 2.0 # 1.5 + dynamaxLevel * 0.05, to a max dynamaxLevel of 10
# TODO: implement dynamax levels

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

GEAR = { "z": "Z-Power Ring", "dynamax": "Dynamax Band", "tera": "Tera Orb" }
TERA_TYPES = tuple(Z_MOVES)
