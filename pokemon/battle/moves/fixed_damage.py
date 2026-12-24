from __future__ import annotations
from typing import TYPE_CHECKING

from ..context import MoveContext
from ..move import Move
from ..move_spec import bypasses_substitute_move
from ..registry import register_move
from ..types import type_effectiveness
from ..volatile import Substitute
from ..volatile_base import EndureActive
from ..text import bt, bt_join

if TYPE_CHECKING:
    from ..battler import Battler


async def _check_type_immunity(ctx: MoveContext, move: Move, target: Battler) -> bool:
    if type_effectiveness(move.spec.type_name, target.effective_types(), ruleset=ctx.ruleset) == 0.0:
        ctx.log(bt("common.doesnt_affect_target", target=target.name))
        ctx.hit_blocked = True
        return True
    immune = await target.consult_first("on_type_immunity", ctx, move.spec.type_name)
    if immune:
        ctx.hit_blocked = True
        return True
    return False


async def apply_fixed_damage(ctx: MoveContext, target: Battler, amount: int) -> None:
    ctx.fixed_damage = True
    amount = max(1, amount)
    sub_ = target.get(Substitute)
    if sub_ is not None and not bypasses_substitute_move(ctx.move.slug, ctx.ruleset.number) and not await ctx.events.first("on_bypass_substitute", ctx):
        taken = min(amount, sub_.hp)
        sub_.hp = max(0, sub_.hp - taken)
        broke = sub_.hp == 0
        ctx.sub_absorbed = ctx.sub_absorbed + 1
        ctx.hit_substitute = True
        if broke:
            target.remove(Substitute, ctx.events)
        ctx.log(bt_join(bt("common.substitute_took_damage_target", target=target.name), bt("common.broke") if broke else ""))
        return
    ctx.hit_substitute = False
    amount = int(await ctx.events.reduce("on_modify_damage_taken", ctx, amount))
    if target.has(EndureActive) and target.vitals.hp > 0 and amount >= target.vitals.hp:
        amount = target.vitals.hp - 1
        ctx.log(bt("common.target_endured_hit", target=target.name))
    pre_hp = target.vitals.hp
    target.vitals.hp = max(0, target.vitals.hp - amount)
    dealt = min(amount, pre_hp)
    ctx.result.total_damage += dealt
    ctx.log(bt("moves.fixed_damage.target_took_amount_damage", target=target.name, amount=amount))
    if dealt > 0:
        target.last_damage_taken = dealt
        target.last_damage_category = ctx.move.category
        target.last_damage_type = None
        target.last_damage_from = ctx.user
        target.last_damage_turn = ctx.engine.turn_number
    if target.fainted and target not in ctx.result.fainted:
        ctx.result.fainted.append(target)
        ctx.log(bt("common.target_fainted", target=target.name))
    await ctx.events.run("on_after_damaged", ctx, dealt)


@register_move("seismic-toss")
class SeismicTossMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, ctx.user.identity.level)


@register_move("night-shade")
class NightShadeMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, ctx.user.identity.level)


def _flat_amount_move(slug: str, amount: int) -> type[Move]:
    @register_move(slug)
    class _FlatAmountMove(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            if await _check_type_immunity(ctx, self, target):
                return
            await apply_fixed_damage(ctx, target, amount)
    _FlatAmountMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _FlatAmountMove


DragonRageMove = _flat_amount_move("dragon-rage", 40)
SonicBoomMove = _flat_amount_move("sonic-boom", 20)


@register_move("super-fang")
class SuperFangMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, max(1, target.vitals.hp // 2))


@register_move("natures-madness")
class NaturesMadnessMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, max(1, target.vitals.hp // 2))


@register_move("endeavor")
class EndeavorMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        if ctx.user.vitals.hp >= target.vitals.hp:
            ctx.log(bt("common.but_failed"))
            return
        await apply_fixed_damage(ctx, target, target.vitals.hp - ctx.user.vitals.hp)


@register_move("final-gambit")
class FinalGambitMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        amount = ctx.user.vitals.hp
        if await _check_type_immunity(ctx, self, target):
            return
        ctx.user.vitals.hp = 0
        ctx.log(bt("common.user_fainted", user=ctx.user.name))
        await apply_fixed_damage(ctx, target, amount)


@register_move("pain-split")
class PainSplitMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        average = max(1, (target.vitals.hp + user.vitals.hp) // 2)
        target.vitals.hp = min(target.vitals.max_hp, average)
        user.vitals.hp = min(user.vitals.max_hp, average)
        ctx.log(bt("moves.fixed_damage.user_shared_pain_target", user=user.name, target=target.name))


@register_move("ruination")
class RuinationMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, max(1, target.vitals.hp // 2))
