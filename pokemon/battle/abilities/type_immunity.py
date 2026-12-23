from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..registry import register_ability
from ..volatile import FlashFireBoost
from ..text import bt, stat_name

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext, MoveContext


def _blocked_by_mold_breaker(ctx: MoveContext, owner: Battler) -> bool:
    is_defender = owner is not ctx.user
    return is_defender and attacker_breaks_mold(ctx)


def _simple_immunity(slug: str, block_type: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _SimpleImmunity(Ability):
        async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
            if type_name != block_type or _blocked_by_mold_breaker(ctx, owner):
                return None
            return True
    _SimpleImmunity.__name__ = display.replace(" ", "") + "Ability"
    return _SimpleImmunity


@register_ability("levitate")
class Levitate(Ability):
    pass

@register_ability("well-baked-body")
class WellBakedBody(Ability):
    async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
        if type_name != "Fire" or _blocked_by_mold_breaker(ctx, owner):
            return None
        msg = await owner.clamp_stage(ctx, "def", 2)
        if msg:
            ctx.log(msg)
        return True


def _heal_on_hit(slug: str, block_type: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _HealAbsorb(Ability):
        async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
            if type_name != block_type or _blocked_by_mold_breaker(ctx, owner):
                return None
            if owner.vitals.hp < owner.vitals.max_hp:
                healed = owner.heal(max(1, owner.vitals.max_hp // 4))
                if healed:
                    ctx.log(bt("abilities.type_immunity.display_restored_owner_hp", display=display, owner=owner.name, heal=healed))
                else:
                    ctx.log(bt("abilities.type_immunity.display_made_owner_immune", display=display, owner=owner.name))
            else:
                ctx.log(bt("abilities.type_immunity.display_made_owner_immune", display=display, owner=owner.name))
            return True
    _HealAbsorb.__name__ = display.replace(" ", "") + "Ability"
    return _HealAbsorb


WaterAbsorb = _heal_on_hit("water-absorb", "Water", "Water Absorb")
VoltAbsorb = _heal_on_hit("volt-absorb", "Electric", "Volt Absorb")
EarthEater = _heal_on_hit("earth-eater", "Ground", "Earth Eater")


def _stat_boost_on_hit(slug: str, block_type: str, stat: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _StatBoostAbsorb(Ability):
        async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
            if type_name != block_type or _blocked_by_mold_breaker(ctx, owner):
                return None
            if slug in ("lightning-rod", "storm-drain") and ctx.ruleset.number < 5:
                return None
            label = stat_name(stat)
            if owner.stages.get(stat, 0) < 6:
                await owner.clamp_stage(ctx, stat, 1)
                ctx.log(bt("abilities.type_immunity.display_raised_owner_label", display=display, owner=owner.name, label=label))
            else:
                ctx.log(bt("abilities.type_immunity.display_made_owner_immune", display=display, owner=owner.name))
            return True
    _StatBoostAbsorb.__name__ = display.replace(" ", "") + "Ability"
    return _StatBoostAbsorb


StormDrain = _stat_boost_on_hit("storm-drain", "Water", "spa", "Storm Drain")
LightningRod = _stat_boost_on_hit("lightning-rod", "Electric", "spa", "Lightning Rod")
MotorDrive = _stat_boost_on_hit("motor-drive", "Electric", "spe", "Motor Drive")
SapSipper = _stat_boost_on_hit("sap-sipper", "Grass", "atk", "Sap Sipper")


@register_ability("flash-fire")
class FlashFire(Ability):
    async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
        if type_name != "Fire" or _blocked_by_mold_breaker(ctx, owner):
            return None
        if not owner.has(FlashFireBoost):
            owner.add(FlashFireBoost(), ctx.engine.events)
        ctx.log(bt("abilities.type_immunity.owner_flash_fire_raised", owner=owner.name))
        return True

    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        owner.remove(FlashFireBoost, ctx.engine.events)


@register_ability("wonder-guard")
class WonderGuard(Ability):
    async def on_modify_type_effectiveness(self, ctx: MoveContext, owner: Battler, effectiveness: float) -> float | None:
        if owner is ctx.user or _blocked_by_mold_breaker(ctx, owner):
            return None
        if effectiveness < 2.0 and effectiveness != 0.0 and ctx.move.category.value != "status":
            ctx.log(bt("abilities.type_immunity.wonder_guard_blocked_attack"))
            return 0.0
        return None


@register_ability("scrappy")
class Scrappy(Ability):
    async def on_ignore_type_immunity(self, ctx: MoveContext, owner: Battler, move_type: str) -> bool | None:
        if owner is ctx.user and move_type in ("Normal", "Fighting"):
            return True
        return None
