from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..battler import _Ingrain
from ..context import MoveContext
from ..registry import register_move
from ..volatile import Charging, Substitute
from ..volatile_base import SmackedDown
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


def _smack_down_applies(target: Battler, ctx: MoveContext) -> bool:
    airborne = "Flying" in target.effective_types() or target.effective_ability() == "levitate"
    forced_down = (target.effective_item() == "Iron Ball" or ctx.field.gravity
                   or target.get(_Ingrain) is not None)
    return airborne and not forced_down


@register_move("smack-down")
class SmackDownMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        had_sub = target.has(Substitute)
        await super().on_hit(ctx, target)
        if ctx.result.failed or target.fainted or had_sub or target.has(SmackedDown):
            return
        charging = target.get(Charging)
        knocked_down = charging is not None and charging.move_slug in ("fly", "bounce")
        if knocked_down:
            target.remove(Charging, ctx.events)
        if not (knocked_down or _smack_down_applies(target, ctx)):
            return
        target.add(SmackedDown(), ctx.events)
        ctx.log(bt("moves.grounding.target_fell_straight_down", target=target.name))
