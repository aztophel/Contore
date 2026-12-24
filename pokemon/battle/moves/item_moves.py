from __future__ import annotations
from typing import TYPE_CHECKING

from ...dex.gamedata import item_move_data
from ..ability_util import attacker_breaks_mold, lose_held_item
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..status import inflict_status
from ..volatile import try_flinch
from ..text import bt
from ..stats import apply_stat_change
from ..held_items.end_of_turn import eat_stolen_berry

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context


def _failed(ctx: Context) -> None:
    ctx.log(bt("common.but_failed"))


def can_take_item(ctx: MoveContext, holder: Battler, taker: Battler) -> bool:
    item = holder.identity.held_item
    if not item:
        return False
    if holder is not taker:
        if holder.effective_ability() == "sticky-hold" and item != "Sticky Barb" and not attacker_breaks_mold(ctx):
            return False
        if ctx.ruleset.number == 4 and "multitype" in (holder.effective_ability(), taker.effective_ability()):
            return False
    return True


def set_item(ctx: MoveContext, mon: Battler, item: str | None) -> None:
    if item:
        mon.identity.held_item = item
        mon.unburden_active = False
        ctx.engine.sync_ability_and_item(mon)
    else:
        lose_held_item(mon, ctx, taken=True)


class _Swap(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        mine, yours = user.identity.held_item, target.identity.held_item
        if (not mine and not yours) or (mine and not can_take_item(ctx, user, user)) or (yours and not can_take_item(ctx, target, user)):
            _failed(ctx)
            return
        set_item(ctx, target, mine)
        set_item(ctx, user, yours)
        ctx.log(bt("moves.item_moves.user_switched_items_target", user=user.name))


@register_move("trick")
class TrickMove(_Swap):
    pass


@register_move("switcheroo")
class SwitcherooMove(_Swap):
    pass


@register_move("bestow")
class BestowMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if target.identity.held_item or not can_take_item(ctx, user, user):
            _failed(ctx)
            return
        item = user.identity.held_item
        set_item(ctx, target, item)
        set_item(ctx, user, None)
        ctx.log(bt("moves.item_moves.target_received_item_from", target=target.name, item=item, user=user.name))


class _Stealer(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if user.identity.held_item or user.fainted or ctx.hit_blocked or ctx.hits_on_target <= 0:
            return
        if not can_take_item(ctx, target, user):
            return
        item = target.identity.held_item
        set_item(ctx, user, item)
        set_item(ctx, target, None)
        ctx.log(bt("moves.item_moves.user_stole_target_item", user=user.name, target=target.name, item=item))


@register_move("thief")
class ThiefMove(_Stealer):
    pass


@register_move("covet")
class CovetMove(_Stealer):
    pass


@register_move("fling")
class FlingMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        item = user.identity.held_item
        data = item_move_data(item, "fling", ctx.ruleset.number) if item and user.effective_item() else None
        if not data or not can_take_item(ctx, user, user):
            return bt("common.but_failed")
        ctx.fling = (item, data)
        if ctx.ruleset.number <= 4:
            ctx.fling_defer = True
        else:
            lose_held_item(user, ctx)
        return None

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if ctx.fling_defer:
            lose_held_item(ctx.user, ctx)

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return ctx.fling[1]["bp"]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked or ctx.hits_on_target <= 0 or target.fainted:
            return
        _, data = ctx.fling
        if data.get("status"):
            await inflict_status(ctx, target, { "psn": "poison", "tox": "bad_poison", "brn": "burn", "par": "paralysis", "slp": "sleep", "frz": "freeze" }[data["status"]])
        elif data.get("volatile") == "flinch":
            if not target.acted_this_turn:
                await try_flinch(ctx, target)


@register_move("natural-gift")
class NaturalGiftMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        item = user.identity.held_item
        data = item_move_data(item, "natural_gift", ctx.ruleset.number) if item and user.effective_item() else None
        if not data:
            return bt("common.but_failed")
        ctx.natural_gift = data
        lose_held_item(user, ctx)
        return None

    async def on_modify_type(self, ctx: MoveContext, target: Battler, type_name: str) -> str | None:
        return ctx.natural_gift.get("type")

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return ctx.natural_gift["bp"]


@register_move("corrosive-gas")
class CorrosiveGasMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        item = target.identity.held_item
        if not can_take_item(ctx, target, ctx.user):
            ctx.log(bt("common.but_failed"))
            return
        lose_held_item(target, ctx, taken=True)
        ctx.log(bt("moves.item_moves.user_corroded_item", user=ctx.user.name, target=target.name, item=item))


@register_move("stuff-cheeks")
class StuffCheeksMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        item = ctx.user.identity.held_item
        return None if item and item.endswith("Berry") and ctx.user.effective_ability() != "klutz" else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        lose_held_item(ctx.user, ctx)
        await apply_stat_change(ctx, ctx.user, "def", 2)


@register_move("bug-bite")
@register_move("pluck")
class BugBiteMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        berry = target.identity.held_item or ""
        await super().on_hit(ctx, target)
        if (not ctx.hit_landed or ctx.hit_substitute or target.fainted or ctx.user.fainted or not berry.endswith("Berry")
                or target.identity.held_item != berry or target.effective_ability() == "sticky-hold"):
            return
        target.identity.held_item = None
        ctx.engine.sync_ability_and_item(target)
        await eat_stolen_berry(ctx, ctx.user, berry)
