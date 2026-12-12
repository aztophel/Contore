from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..dex.gamedata import moves_data
from .moves.gimmick_moves import make_max_move, make_z_move
from .move_spec import MoveCategory, MoveFlag, MoveSpec, MoveTarget
from .volatile import DynamaxState, Substitute, Torment

if TYPE_CHECKING:
    from .battler import Battler
    from .context import BattleContext
    from .engine import BattleEngine
    from .move import Move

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


def _enabled(engine: BattleEngine, kind: str) -> bool:
    m = engine.ruleset.mechanics
    return { "z": m.has_z_moves, "dynamax": m.has_dynamax, "tera": m.has_terastallization }[kind]


def gimmick_owner(battler: Battler):
    side = battler.side
    return battler.owner_id if battler.owner_id is not None else getattr(side, "trainer_id", None)


def gimmick_status(engine: BattleEngine, battler: Battler, kind: str) -> str | None:
    if not _enabled(engine, kind) or battler.fainted or battler.side is None:
        return None
    side, owner = battler.side, gimmick_owner(battler)
    if owner not in side.gear.get(kind, ()):
        return None
    if kind == "dynamax" and (battler.dynamax_turns or battler.transformed_into is not None):
        return None
    if kind == "tera" and (battler.terastallized or not battler.tera_type or battler.mega_evolved):
        return None
    if kind == "z" and not any(z_option(engine, battler, s.move_slug) for s in battler.moves.slots):
        return None
    return "spent" if owner in side.gear_used.get(kind, ()) else "ready"


@dataclass(frozen=True)
class ZOption:
    slug: str
    name: str
    type_name: str
    category: MoveCategory
    power: int | None
    signature: dict | None = None


def _gimmick(slug: str) -> dict:
    return (moves_data().get(slug) or {}).get("gimmick", {})


def z_option(engine: BattleEngine, battler: Battler, base_slug: str) -> ZOption | None:
    item = battler.effective_item()
    slot = next((s for s in battler.moves.slots if s.move_slug == base_slug), None)
    if slot is None or slot.pp <= 0 or base_slug == "struggle":
        return None

    spec = engine.moves.spec(base_slug)
    sig = SIGNATURE_Z.get(item)
    if sig is not None:
        if base_slug == sig["base"] and battler.identity.species_id == sig["species_id"]:
            return ZOption(sig["slug"], sig["name"], sig["type"], sig["category"], sig["power"], sig)
        return None

    z_type = Z_CRYSTAL_TYPES.get(item)
    if z_type is None or spec.type_name != z_type:
        return None

    data = _gimmick(base_slug).get("z")
    if spec.category is MoveCategory.STATUS:
        return ZOption(base_slug, spec.display_name, spec.type_name, spec.category, None) if data else None
    if not data or "bp" not in data:
        return None

    slug, name = Z_MOVES[z_type]
    return ZOption(slug, name, spec.type_name, spec.category, data["bp"])


def max_move_info(engine: BattleEngine, base_slug: str) -> tuple[str, str, str, MoveCategory, int | None, tuple]:
    spec = engine.moves.spec(base_slug)
    if spec.category is MoveCategory.STATUS:
        return MAX_GUARD_SLUG, MAX_GUARD_NAME, spec.type_name, spec.category, None, ("guard",)
    power = _gimmick(base_slug).get("max") or max(70, min(150, (spec.base_power or 0)))
    slug, name, effect = MAX_MOVES.get(spec.type_name, MAX_MOVES["Normal"])
    return slug, name, spec.type_name, spec.category, power, effect


def powered_move(engine: BattleEngine, user: Battler, move: Move, gimmick: str | None) -> tuple[Move, bool]:
    slug = move.slug
    if slug == "struggle":
        return move, False
    if user.dynamax_turns:
        return make_max_move(engine, user, move), True

    if gimmick == "z":
        option = z_option(engine, user, slug)
        if option is not None and gimmick_status(engine, user, "z") == "ready":
            side, owner = user.side, gimmick_owner(user)
            side.gear_used.setdefault("z", set()).add(owner)
            return make_z_move(engine, user, move, option), True
    return move, False


async def perform_dynamax(engine: BattleEngine, battle_ctx: BattleContext, user: Battler) -> None:
    side, owner = user.side, gimmick_owner(user)
    side.gear_used.setdefault("dynamax", set()).add(owner)
    user.remove(Substitute, engine.events)
    user.remove(Torment, engine.events)
    user.dynamax_turns = DYNAMAX_TURNS
    user.undynamaxed_max_hp = user.vitals.max_hp
    user.vitals.max_hp = int(user.vitals.max_hp * DYNAMAX_LEVEL_RATIO)
    user.vitals.hp = int(user.vitals.hp * DYNAMAX_LEVEL_RATIO)
    user.choice_locked_move = None
    user.add(DynamaxState(), engine.events)
    engine.log.append(f"**{user.name}** Dynamaxed!")


def end_dynamax(engine: BattleEngine | None, user: Battler) -> None:
    if user.undynamaxed_max_hp is None:
        return

    base = user.undynamaxed_max_hp
    scaled = -(-user.vitals.hp * base // max(1, user.vitals.max_hp))
    user.vitals.max_hp = base
    user.vitals.hp = min(base, scaled) if user.vitals.hp > 0 else 0
    user.dynamax_turns = 0
    user.undynamaxed_max_hp = None
    user.remove(DynamaxState, engine.events if engine is not None else None)
    if engine is not None:
        engine.log.append(f"**{user.name}** returned to its normal size!")


async def tick_dynamax(engine: BattleEngine) -> None:
    for b in engine.field.all_battlers():
        if b.dynamax_turns and not b.fainted:
            b.dynamax_turns -= 1
            if b.dynamax_turns <= 0:
                end_dynamax(engine, b)


async def perform_terastallize(engine: BattleEngine, battle_ctx, user: Battler) -> None:
    side, owner = user.side, gimmick_owner(user)
    side.gear_used.setdefault("tera", set()).add(owner)
    user.terastallized = True
    engine.log.append(f"**{user.name}** terastallized into the **{user.tera_type}** type!")


def original_types(user: Battler) -> list[str]:
    cs = user.current_species
    return list(cs["types"]) if cs and cs.get("types") else list(user.identity.types)


def stab_multiplier(user: Battler, move_type: str) -> float:
    if user.terastallized and user.tera_type:
        original = original_types(user)
        if move_type == user.tera_type:
            return 2.0 if move_type in original else 1.5
        return 1.5 if move_type in original else 1.0
    return 1.5 if move_type in user.effective_types() else 1.0


def tera_power_floor(user: Battler, spec: MoveSpec, move_type: str, power: int) -> int:
    if (user.terastallized and move_type == user.tera_type and 0 < power < 60 and spec.priority <= 0
            and spec.max_hits <= 1 and spec.base_power and spec.slug not in ("dragon-energy",)):
        return 60
    return power


def powered_spec(base: MoveSpec, *, slug: str, name: str, type_name: str, category: MoveCategory, power: int | None, target: MoveTarget | None = None, flags: MoveFlag = MoveFlag.NONE) -> MoveSpec:
    return dataclasses.replace(
        base, slug=slug, display_name=name, type_name=type_name, category=category, base_power=power,
        always_hits=True, ailment=None, ailment_chance=0, flinch_chance=0, stat_changes=[], stat_chance=0, drain=0,
        healing=0, min_hits=1, max_hits=1, crit_rate_stage=0, is_ohko=False, flags=flags,
        **({"target": target} if target is not None else {})
    )
