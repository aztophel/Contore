from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..move_spec import MoveCategory
from ..registry import register_move
from ..types import type_effectiveness
from .fixed_damage import apply_fixed_damage
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


def _reflect_damage_move(slug: str, category: MoveCategory, multiplier: float) -> type[Move]:
    @register_move(slug)
    class _ReflectDamageMove(Move):
        async def get_targets(self, ctx: MoveContext) -> list:
            source = ctx.user.last_damage_from
            return [source] if source is not None and not source.fainted else []

        async def on_try_use(self, ctx: MoveContext) -> str | None:
            user = ctx.user
            if ctx.ruleset.number == 1 and category is MoveCategory.PHYSICAL:
                countered = user.last_damage_type in ("Normal", "Fighting")
            else:
                countered = user.last_damage_category is category
            if (user.last_damage_turn != ctx.engine.turn_number
                    or not countered
                    or user.last_damage_from is None):
                return bt("common.but_failed")
            return None

        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            if ctx.ruleset.number > 1 and type_effectiveness(self.spec.type_name, target.effective_types(), ruleset=ctx.ruleset) == 0.0:
                ctx.log(bt("common.doesnt_affect_target", target=target.name))
                return
            amount = max(1, int(ctx.user.last_damage_taken * multiplier))
            await apply_fixed_damage(ctx, target, amount)
    _ReflectDamageMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ReflectDamageMove


CounterMove = _reflect_damage_move("counter", MoveCategory.PHYSICAL, 2.0)
MirrorCoatMove = _reflect_damage_move("mirror-coat", MoveCategory.SPECIAL, 2.0)


@register_move("metal-burst")
class MetalBurstMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        source = ctx.user.last_damage_from
        return [source] if source is not None and not source.fainted else []

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if (user.last_damage_turn != ctx.engine.turn_number
                or user.last_damage_from is None):
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        amount = max(1, int(ctx.user.last_damage_taken * 1.5))
        await apply_fixed_damage(ctx, target, amount)


@register_move("comeuppance")
class ComeuppanceMove(MetalBurstMove):
    pass
