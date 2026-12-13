from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Stockpile, release_stockpile
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("stockpile")
class StockpileMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        sp = ctx.user.get(Stockpile)
        if sp is not None and sp.layers >= 3:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        sp = target.get(Stockpile)
        if sp is None:
            sp = Stockpile()
            target.add(sp, ctx.events)
        await sp.add_layer(ctx, target)
        ctx.log(bt("moves.stockpile.target_stockpiled_layers", target=target.name, layers=sp.layers))


@register_move("spit-up")
class SpitUpMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.has(Stockpile) else bt("common.but_failed")

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        sp = ctx.user.get(Stockpile)
        return sp.layers * 100 if sp is not None else None

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await release_stockpile(ctx, ctx.user)


@register_move("swallow")
class SwallowMove(Move):
    _FRACTION = (0.25, 0.5, 1.0)

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.has(Stockpile) else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        sp = target.get(Stockpile)
        layers = sp.layers if sp is not None else 1
        amount = int(target.vitals.max_hp * self._FRACTION[layers - 1])
        healed = target.heal(amount) if target.vitals.hp < target.vitals.max_hp else 0
        if healed:
            ctx.log(bt("moves.stockpile.target_regained_health_healed", target=target.name, healed=healed))
        else:
            ctx.log(bt("moves.stockpile.target_hp_full", target=target.name))
        await release_stockpile(ctx, target)
