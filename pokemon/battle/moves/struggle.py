from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..volatile import Substitute
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


def struggle_recoil(gen: int, max_hp: int, damage_dealt: int) -> int:
    if gen >= 5:
        return max(1, (max_hp + 2) // 4)
    if gen == 4:
        return max(1, max_hp // 4)
    if damage_dealt <= 0:
        return 0
    return max(1, damage_dealt // (2 if gen == 1 else 4))


@register_move("struggle")
class StruggleMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if ctx.source_effect is None:
            ctx.engine.log.append(bt("moves.struggle.user_has_no_moves", user=ctx.user.name))
        return await super().on_try_use(ctx)

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        sub = target.get(Substitute)
        sub_hp = sub.hp if sub is not None else 0
        await super().on_hit(ctx, target)
        after = target.get(Substitute)
        ctx.__dict__["struggle_sub_damage"] = ctx.__dict__.get("struggle_sub_damage", 0) + max(
            0, sub_hp - (after.hp if after is not None else 0))

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        user = ctx.user
        if not connected or ctx.result.failed or user.fainted:
            return
        dealt = ctx.result.total_damage + ctx.__dict__.pop("struggle_sub_damage", 0)
        recoil = struggle_recoil(ctx.ruleset.number, base_max_hp(user), dealt)
        if recoil <= 0:
            return
        user.vitals.hp = max(0, user.vitals.hp - recoil)
        ctx.log(bt("common.user_hurt_recoil_recoil", user=user.name, recoil=recoil))
        if user.fainted:
            ctx.log(bt("common.user_fainted", user=user.name))


def base_max_hp(battler: Battler) -> int:
    return getattr(battler, "undynamaxed_max_hp", None) or battler.vitals.max_hp
