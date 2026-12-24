from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move

if TYPE_CHECKING:
    from ..battler import Battler
    from ..move import Move


_WEIGHT_BREAKPOINTS = [(200, 120), (100, 100), (50, 80), (25, 60), (10, 40), (0, 20)]
_WEIGHT_RATIO_BREAKPOINTS = [(5, 120), (4, 100), (3, 80), (2, 60)]


@register_move("electro-ball")
class ElectroBallMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user_speed = await ctx.user.stat_async("spe", ctx)
        target_speed = await target.stat_async("spe", ctx)
        ratio = user_speed // target_speed if target_speed > 0 else 0
        return [40, 60, 80, 120, 150][min(ratio, 4)]


def _hp_ratio_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _HPRatioMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            user = ctx.user
            ratio = max((user.vitals.hp * 48) // user.vitals.max_hp, 1)
            if ratio < 2:
                return 200
            if ratio < 5:
                return 150
            if ratio < 10:
                return 100
            if ratio < 17:
                return 80
            if ratio < 33:
                return 40
            return 20
    _HPRatioMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _HPRatioMove


ReversalMove = _hp_ratio_move("reversal")
FlailMove = _hp_ratio_move("flail")


def _hp_fraction_power_move(slug: str, base: int = 150) -> type[Move]:
    @register_move(slug)
    class _HPFractionPowerMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            user = ctx.user
            return max(1, int(base * user.vitals.hp / user.vitals.max_hp))
    _HPFractionPowerMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _HPFractionPowerMove


EruptionMove = _hp_fraction_power_move("eruption")
WaterSpoutMove = _hp_fraction_power_move("water-spout")


def _target_hp_fraction_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _TargetHPFractionMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            hp, mx = target.vitals.hp, target.vitals.max_hp
            if ctx.ruleset.number <= 4:
                return hp * 120 // mx + 1
            p = (hp * 100 * 4096 * 2 + mx) // (2 * mx)
            return max(1, ((120 * p + 2047) // 4096) // 100)
    _TargetHPFractionMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TargetHPFractionMove


WringOutMove = _target_hp_fraction_move("wring-out")
CrushGripMove = _target_hp_fraction_move("crush-grip")


def _target_weight_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _TargetWeightMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            if ctx.ruleset.number <= 2 and self.spec.base_power:
                return None
            weight = await target.effective_weight(ctx)
            for threshold, bp in _WEIGHT_BREAKPOINTS:
                if weight >= threshold:
                    return bp
            return 20
    _TargetWeightMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TargetWeightMove


LowKickMove = _target_weight_move("low-kick")
GrassKnotMove = _target_weight_move("grass-knot")


def _weight_ratio_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _WeightRatioMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            user_weight = round(await ctx.user.effective_weight(ctx) * 10)
            target_weight = round(await target.effective_weight(ctx) * 10)
            for multiple, bp in _WEIGHT_RATIO_BREAKPOINTS:
                if user_weight >= target_weight * multiple:
                    return bp
            return 40
    _WeightRatioMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _WeightRatioMove


HeavySlamMove = _weight_ratio_move("heavy-slam")
HeatCrashMove = _weight_ratio_move("heat-crash")


@register_move("gyro-ball")
class GyroBallMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user_speed = await ctx.user.stat_async("spe", ctx)
        target_speed = await target.stat_async("spe", ctx)
        if user_speed <= 0:
            return 1
        return min(150, 25 * target_speed // user_speed + 1)
