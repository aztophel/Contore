from __future__ import annotations
from typing import TYPE_CHECKING

from random import random

from ..items import HeldItem, register_item
from .end_of_turn import _consume, pinch_limit
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import MoveContext


@register_item("Custap Berry")
class CustapBerry(HeldItem):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is not ctx.user or owner.fainted or priority > 0:
            return None
        if owner.vitals.hp > pinch_limit(ctx, owner):
            return None

        _consume(owner, ctx)
        ctx.log(bt("held_items.priority.owner_used_custap_berry", owner=owner.name))
        return 0.1


@register_item("Quick Claw")
class QuickClaw(HeldItem):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is not ctx.user or owner.fainted or priority > 0:
            return None
        if random() >= 0.2:
            return None
        ctx.log(bt("held_items.priority.owner_quick_claw_activated", owner=owner.name))
        return 0.1


class _MovesLast(HeldItem):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is not ctx.user or owner.fainted:
            return None
        return -0.1


@register_item("Lagging Tail")
class LaggingTail(_MovesLast):
    pass


@register_item("Full Incense")
class FullIncense(_MovesLast):
    pass
