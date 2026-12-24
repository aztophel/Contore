from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..dex.gamedata import moves_data
from .ability_util import set_ability
from .forms import effective_form_slug, refresh_emoji, set_battle_form
from .gimmick_data import (
    CANNOT_DYNAMAX_SPECIES, DYNAMAX_IMMUNE_TO, DYNAMAX_TURNS, GEAR, GMAX_MOVES, MAX_GUARD_BYPASS, MAX_GUARD_NAME,
    MAX_GUARD_SLUG, MAX_MOVES, SIGNATURE_Z, TERA_TYPES, Z_CRYSTAL_TYPES, Z_MOVES, GMaxMove, dynamax_hp_ratio,
    gmax_move_for, max_move_power
)
from .move_spec import MoveCategory, MoveFlag, MoveSpec, MoveTarget
from .volatile_base import DynamaxState
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .context import MoveContext
    from .engine import BattleEngine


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
    if kind == "dynamax" and battler.dynamax_turns or battler.transformed_into is not None or battler.identity.species_id in CANNOT_DYNAMAX_SPECIES:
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


def gmax_for(user: Battler | None) -> GMaxMove | None:
    if user is None or not user.gigantamax:
        return None
    return gmax_move_for(user.identity.species_id, user.identity.form_slug)


def max_move_info(engine: BattleEngine, base_slug: str, user: Battler | None = None) -> tuple[str, str, str, MoveCategory, int | None, tuple, GMaxMove | None]:
    spec = engine.moves.spec(base_slug)
    if spec.category is MoveCategory.STATUS:
        return MAX_GUARD_SLUG, MAX_GUARD_NAME, spec.type_name, spec.category, None, ("guard",), None
    power = _gimmick(base_slug).get("max") or max_move_power(spec.base_power, spec.type_name)

    gmax = gmax_for(user)
    if gmax is not None and gmax.type_name == spec.type_name:
        return gmax.slug, gmax.name, spec.type_name, spec.category, gmax.fixed_power or power, ("gmax", *gmax.effect), gmax
    slug, name, effect = MAX_MOVES.get(spec.type_name, MAX_MOVES["Normal"])
    return slug, name, spec.type_name, spec.category, power, effect, None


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
    if user.gmax_form_active:
        user.gmax_form_active = False
        user.current_species = None
        user.render_form = None
        if engine is not None:
            refresh_emoji(user)
    if engine is not None:
        engine.log.append(bt("gimmicks.user_returned_normal_size", user=user.name))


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
    engine.log.append(bt("gimmicks.user_terastallized_into_tera", user=user.name, tera_type=user.tera_type))
    if user.identity.species_id == 1024:
        if effective_form_slug(user) == "terapagos-terastal" and set_battle_form(engine, user, "terapagos-stellar"):
            user.permanent_form = True
            set_ability(battle_ctx, user, "teraform-zero")
    await user.consult("on_after_tera", battle_ctx)


def original_types(user: Battler) -> list[str]:
    cs = user.current_species
    return list(cs["types"]) if cs and cs.get("types") else list(user.identity.types)


def stab_multiplier(user: Battler, move_type: str, ctx: MoveContext = None) -> float:
    if user.terastallized and user.tera_type == "Stellar":
        own = move_type in original_types(user)
        spent_by_this_move = ctx is not None and ctx.stellar_boost == move_type
        if move_type not in user.stellar_boosted or spent_by_this_move:
            if ctx is not None:
                ctx.stellar_boost = move_type
            if user.identity.species_id != 1024:
                user.stellar_boosted.add(move_type)
            return 2.0 if own else 1.2
        return 1.5 if own else 1.0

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
