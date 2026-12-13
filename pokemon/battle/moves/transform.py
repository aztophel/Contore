from __future__ import annotations

from ..battler import Battler
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import transform_into
from ..text import bt


@register_move("transform")
class TransformMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not await transform_into(ctx, ctx.user, target):
            ctx.result.failed = True
            ctx.log(bt("common.but_failed"))
