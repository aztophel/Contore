from __future__ import annotations

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from .fixed_damage import _check_type_immunity, apply_fixed_damage


def _ohko_move(slug: str):
    @register_move(slug)
    class _OHKOMove(Move):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            if await _check_type_immunity(ctx, self, target):
                return
            await apply_fixed_damage(ctx, target, target.vitals.max_hp)
            ctx.log("It's a one-hit KO!")
    _OHKOMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _OHKOMove


FissureMove = _ohko_move("fissure")
GuillotineMove = _ohko_move("guillotine")
HornDrillMove = _ohko_move("horn-drill")
SheerColdMove = _ohko_move("sheer-cold")
