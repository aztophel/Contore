from __future__ import annotations

import random

from ..battler import Battler
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import ProtectionActive
from ..volatile_base import EndureActive
from ..text import bt


def stall_failure(ctx: MoveContext) -> str | None:
    user = ctx.user
    if not ctx.engine.others_will_act():
        user.protect_consecutive_uses = 0
        return bt("common.but_failed")
    n = user.protect_consecutive_uses
    if n > 0 and random.random() >= 1.0 / min(3 ** n, 729):
        user.protect_consecutive_uses = 0
        return bt("common.but_failed")
    return None


def _protect_move(slug: str, kind: str):
    @register_move(slug)
    class _ProtectMove(Move):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            return stall_failure(ctx)

        async def get_targets(self, ctx: MoveContext) -> list[Battler]:
            return [ctx.user]

        async def on_hit(self, ctx: MoveContext, target) -> None:
            user = ctx.user
            user.protect_consecutive_uses = user.protect_consecutive_uses + 1
            user.add(ProtectionActive(kind=kind), ctx.battle.engine.events)
    _ProtectMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ProtectMove


ProtectMove = _protect_move("protect", "protect")
DetectMove = _protect_move("detect", "protect")
SpikyShieldMove = _protect_move("spiky-shield", "spiky_shield")
KingsShieldMove = _protect_move("kings-shield", "king_shield")
BanefulBunkerMove = _protect_move("baneful-bunker", "baneful_bunker")


def _side_protect_move(slug: str, kind: str, message: str):
    @register_move(slug)
    class _SideProtectMove(Move):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            return stall_failure(ctx)

        async def get_targets(self, ctx: MoveContext) -> list[Battler]:
            return [ctx.user]

        async def on_hit(self, ctx: MoveContext, target) -> None:
            user = ctx.user
            user.protect_consecutive_uses = user.protect_consecutive_uses + 1
            ctx.user_side.add(ProtectionActive(kind=kind), ctx.battle.engine.events)
            ctx.log(message)
    _SideProtectMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _SideProtectMove


WideGuardMove = _side_protect_move("wide-guard", "wide_guard", "Wide Guard protected the team!")
QuickGuardMove = _side_protect_move("quick-guard", "quick_guard", "Quick Guard protected the team!")
CraftyShieldMove = _side_protect_move("crafty-shield", "crafty_shield", "Crafty Shield protected the team!")
MatBlockMove = _side_protect_move("mat-block", "mat_block", "**{name}** intends to flip up a mat and block incoming attacks!")


@register_move("endure")
class EndureMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return stall_failure(ctx)

    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        user.protect_consecutive_uses += 1
        user.add(EndureActive(), ctx.events)
