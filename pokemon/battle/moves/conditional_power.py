from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability_util import lose_held_item
from ..basic_move import BasicMove
from ..context import MoveContext
from ..damage import calculate_and_apply_damage
from ..move import Move
from ..registry import register_move
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("return")
class ReturnMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return max(1, (ctx.user.identity.friendship * 10) // 25)


@register_move("frustration")
class FrustrationMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return max(1, ((255 - ctx.user.identity.friendship) * 10) // 25)


@register_move("facade")
class FacadeMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user = ctx.user
        if user.vitals.status and user.vitals.status != "sleep":
            return int((self.spec.base_power or 70) * 2)
        return None


@register_move("hex")
class HexMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.vitals.status or target.identity.ability_slug == "comatose":
            return int((self.spec.base_power or 65) * 2)
        return None


@register_move("venoshock")
class VenoshockMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.vitals.status in ("poison", "bad_poison"):
            return int((self.spec.base_power or 65) * 2)
        return None


@register_move("payback")
class PaybackMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.acted_this_turn:
            return int((self.spec.base_power or 50) * 2)
        return None


@register_move("assurance")
class AssuranceMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.last_damage_turn == ctx.engine.turn_number:
            return int((self.spec.base_power or 60) * 2)
        return None


@register_move("retaliate")
class RetaliateMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if ctx.user_side.fainted_last_turn:
            return int((self.spec.base_power or 70) * 2)
        return None


@register_move("knock-off")
class KnockOffMove(Move):
    def _removable(self, target: Battler) -> bool:
        return bool(target.identity.held_item) and target.identity.ability_slug != "sticky-hold"

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if self._removable(target) and ctx.ruleset.number >= 6:
            return int((self.spec.base_power or 65) * 1.5)
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        had_item = self._removable(target)
        item_name = target.identity.held_item
        hp_before = target.vitals.hp
        await calculate_and_apply_damage(ctx, self, target)
        if had_item and target.vitals.hp < hp_before:
            lose_held_item(target, ctx, taken=True)
            ctx.log(bt("moves.conditional_power.target_lost_item_name", target=target.name, item_name=item_name))
