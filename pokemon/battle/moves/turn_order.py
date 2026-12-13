from __future__ import annotations
from typing import TYPE_CHECKING

from random import random
from dataclasses import dataclass

from ..basic_move import BasicMove
from ..battler import Battler
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile_base import Volatile
from ..text import bt

if TYPE_CHECKING:
    from ..context import Context


def _fail(ctx: MoveContext) -> None:
    ctx.log(bt("common.but_failed"))
    ctx.result.failed = True


def _singles(ctx: MoveContext) -> bool:
    return len(ctx.battle.field.side_of(ctx.user).active) < 2


@register_move("after-you")
class AfterYouMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        entry = None if _singles(ctx) else ctx.engine.queued_move(target)
        if entry is None:
            _fail(ctx)
            return
        ctx.engine.prioritize_action(entry)
        ctx.log(bt("moves.turn_order.target_took_kind_offer", target=target.name))


@register_move("quash")
class QuashMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        entry = None if _singles(ctx) else ctx.engine.queued_move(target)
        if entry is None:
            _fail(ctx)
            return
        ctx.engine.delay_action(entry)
        ctx.log(bt("moves.turn_order.target_move_postponed", target=target.name))


@register_move("round")
class RoundMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        queue = ctx.engine._queue
        if queue:
            for entry in queue:
                user, action = entry
                if getattr(action, "move_slug", None) == "round" and not user.fainted and user.side is not None:
                    ctx.engine.prioritize_action(entry, source="round")
                    break
        return await super().on_try_use(ctx)

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return (self.spec.base_power or 0) * 2 if ctx.source_effect == "round" else None


@dataclass
class AllySwitchStall(Volatile):
    slug: str = "ally-switch"
    counter: int = 3
    turns_left: int = 2

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(AllySwitchStall, ctx.engine.events)


@register_move("ally-switch")
class AllySwitchMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if ctx.ruleset.number < 9:
            return None
        v = ctx.user.get(AllySwitchStall)
        if v is None:
            ctx.user.add(AllySwitchStall(), ctx.engine.events)
            return None
        if random() >= 1.0 / (v.counter or 1):
            ctx.user.remove(AllySwitchStall, ctx.engine.events)
            return bt("common.but_failed")
        if v.counter < 729:
            v.counter *= 3
        v.turns_left = 2
        return None

    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        side = ctx.battle.field.side_of(user)
        if len(side.active) < 2 or user not in side.active:
            _fail(ctx)
            return
        here = side.active.index(user)
        there = 0 if here == len(side.active) - 1 else len(side.active) - 1
        ally = side.active[there]
        if ally is None or ally.fainted or ally is user:
            _fail(ctx)
            return
        side.active[here], side.active[there] = ally, user
        ctx.engine._left_slot.setdefault(id(user), (side, here))
        ctx.engine._left_slot.setdefault(id(ally), (side, there))
        ctx.log(bt("moves.turn_order.user_ally_switched_places", user=user.name, ally=ally.name))
