from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..move_spec import MoveTarget
from ..registry import register_move
from ..stats import apply_stat_change
from ..targeting import resolve_targets
from ..volatile import Curse
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("curse")
class CurseMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        if "ghost" in (t.lower() for t in ctx.user.effective_types()):
            return resolve_targets(MoveTarget.SELECTED_POKEMON, ctx)
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if "ghost" not in (t.lower() for t in ctx.user.effective_types()):
            await apply_stat_change(ctx, target, "speed", -1)
            await apply_stat_change(ctx, target, "attack", 1)
            await apply_stat_change(ctx, target, "defense", 1)
            return

        if target.has(Curse):
            ctx.log(bt("common.but_failed"))
            return
        cost = max(1, ctx.user.vitals.max_hp // 2)
        ctx.user.vitals.hp = max(0, ctx.user.vitals.hp - cost)
        ctx.log(bt("moves.curse.user_cut_own_hp", user=ctx.user.name, target=target.name))
        if ctx.user.fainted:
            return
        target.add(Curse(), ctx.events)
