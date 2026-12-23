from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..stats import apply_stat_change
from ..text import bt
from ..basic_move import BasicMove

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("belly-drum")
class BellyDrumMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.vitals.max_hp == 1 or user.vitals.hp <= user.vitals.max_hp // 2:
            return bt("common.but_failed")
        if user.stages["atk"] >= 6:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = target
        user.vitals.hp -= user.vitals.max_hp // 2
        await apply_stat_change(ctx, user, "atk", 12)


@register_move("shelter")
class ShelterMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await apply_stat_change(ctx, target, "def", 2)


def _hp_lost_ok(user, divisor: int) -> bool:
    return user.vitals.max_hp > 1 and user.vitals.hp > user.vitals.max_hp // divisor


def lose_hp(ctx: MoveContext, user, amount: int, cause: str) -> bool:
    amount = max(1, amount)
    user.vitals.hp = max(0, user.vitals.hp - amount)
    ctx.log(bt(cause, user=user.name))
    return not user.fainted


@register_move("take-heart")
class TakeHeartMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if user.vitals.status is not None:
            user.vitals.status, user.vitals.status_turns, user.vitals.toxic_counter = None, 0, 0
            ctx.log(bt("moves.self_boost.user_cured_status", user=user.name))
        await apply_stat_change(ctx, user, "spa", 1)
        await apply_stat_change(ctx, user, "spd", 1)


@register_move("gear-up")
class GearUpMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return ctx.user_and_allies()

    @staticmethod
    def _eligible(battler) -> bool:
        return battler.effective_ability() in ("plus", "minus")

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if any(self._eligible(b) for b in ctx.user_and_allies()) else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target) -> None:
        if not self._eligible(target):
            return
        await apply_stat_change(ctx, target, "atk", 1)
        await apply_stat_change(ctx, target, "spa", 1)


class _CostlyBoost(BasicMove):
    divisor = 2
    cost_text = "moves.self_boost.cut_own_hp"

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if _hp_lost_ok(ctx.user, self.divisor) else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if not lose_hp(ctx, user, user.vitals.max_hp // self.divisor, self.cost_text):
            return
        await super().on_hit(ctx, target)


@register_move("fillet-away")
class FilletAwayMove(_CostlyBoost):
    divisor = 2
    cost_text = "moves.self_boost.cut_own_hp_power_up"


@register_move("clangorous-soul")
class ClangorousSoulMove(_CostlyBoost):
    divisor = 3
    cost_text = "moves.self_boost.cut_own_hp_power_up"
