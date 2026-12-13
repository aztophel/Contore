from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..move_spec import MoveCategory
from ..registry import register_ability
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext, MoveContext

SELF_DESTRUCT_MOVES = frozenset({ "self-destruct", "explosion", "mind-blown", "misty-explosion" })


@register_ability("shadow-tag")
class ShadowTag(Ability):
    async def on_check_trapped(self, ctx: BattleContext, owner: Battler, fleeing: Battler) -> bool | None:
        if ctx.ruleset.number >= 4 and fleeing.effective_ability() == "shadow-tag":
            return None
        return True


@register_ability("arena-trap")
class ArenaTrap(Ability):
    async def on_check_trapped(self, ctx: BattleContext, owner: Battler, fleeing: Battler) -> bool | None:
        if not fleeing.is_grounded():
            return None
        return True


@register_ability("magnet-pull")
class MagnetPull(Ability):
    async def on_check_trapped(self, ctx: BattleContext, owner: Battler, fleeing: Battler) -> bool | None:
        if "Steel" not in fleeing.effective_types():
            return None
        return True


@register_ability("damp")
class Damp(Ability):
    pass


@register_ability("truant")
class Truant(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner.truant_loafing = False

    async def on_ability_before_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is not ctx.user:
            return None
        if owner.truant_loafing:
            owner.truant_loafing = False
            ctx.log(bt("abilities.trapping_and_field.owner_loafing_around", owner=owner.name))
            return True
        owner.truant_loafing = True
        return None


@register_ability("unnerve")
class Unnerve(Ability):
    pass


@register_ability("prankster")
class Prankster(Ability):
    async def on_modify_priority(self, ctx: MoveContext, owner: Battler, priority: int) -> int | None:
        if owner is not ctx.user or ctx.move.category is not MoveCategory.STATUS:
            return None
        return priority + 1


@register_ability("gale-wings")
class GaleWings(Ability):
    async def on_modify_priority(self, ctx: MoveContext, owner: Battler, priority: int) -> int | None:
        if owner is not ctx.user or ctx.move.spec.type_name != "Flying":
            return None
        return priority + 1
