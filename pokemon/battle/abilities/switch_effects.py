from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..registry import register_ability
from ..text import bt
from ..ability_util import is_hit_target

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext, MoveContext


@register_ability("regenerator")
class Regenerator(Ability):
    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        if not owner.fainted:
            owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + owner.vitals.max_hp // 3)


@register_ability("natural-cure")
class NaturalCure(Ability):
    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        v = owner.vitals
        if v.status:
            v.status, v.status_turns, v.toxic_counter = None, 0, 0
            ctx.engine.log.append(bt("abilities.switch_effects.owner_status_cured", owner=owner.name))


def _type_changer(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _Protean(Ability):
        async def on_prepare_hit(self, ctx: MoveContext, owner: Battler) -> None:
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


@register_ability("emergency-exit")
@register_ability("wimp-out")
class EmergencyExit(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if (is_hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage
                and owner.side is not None and owner.side.alive_bench() and ctx.engine._pending_pivot is None):
            ctx.log(bt("abilities.gap_fill.emergency_exit", owner=owner.name))
            ctx.engine._pending_pivot = {"user": owner, "kind": "switch"}


@register_ability("neutralizing-gas")
class NeutralizingGas(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner.gas_ending = False
        ctx.log(bt("abilities.modern.neutralizing_gas", owner=owner.name))
        for battler in ctx.field.all_battlers():
            if battler is not owner:
                ctx.engine.sync_ability_and_item(battler)

    async def _end(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.gas_ending:
            return
        others = [b for b in ctx.field.all_battlers() if b is not owner and not b.fainted]
        suppressed = [b for b in others if b.effective_ability() == "" and b.raw_ability()]
        owner.gas_ending = True
        ctx.log(bt("abilities.modern.neutralizing_gas_gone"))
        for battler in suppressed:
            if battler.effective_ability():
                ctx.engine.sync_ability_and_item(battler)
                await battler.consult("on_switch_in", ctx)

    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        await self._end(ctx, owner)

    async def on_faint(self, ctx: BattleContext, owner: Battler) -> None:
        await self._end(ctx, owner)
