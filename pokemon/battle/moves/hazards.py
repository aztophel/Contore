from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..side_conditions import Spikes, StickyWeb, ToxicSpikes
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("spikes")
class SpikesMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        side = ctx.target_side(target)
        existing = side.get(Spikes)
        if existing is not None:
            if existing.layers >= 3:
                ctx.log(bt("common.but_failed"))
                return
            existing.layers += 1
        else:
            side.add(Spikes(layers=1), ctx.events)
        ctx.log(bt("moves.hazards.spikes_were_scattered_ground"))


@register_move("toxic-spikes")
class ToxicSpikesMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        side = ctx.target_side(target)
        existing = side.get(ToxicSpikes)
        if existing is not None:
            if existing.layers >= 2:
                ctx.log(bt("common.but_failed"))
                return
            existing.layers += 1
        else:
            side.add(ToxicSpikes(layers=1), ctx.events)
        ctx.log(bt("moves.hazards.poison_spikes_were_scattered"))


@register_move("sticky-web")
class StickyWebMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        side = ctx.target_side(target)
        if side.has(StickyWeb):
            ctx.log(bt("common.but_failed"))
            return
        side.add(StickyWeb(), ctx.events)
        ctx.log(bt("moves.hazards.sticky_web_has_been"))
