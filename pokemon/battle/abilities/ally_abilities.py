from __future__ import annotations
from typing import TYPE_CHECKING

from random import randint

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..fixed import modify_raw
from ..move_spec import MoveCategory
from ..registry import register_ability
from .move_blocking import AromaVeil
from .status_immunity import SweetVeil
from ..text import bt

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


def _allies(ctx: Context, mon: Battler) -> list[Battler]:
    side = ctx.field.side_of(mon)
    return [b for b in side.active if b is not None and not b.fainted and b is not mon]


@register_ability("friend-guard")
class FriendGuard(Ability):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        target = ctx.current_target
        if target is None or target is owner or ctx.fixed_damage or attacker_breaks_mold(ctx):
            return None
        if ctx.field.side_of(target) is not ctx.field.side_of(owner):
            return None
        return modify_raw(damage, 3072)


@register_ability("telepathy")
class Telepathy(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if (ctx.user is not owner and ctx.field.side_of(ctx.user) is ctx.field.side_of(owner) and ctx.move.category is not MoveCategory.STATUS
                and not attacker_breaks_mold(ctx)):
            ctx.log(bt("abilities.ally_abilities.owner_avoids_attack_using", owner=owner.name))
            return True
        return None


def _plus_minus(slug: str) -> type[Ability]:
    @register_ability(slug)
    class _PlusMinus(Ability):
        async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
            for ally in _allies(ctx, owner):
                if ally.effective_ability() in ("plus", "minus"):
                    return modify_raw(value, 6144)
            return None
    _PlusMinus.__name__ = slug.title() + "Ability"
    return _PlusMinus


PlusAbility = _plus_minus("plus")
MinusAbility = _plus_minus("minus")


@register_ability("healer")
class Healer(Ability):
    residual_order = (5, 3)
    residual_order_gen4 = (10, 3)

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        for ally in _allies(ctx, owner):
            if ally.vitals.status and randint(1, 100) <= 30:
                ctx.log(bt("abilities.ally_abilities.owner_healer_cured_ally", owner=owner.name, ally=ally.name))
                ally.vitals.status = None
                ally.vitals.status_turns = 0


def _ally_veil(kinds: frozenset[str], label: str) -> Callable[[Ability, Context, Battler, Battler, str], Awaitable[bool | None]]:
    async def on_ally_block(self: Ability, ctx: Context, owner: Battler, target: Battler, kind: str) -> bool | None:
        if kind in kinds and not attacker_breaks_mold(ctx):
            ctx.log(bt("abilities.ally_abilities.target_protected_label", target=target.name, label=label))
            return True
        return None
    return on_ally_block


setattr(AromaVeil, "on_ally_block", _ally_veil(frozenset({ "volatile:attract", "volatile:disable", "volatile:encore", "volatile:taunt", "volatile:torment", "volatile:healblock" }), "Aroma Veil" ))
setattr(SweetVeil, "on_ally_block", _ally_veil(frozenset({ "status:sleep", "volatile:yawn" }), "Sweet Veil" ))
