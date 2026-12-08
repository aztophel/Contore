from __future__ import annotations

import json

from config import DATA_DIR

from ..ability_util import attacker_breaks_mold, lose_held_item
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..status import inflict_status
from ..volatile import Flinch


def _failed(ctx) -> None:
    ctx.log("But it failed!")


def can_take_item(ctx: MoveContext, holder, taker) -> bool:
    item = holder.identity.held_item
    if not item:
        return False
    if holder is not taker:
        if holder.effective_ability() == "sticky-hold" and item != "Sticky Barb" and not attacker_breaks_mold(ctx):
            return False
        if ctx.ruleset.number == 4 and "multitype" in (holder.effective_ability(), taker.effective_ability()):
            return False
    return True


def set_item(ctx: MoveContext, mon, item: str | None) -> None:
    if item:
        mon.identity.held_item = item
        mon.unburden_active = False
        ctx.engine.sync_ability_and_item(mon)
    else:
        lose_held_item(mon, ctx, taken=True)


class _Swap(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        mine, yours = user.identity.held_item, target.identity.held_item
        if (not mine and not yours) or (mine and not can_take_item(ctx, user, user)) or (yours and not can_take_item(ctx, target, user)):
            _failed(ctx); return
        set_item(ctx, target, mine)
        set_item(ctx, user, yours)
        ctx.log(f"**{user.name}** switched items with its target!")


@register_move("trick")
class TrickMove(_Swap):
    pass


@register_move("switcheroo")
class SwitcherooMove(_Swap):
    pass


@register_move("bestow")
class BestowMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if target.identity.held_item or not can_take_item(ctx, user, user):
            _failed(ctx); return
        item = user.identity.held_item
        set_item(ctx, target, item)
        set_item(ctx, user, None)
        ctx.log(f"**{target.name}** received {item} from **{user.name}**!")


class _Stealer(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if user.identity.held_item or user.fainted or ctx.hit_blocked or ctx.hits_on_target <= 0:
            return
        if not can_take_item(ctx, target, user):
            return
        item = target.identity.held_item
        set_item(ctx, user, item)
        set_item(ctx, target, None)
        ctx.log(f"**{user.name}** stole **{target.name}**'s {item}!")


@register_move("thief")
class ThiefMove(_Stealer):
    pass


@register_move("covet")
class CovetMove(_Stealer):
    pass


_ITEM_MOVE_DATA: dict | None = None


def _item_move_data(gen: int) -> dict:
    global _ITEM_MOVE_DATA
    if _ITEM_MOVE_DATA is None:
        _ITEM_MOVE_DATA = json.loads((DATA_DIR / "item_move_data.json").read_text(encoding="utf-8"))
    return _ITEM_MOVE_DATA[str(max(4, min(9, gen)))]


@register_move("fling")
class FlingMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext):
        user = ctx.user
        item = user.identity.held_item
        data = _item_move_data(ctx.ruleset.number)["fling"].get(item) if item and user.effective_item() else None
        if not data or not can_take_item(ctx, user, user):
            return "But it failed!"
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

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        return ctx.fling[1]["bp"]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked or ctx.hits_on_target <= 0 or target.fainted:
            return
        _, data = ctx.fling
        if data.get("status"):
            await inflict_status(ctx, target, {"psn": "poison", "tox": "bad_poison", "brn": "burn", "par": "paralysis", "slp": "sleep", "frz": "freeze"}[data["status"]])
        elif data.get("volatile") == "flinch":
            if not target.acted_this_turn:
                target.add(Flinch(), ctx.engine.events)


@register_move("natural-gift")
class NaturalGiftMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext):
        user = ctx.user
        item = user.identity.held_item
        data = _item_move_data(ctx.ruleset.number)["natural_gift"].get(item) if item and user.effective_item() else None
        if not data:
            return "But it failed!"
        ctx.natural_gift = data
        lose_held_item(user, ctx)
        return None

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        return ctx.natural_gift.get("type")

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        return ctx.natural_gift["bp"]
