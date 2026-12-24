from __future__ import annotations

import random

from .ability_util import ally_blocks
from .battler import Battler
from .context import Context
from .side_conditions import Safeguard
from .volatile_base import Confusion, UproarActive
from .text import STATUS_KEYS, bt

SYNCHRONIZE_STATUSES = frozenset({ "poison", "bad_poison", "burn", "paralysis" })


_TYPE_STATUS_IMMUNITY: dict[str, frozenset[str]] = {
    "burn": frozenset({ "Fire" }),
    "freeze": frozenset({ "Ice" }),
    "poison": frozenset({ "Poison", "Steel" }),
    "bad_poison": frozenset({ "Poison", "Steel" })
}
_ELECTRIC_PARALYSIS_IMMUNITY_GEN = 6


_STATUS_CURE_BERRIES = frozenset({ "Cheri Berry", "Chesto Berry", "Pecha Berry", "Rawst Berry", "Aspear Berry", "Lum Berry" })


async def inflict_status(ctx: Context, target: Battler, status: str, *, from_foe: bool = True) -> bool:
    if target.vitals.status is not None:
        return False
    if status == "sleep" and from_foe:
        if await ally_blocks(ctx, target, "status:sleep"):
            return False

    if set(target.effective_types()) & _TYPE_STATUS_IMMUNITY.get(status, frozenset()):
        ctx.log(bt("common.doesnt_affect_target", target=target.name))
        return False

    if (status == "paralysis" and "Electric" in target.effective_types()
            and ctx.ruleset.number >= _ELECTRIC_PARALYSIS_IMMUNITY_GEN):
        ctx.log(bt("common.doesnt_affect_target", target=target.name))
        return False

    field = ctx.field
    if status == "sleep" and any(b.has(UproarActive) and not b.fainted for b in field.all_battlers()):
        ctx.log(bt("status.but_uproar_kept_from"))
        return False

    rules = field.terrain_rules
    if rules is not None:
        blocked = rules.blocks_status(target, status, field)
        if blocked:
            ctx.log(blocked)
            return False

    if from_foe:
        side = ctx.target_side(target) if hasattr(ctx, "target_side") else field.side_of(target)
        infiltrates = getattr(ctx, "user", None) is not None and bool(await ctx.events.first("on_bypass_substitute", ctx))
        if side.has(Safeguard) and not infiltrates:
            ctx.log(bt("common.target_protected_safeguard", target=target.name))
            return False

    immune = await target.consult_first("on_status_immunity", ctx, status)
    if immune:
        return False

    target.vitals.status = status
    if status == "bad_poison":
        target.vitals.toxic_counter = 0
    source = getattr(ctx, "user", None)
    if (status in ("poison", "bad_poison") and source is not None and source is not target
            and source.identity.species_id == 1025 and source.effective_ability() == "poison-puppeteer"):
        if not target.has(Confusion):
            target.add(Confusion(turns_remaining=random.randint(2, 5)), ctx.engine.events)
            ctx.log(bt("abilities.modern.puppeteer", target=target.name))
    if status == "paralysis":
        target.g1_speed_quarters = 1
    elif status == "burn":
        target.g1_attack_halves = 1
    if status == "sleep":
        mech = ctx.ruleset.mechanics
        lo, hi = mech.sleep_turns_range
        target.vitals.status_turns = target.vitals.status_turns_start = random.randint(lo, hi) + (0 if mech.wake_turn_lost else 1)
    ctx.log(bt(f"status.inflicted.{status}", target=target.name) if status in STATUS_KEYS else bt("status.inflicted.other", target=target.name, status=status))

    await _try_immediate_cure_berry(ctx, target)
    await target.consult("on_afflicted_with_status", ctx, status)

    return True


async def _try_immediate_cure_berry(ctx: Context, battler: Battler) -> None:
    item_name = battler.identity.held_item
    if item_name not in _STATUS_CURE_BERRIES or battler.fainted:
        return
    item = ctx.engine.items.get(item_name)
    await item.on_end_turn(ctx, battler)
