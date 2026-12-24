from __future__ import annotations
from typing import TYPE_CHECKING

from random import randint

from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Bide
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("bide")
class BideMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        existing = user.get(Bide)
        if existing is None:
            user.add(Bide(turns_remaining=randint(2, 3) if ctx.ruleset.number <= 2 else 2), ctx.events)
            return bt("moves.bide.user_began_storing_energy", user=user.name)
        existing.turns_remaining -= 1
        if existing.turns_remaining > 0:
            return bt("moves.bide.user_storing_energy", user=user.name)
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        bide = user.get(Bide)
        total = bide.total_damage if bide else 0
        source = None
        if bide is not None and bide.last_damage_source_id is not None:
            source = next((b for b in ctx.field.all_battlers() if b.id == bide.last_damage_source_id), None)
        if bide is not None:
            user.remove(Bide, ctx.events)

        if total <= 0 or source is None or source.fainted:
            ctx.log(bt("common.but_failed"))
            return

        ctx.log(bt("moves.bide.user_unleashed_fury", user=user.name))
        dealt = min(source.vitals.hp, total * 2)
        source.vitals.hp = max(0, source.vitals.hp - dealt)
        ctx.log(bt("moves.bide.source_took_damage", source=source.name, damage=total * 2))
        if source.fainted:
            ctx.log(bt("moves.bide.source_fainted", source=source.name))
