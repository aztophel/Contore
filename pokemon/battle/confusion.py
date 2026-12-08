from __future__ import annotations

import random

from .battler import Battler
from .context import MoveContext
from .side_conditions import Safeguard
from .volatile import Confusion


async def apply_confusion(ctx: MoveContext, target: Battler, *, announce_failure: bool = True, from_foe: bool = True) -> bool:
    if target.has(Confusion):
        if announce_failure:
            ctx.log("But it failed!")
        return False
    immune = await target.consult_first("on_status_immunity", ctx, "confusion")
    if immune:
        return False
    rules = ctx.field.terrain_rules
    blocked = rules.blocks_volatile(target, "confusion", ctx.field, ctx.ruleset.number) if rules else None
    if blocked:
        ctx.log(blocked)
        return False
    if from_foe and target is not ctx.user and ctx.field.side_of(target).get(Safeguard) is not None and not await ctx.events.first("on_bypass_substitute", ctx):
        ctx.log(f"**{target.name}** is protected by Safeguard!")
        return False
    target.add(Confusion(turns_remaining=random.randint(2, 5)), ctx.battle.engine.events)
    ctx.log(f"**{target.name}** became confused!")
    return True
