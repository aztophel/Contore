from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..side_conditions import HAZARDS, Spikes, StealthRock, StickyWeb, ToxicSpikes
from ..text import bt
from ..basic_move import BasicMove
from ..volatile import Substitute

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


@register_move("stone-axe")
class StoneAxeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not ctx.hit_landed or ctx.user.fainted:
            return
        side = ctx.target_side(target)
        if not side.has(StealthRock):
            side.add(StealthRock(), ctx.engine.events)
            ctx.log(bt("moves.hazards.pointed_stones_float_air"))


@register_move("ceaseless-edge")
class CeaselessEdgeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not ctx.hit_landed or ctx.user.fainted:
            return
        side = ctx.target_side(target)
        existing = side.get(Spikes)
        if existing is None:
            side.add(Spikes(layers=1), ctx.engine.events)
        elif existing.layers < 3:
            existing.layers += 1
        else:
            return
        ctx.log(bt("moves.hazards.spikes_were_scattered_ground"))


@register_move("tidy-up")
class TidyUpMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        events = ctx.engine.events
        cleared = False
        for side in (ctx.field.side_a, ctx.field.side_b):
            for cond in HAZARDS:
                cleared |= side.remove(cond, events) is not None
        for b in ctx.field.all_battlers():
            cleared |= b.remove(Substitute, events) is not None
        if cleared:
            ctx.log(bt("moves.hazards.tidying_up_complete"))
        await super().on_hit(ctx, target)


@register_move("stealth-rock")
class StealthRockMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        opp_side = ctx.target_side(target)
        if opp_side.has(StealthRock):
            ctx.log(bt("common.but_failed"))
            return
        opp_side.add(StealthRock(), ctx.battle.engine.events)
        ctx.log(bt("moves.hazards.pointed_stones_float_air"))
