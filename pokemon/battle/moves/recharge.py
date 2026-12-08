from __future__ import annotations

from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..volatile import MustRecharge


def _recharge_move(slug: str):
    @register_move(slug)
    class _RechargeMove(BasicMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            await super().on_hit(ctx, target)
            if ctx.user.identity.ability_slug != "truant":
                ctx.user.add(MustRecharge(), ctx.events)
    _RechargeMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _RechargeMove


HyperBeamMove = _recharge_move("hyper-beam")
GigaImpactMove = _recharge_move("giga-impact")
RockWreckerMove = _recharge_move("rock-wrecker")
RoarOfTimeMove = _recharge_move("roar-of-time")
