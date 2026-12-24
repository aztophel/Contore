from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice

from ..ability import Ability
from ..registry import register_ability
from ..text import bt
from ..held_items.end_of_turn import eat_stolen_berry

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext


@register_ability("pickup")
class Pickup(Ability):
    residual_order = (29, 9)

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if ctx.ruleset.number < 5 or owner.fainted or owner.identity.held_item:
            return
        pool = [b for b in ctx.field.all_battlers() if b is not owner and b.last_item and b.used_item_this_turn]
        if not pool:
            return
        source = choice(pool)
        item, source.last_item = source.last_item, None
        assert item is not None
        owner.identity.held_item = item
        owner.unburden_active = False
        ctx.engine.sync_ability_and_item(owner)
        ctx.log(bt("abilities.item_tracking_abilities.owner_found_one_item", owner=owner.name, item=item))


@register_ability("ripen")
class Ripen(Ability):
    pass


@register_ability("cud-chew")
class CudChew(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.cud_chew is None or owner.fainted or ctx.engine.turn_number <= owner.cud_chew[1]:
            return
        berry, owner.cud_chew = owner.cud_chew[0], None
        await eat_stolen_berry(ctx, owner, berry, message="abilities.modern.cud_chew")

    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        owner.cud_chew = None
