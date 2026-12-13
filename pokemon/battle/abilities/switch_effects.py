from __future__ import annotations

from ..ability import Ability
from ..registry import register_ability
from ..text import bt


@register_ability("regenerator")
class Regenerator(Ability):
    async def on_switch_out(self, ctx, owner) -> None:
        v = owner.vitals
        v.hp = min(v.max_hp, v.hp + v.max_hp // 3)


@register_ability("natural-cure")
class NaturalCure(Ability):
    async def on_switch_out(self, ctx, owner) -> None:
        v = owner.vitals
        if v.status:
            v.status, v.status_turns, v.toxic_counter = None, 0, 0
            ctx.engine.log.append(bt("abilities.switch_effects.owner_status_cured", owner=owner.name))


def _type_changer(slug: str, display: str):
    @register_ability(slug)
    class _Protean(Ability):
        async def on_prepare_hit(self, ctx, owner) -> None:
            if owner is not ctx.user or ctx.move.slug == "struggle":
                return
            if ctx.ruleset.number >= 9 and owner.protean_used:
                return
            new_type = await ctx.events.reduce("on_modify_move_type", ctx, ctx.move.spec.type_name)
            if owner.effective_types() == [new_type]:
                return
            owner.type_override = [new_type]
            owner.protean_used = True
            ctx.log(bt("abilities.switch_effects.owner_transformed_into_new", owner=owner.name, new_type=new_type))
    _Protean.__name__ = display + "Ability"
    return _Protean


Protean = _type_changer("protean", "Protean")
Libero = _type_changer("libero", "Libero")
