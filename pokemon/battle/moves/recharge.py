from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..volatile import MustRecharge, Substitute

if TYPE_CHECKING:
    from ..move import Move
    from ..battler import Battler


def _recharge_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _RechargeMove(BasicMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            await super().on_hit(ctx, target)
            if ctx.ruleset.number == 1 and (target.fainted or (ctx.sub_absorbed > 0 and not target.has(Substitute))):
                return
            if ctx.user.identity.ability_slug != "truant":
                ctx.user.add(MustRecharge(), ctx.events)
    _RechargeMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _RechargeMove


HyperBeamMove = _recharge_move("hyper-beam")
GigaImpactMove = _recharge_move("giga-impact")
RockWreckerMove = _recharge_move("rock-wrecker")
RoarOfTimeMove = _recharge_move("roar-of-time")


for _slug in ("blast-burn", "frenzy-plant", "hydro-cannon", "eternabeam", "prismatic-laser", "meteor-assault"):
    _recharge_move(_slug)
