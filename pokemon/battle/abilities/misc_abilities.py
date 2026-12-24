from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..move_spec import MoveCategory
from ..registry import register_ability
from .field_effects import get_terrain, get_weather
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


@register_ability("sturdy")
class Sturdy(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner not in ctx.targets or not ctx.move.spec.is_ohko or attacker_breaks_mold(ctx):
            return None
        ctx.log(bt("abilities.move_blocking.display_blocked_attack", display="Sturdy"))
        return True

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if (ctx.ruleset.number < 5 or owner not in ctx.targets or attacker_breaks_mold(ctx)
                or owner.vitals.hp != owner.vitals.max_hp or damage < owner.vitals.hp):
            return None
        ctx.log(bt("abilities.misc_abilities.owner_hung_using_sturdy", owner=owner.name))
        return owner.vitals.hp - 1


def _double_atk(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _DoubleAtk(Ability):
        async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
            return value * 2
    _DoubleAtk.__name__ = display + "Ability"
    return _DoubleAtk


HugePower = _double_atk("huge-power", "HugePower")
PurePower = _double_atk("pure-power", "PurePower")


@register_ability("guts")
class Guts(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if not owner.vitals.status:
            return None
        return int(value * 1.5)

    async def on_negates_burn_penalty(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner.vitals.status == "burn" else None


@register_ability("marvel-scale")
class MarvelScale(Ability):
    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if not owner.vitals.status:
            return None
        return int(value * 1.5)


@register_ability("fur-coat")
class FurCoat(Ability):
    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return value * 2


@register_ability("grass-pelt")
class GrassPelt(Ability):
    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if get_terrain(ctx.field) != "grassy":
            return None
        return int(value * 1.5)


@register_ability("quick-feet")
class QuickFeet(Ability):
    async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
        if not owner.vitals.status:
            return None
        return int(value * 1.5)

    async def on_negates_paralysis_penalty(self, ctx: Context, owner: Battler) -> bool | None:
        return True


@register_ability("unburden")
class Unburden(Ability):
    async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
        if not owner.unburden_active:
            return None
        return value * 2

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner.unburden_active = False


@register_ability("defeatist")
class Defeatist(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner.vitals.hp > owner.vitals.max_hp // 2:
            return None
        return value // 2

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner.vitals.hp > owner.vitals.max_hp // 2:
            return None
        return value // 2


@register_ability("flower-gift")
class FlowerGift(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if get_weather(ctx.field) not in ("sun", "harsh-sun"):
            return None
        return int(value * 1.5)

    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if get_weather(ctx.field) not in ("sun", "harsh-sun"):
            return None
        return int(value * 1.5)


@register_ability("cheek-pouch")
class CheekPouch(Ability):
    pass


@register_ability("toxic-boost")
class ToxicBoost(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner.vitals.status not in ("poison", "bad_poison") or ctx.move.category is not MoveCategory.PHYSICAL:
            return None
        return int(value * 1.5)


@register_ability("flare-boost")
class FlareBoost(Ability):
    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner.vitals.status != "burn":
            return None
        return int(value * 1.5)


@register_ability("guard-dog")
class GuardDog(Ability):
    pass


@register_ability("poison-puppeteer")
class PoisonPuppeteer(Ability):
    pass
