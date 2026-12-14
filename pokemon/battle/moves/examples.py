# TODO: delete this (put moves where they should actually go)

from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..side_conditions import StealthRock as StealthRockCondition
from ..status import inflict_status
from ..types import type_effectiveness
from ..volatile import LeechSeed, Substitute
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("substitute")
class SubstituteMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.has(Substitute):
            return bt("common.but_failed")
        cost = user.vitals.max_hp // 4
        if user.vitals.hp <= cost:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        cost = target.vitals.max_hp // 4
        target.vitals.hp -= cost
        target.add(Substitute(hp=cost), ctx.battle.engine.events)
        ctx.log(bt("moves.examples.target_put_substitute", target=target.name))


@register_move("leech-seed")
class LeechSeedMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(LeechSeed):
            ctx.log(bt("common.but_failed"))
            return
        if "Grass" in target.effective_types():
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return
        immune = await target.consult_first("on_type_immunity", ctx, self.spec.type_name)
        if immune:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return
        target.add(LeechSeed(source_id=ctx.user.id), ctx.battle.engine.events)
        ctx.log(bt("moves.examples.target_seeded", target=target.name))


@register_move("stealth-rock")
class StealthRockMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        opp_side = ctx.target_side(target)
        if opp_side.has(StealthRockCondition):
            ctx.log(bt("common.but_failed"))
            return
        opp_side.add(StealthRockCondition(), ctx.battle.engine.events)
        ctx.log(bt("moves.examples.pointed_stones_float_air"))


@register_move("gyro-ball")
class GyroBallMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user_speed = await ctx.user.stat_async("spe", ctx)
        target_speed = await target.stat_async("spe", ctx)
        if user_speed <= 0:
            return 1
        return min(150, 25 * target_speed // user_speed + 1)


@register_move("thunder-wave")
class ThunderWaveMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if type_effectiveness(self.spec.type_name, target.effective_types(), ruleset=ctx.ruleset) == 0.0:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            ctx.result.failed = True
            return
        immune = await target.consult_first("on_type_immunity", ctx, self.spec.type_name)
        if immune:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            ctx.result.failed = True
            return
        landed = await inflict_status(ctx, target, "paralysis")
        if not landed and not ctx.result.messages:
            ctx.log(bt("common.but_failed"))
