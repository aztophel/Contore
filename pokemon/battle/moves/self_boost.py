from __future__ import annotations

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..stats import apply_stat_change
from ..text import bt


@register_move("belly-drum")
class BellyDrumMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.vitals.max_hp == 1 or user.vitals.hp <= user.vitals.max_hp // 2:
            return bt("common.but_failed")
        if user.stages.get("atk", 0) >= 6:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = target
        user.vitals.hp -= user.vitals.max_hp // 2
        await apply_stat_change(ctx, user, "attack", 12)
