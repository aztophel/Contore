from __future__ import annotations

from ..basic_move import BasicMove
from ..battler import Battler
from ..context import MoveContext
from ..registry import register_move
from ..side_conditions import Rainbow, SeaOfFire, Swamp
from ..text import bt
from ...ui.actions import MoveAction

PLEDGES = frozenset({ "fire-pledge", "water-pledge", "grass-pledge" })

_COMBOS = {
    frozenset({ "fire-pledge", "water-pledge" }): ("Water", Rainbow, "rainbow_start", True),
    frozenset({ "fire-pledge", "grass-pledge" }): ("Fire", SeaOfFire, "sea_of_fire_start", False),
    frozenset({ "water-pledge", "grass-pledge" }): ("Grass", Swamp, "swamp_start", False)
}
COMBINED_POWER = 150


class PledgeMove(BasicMove):
    def _combo(self, ctx: MoveContext):
        if ctx.pledge_source is None:
            return None
        return _COMBOS.get(frozenset({ ctx.pledge_source, self.spec.slug }))

    async def on_move_start(self, ctx: MoveContext) -> None:
        await super().on_move_start(ctx)
        if ctx.pledge_source is not None:
            return
        queue = ctx.engine._queue or []
        for entry in queue:
            ally, action = entry
            if (ally is ctx.user or ally.fainted or ally.side is not ctx.user.side or not isinstance(action, MoveAction)
                    or action.gimmick == "z" or ally.dynamax_turns
                    or action.move_slug not in PLEDGES or action.move_slug == self.spec.slug):
                continue
            queue.remove(entry)
            queue.insert(0, entry)
            meta = ctx.engine._meta(action)
            meta["order"], meta["pledge"] = 3, self.spec.slug
            ctx.hit_skipped = True
            ctx.log(bt("moves.pledge.waiting", user=ctx.user.name, ally=ally.name))
            return

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if self._combo(ctx) is None:
            return None
        ctx.log(bt("moves.pledge.combine"))
        return COMBINED_POWER

    async def on_modify_type(self, ctx: MoveContext, target: Battler, move_type: str) -> str | None:
        combo = self._combo(ctx)
        if combo is None:
            return None
        ctx.force_stab = True
        return combo[0]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        combo = self._combo(ctx)
        if combo is None or ctx.hits_landed <= 0:
            return
        _, condition, message, own_side = combo
        side = ctx.user.side if own_side else target.side
        if side is not None and not side.has(condition):
            side.add(condition(), ctx.engine.events)
            ctx.log(bt(f"moves.pledge.{message}"))


for _slug in sorted(PLEDGES):
    register_move(_slug)(type(_slug.title().replace("-", ""), (PledgeMove,), {}))
