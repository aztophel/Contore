from __future__ import annotations
from typing import TYPE_CHECKING

from ..abilities.trapping_and_field import SELF_DESTRUCT_MOVES
from ..ability_util import attacker_breaks_mold
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..stats import apply_stat_change
from ..text import bt
from .self_boost import lose_hp

if TYPE_CHECKING:
    from ..battler import Battler


def _faint_user(ctx: MoveContext) -> None:
    if ctx.user.fainted:
        return
    ctx.user.vitals.hp = 0
    ctx.log(bt("common.user_fainted", user=ctx.user.name))


def damp_blocker(ctx: MoveContext) -> Battler | None:
    if ctx.move.slug not in SELF_DESTRUCT_MOVES or attacker_breaks_mold(ctx):
        return None
    for b in ctx.battle.field.all_battlers():
        if not b.fainted and b.effective_ability() == "damp":
            return b
    return None


class SelfDestructMove(Move):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        if connected and not ctx.result.failed:
            _faint_user(ctx)


class AlwaysSelfDestructMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        holder = damp_blocker(ctx)
        if holder is not None:
            return (bt("moves.self_faint.holder_damp_prevents_user", holder=holder.name, user=ctx.user.name, name=self.spec.display_name))
        return None

    async def on_move_start(self, ctx: MoveContext) -> None:
        if ctx.targets or ctx.ruleset.number != 4:
            ctx.user.vitals.hp = 0
            ctx.user_self_ko = True

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        if ctx.user_self_ko:
            ctx.log(bt("common.user_fainted", user=ctx.user.name))


@register_move("explosion")
class ExplosionMove(AlwaysSelfDestructMove):
    pass


@register_move("self-destruct")
class SelfDestructAttack(AlwaysSelfDestructMove):
    pass


@register_move("memento")
class MementoMove(SelfDestructMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        before = dict(target.stages)
        await apply_stat_change(ctx, target, "atk", -2)
        await apply_stat_change(ctx, target, "spa", -2)
        if dict(target.stages) == before:
            ctx.result.failed = True


class _WishMove(SelfDestructMove):
    condition: str = ""

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        side = ctx.user.require_side()
        if not side.alive_bench():
            return bt("common.but_failed")
        if side.slot_conditions.get(side.active.index(ctx.user)) == self.condition:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        side = ctx.user.require_side()
        side.slot_conditions[side.active.index(ctx.user)] = self.condition


@register_move("healing-wish")
class HealingWishMove(_WishMove):
    condition = "healing-wish"


@register_move("lunar-dance")
class LunarDanceMove(_WishMove):
    condition = "lunar-dance"


@register_move("misty-explosion")
class MistyExplosionMove(AlwaysSelfDestructMove):
    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        if ctx.field.get_terrain() == "misty" and ctx.user.is_grounded(field=ctx.field):
            return (self.spec.base_power or 100) * 3 // 2
        return None


def _blow_up_half_hp(slug: str):
    @register_move(slug)
    class _HalfHpRecoil(BasicMove):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            holder = damp_blocker(ctx)
            if holder is not None:
                return bt("moves.self_faint.holder_damp_prevents_user", holder=holder.name, user=ctx.user.name, name=self.spec.display_name)
            return None

        async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
            await super().on_after_move(ctx, connected)
            user = ctx.user
            if user.fainted or user.effective_ability() == "magic-guard":
                return
            lose_hp(ctx, user, (user.vitals.max_hp + 1) // 2, "moves.later_gen.hurt_by_recoil")
            if user.fainted:
                ctx.log(bt("common.target_fainted", target=user.name))
    _HalfHpRecoil.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _HalfHpRecoil


for _slug in ("mind-blown", "chloroblast"):
    _blow_up_half_hp(_slug)
