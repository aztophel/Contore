from __future__ import annotations

from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..stats import apply_stat_change
from ..volatile import Minimize


@register_move("minimize")
class MinimizeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if ctx.ruleset.number >= 5:
            await super().on_hit(ctx, target)
        else:
            await apply_stat_change(ctx, target, "evasion", 1)
        if not target.has(Minimize):
            target.add(Minimize(), ctx.events)
