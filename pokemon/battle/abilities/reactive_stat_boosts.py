from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..registry import register_ability
from ..text import bt, stat_name

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


def _reactive_boost(slug: str, stat: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _Reactive(Ability):
        async def on_stat_lowered(self, ctx: Context, owner: Battler, lowered: str, diff: int) -> None:
            msg = await owner.clamp_stage(ctx, stat, 2)
            ctx.log(msg if msg else bt("abilities.reactive_stat_boosts.owner_display_raised_label", owner=owner.name, display=display, label=stat_name(stat)))
    _Reactive.__name__ = display + "Ability"
    return _Reactive


Defiant = _reactive_boost("defiant", "atk", "Defiant")
Competitive = _reactive_boost("competitive", "spa", "Competitive")


@register_ability("liquid-ooze")
class LiquidOoze(Ability):
    async def on_modify_drain(self, ctx: MoveContext, owner: Battler, amount: int) -> int | None:
        targets = getattr(ctx, "targets", None)  # end-of-turn drains (Leech Seed) have no move context
        if targets is not None and owner not in targets:
            return None
        move = getattr(ctx, "move", None)
        if ctx.ruleset.number <= 4 and move is not None and move.spec.slug == "dream-eater":
            return None
        return -amount
