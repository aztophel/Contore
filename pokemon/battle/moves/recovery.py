from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability_util import weather_suppressed
from ..context import MoveContext
from ..fixed import modify_raw
from ..move import Move, SelfMove
from ..registry import register_move
from ..status import inflict_status
from ..text import bt
from ..basic_move import BasicMove
from ..volatile_base import HealBlocked
from config import DATA_DIR
from ..move_spec import REVIVAL_PIVOT
from .misc_status import _failed
import json

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context


def _flat_heal(ctx: Context, max_hp: int, num: int = 1, den: int = 2) -> int:
    if ctx.ruleset.number >= 5:
        return (2 * max_hp * num + den) // (2 * den)
    return max_hp * num // den


def _flat_recovery_move(slug: str, fraction: float = 0.5) -> type[Move]:
    @register_move(slug)
    class _FlatRecoveryMove(Move):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            if ctx.user.fainted or ctx.user.vitals.hp == ctx.user.vitals.max_hp:
                return bt("common.but_failed")
            return None

        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            healed = ctx.user.heal(_flat_heal(ctx, ctx.user.vitals.max_hp))
            ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed) if healed else bt("common.but_failed"))
    _FlatRecoveryMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _FlatRecoveryMove


RecoverMove = _flat_recovery_move("recover")
RoostMove = _flat_recovery_move("roost")
SoftBoiledMove = _flat_recovery_move("soft-boiled")
MilkDrinkMove = _flat_recovery_move("milk-drink")
SlackOffMove = _flat_recovery_move("slack-off")
HealOrderMove = _flat_recovery_move("heal-order")


@register_move("heal-pulse")
class HealPulseMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        max_hp = target.vitals.max_hp
        amount = modify_raw(max_hp, 3072) if ctx.user.effective_ability() == "mega-launcher" else -(-max_hp // 2)
        healed = target.heal(amount)
        ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed) if healed else bt("common.but_failed"))


def _weather_recovery_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _WeatherRecoveryMove(Move):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            if ctx.user.fainted or ctx.user.vitals.hp == ctx.user.vitals.max_hp:
                return bt("common.but_failed")
            return None

        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            weather = None if weather_suppressed(ctx.field) else ctx.field.weather_for(ctx.user)
            max_hp = ctx.user.vitals.max_hp
            if ctx.ruleset.number >= 5:
                amount = modify_raw(max_hp, 2732 if weather in ("sun", "harsh-sun") else 1024 if weather in ("rain", "heavy-rain", "sand", "hail", "snow") else 2048)
            else:
                amount = max_hp * 2 // 3 if weather in ("sun", "harsh-sun") else max_hp // 4 if weather in ("rain", "heavy-rain", "sand", "hail", "snow") else max_hp // 2
            healed = ctx.user.heal(amount)
            ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed) if healed else bt("common.but_failed"))
    _WeatherRecoveryMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _WeatherRecoveryMove


SynthesisMove = _weather_recovery_move("synthesis")
MoonlightMove = _weather_recovery_move("moonlight")
MorningSunMove = _weather_recovery_move("morning-sun")


@register_move("rest")
class RestMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.fainted or user.vitals.status == "sleep" or user.identity.ability_slug == "comatose":
            return bt("common.but_failed")
        if user.vitals.hp == user.vitals.max_hp:
            return bt("common.but_failed")
        if await user.consult_first("on_status_immunity", ctx, "sleep"):
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        user.vitals.status = None
        landed = await inflict_status(ctx, user, "sleep", from_foe=False)
        if not landed:
            if not ctx.result.messages:
                ctx.log(bt("common.but_failed"))
            return
        user.vitals.status_turns = user.vitals.status_turns_start = 2 if ctx.ruleset.mechanics.wake_turn_lost else 3
        user.heal(user.vitals.max_hp)
        ctx.log(bt("moves.recovery.user_went_sleep_became", user=user.name))


def heal_fraction(ctx: MoveContext, battler, num: int, den: int) -> int:
    return battler.heal(max(1, battler.vitals.max_hp * num // den))


@register_move("shore-up")
class ShoreUpMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return bt("common.but_failed") if ctx.user.fainted or ctx.user.vitals.hp == ctx.user.vitals.max_hp else None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        sand = ctx.field.weather == "sand"
        healed = heal_fraction(ctx, ctx.user, 2 if sand else 1, 3 if sand else 2)
        ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed) if healed else bt("common.but_failed"))


@register_move("floral-healing")
class FloralHealingMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.vitals.hp >= target.vitals.max_hp:
            ctx.log(bt("common.but_failed"))
            return
        grassy = ctx.field.get_terrain() == "grassy"
        healed = heal_fraction(ctx, target, 2 if grassy else 1, 3 if grassy else 2)
        ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed))


@register_move("strength-sap")
class StrengthSapMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.stages["atk"] <= -6:
            ctx.log(bt("common.but_failed"))
            return
        amount = await target.stat_async("atk", ctx)
        healed = ctx.user.heal(max(1, amount))
        if healed:
            ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed))
        await super().on_hit(ctx, target)


@register_move("pollen-puff")
class PollenPuffMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target is not ctx.user and target in ctx.field.allies_of(ctx.user):
            if target.vitals.hp >= target.vitals.max_hp:
                ctx.log(bt("common.but_failed"))
                return
            if target.has(HealBlocked):
                ctx.log(bt("engine.user_cant_use_heal_block", user=ctx.user.name, move=ctx.move.spec.display_name))
                return
            healed = heal_fraction(ctx, target, 1, 2)
            ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed))
            return
        await super().on_hit(ctx, target)


PSYCHIC_NOISE_HEAL_BLOCK_TURNS = 2


_HEAL_BLOCK_MOVES: dict[int, frozenset[str]] | None = None


def _heal_block_moves(gen: int) -> frozenset[str]:
    global _HEAL_BLOCK_MOVES
    if _HEAL_BLOCK_MOVES is None:
        raw = json.loads((DATA_DIR / "heal_block_moves.json").read_text(encoding="utf-8"))
        _HEAL_BLOCK_MOVES = { int(g): frozenset(moves) for g, moves in raw.items() }
    return _HEAL_BLOCK_MOVES[max(4, min(9, gen))]


@register_move("heal-block")
class HealBlockMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(HealBlocked):
            _failed(ctx)
            return
        target.add(HealBlocked(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.heal_blocked", target=target.name))


@register_move("psychic-noise")
class PsychicNoiseMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if target.fainted or target.has(HealBlocked) or not ctx.hits_on_target:
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        target.add(HealBlocked(turns=PSYCHIC_NOISE_HEAL_BLOCK_TURNS), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.heal_blocked", target=target.name))


def heal_blocked_move(battler: Battler, slug: str, gen: int) -> bool:
    return battler.has(HealBlocked) and slug in _heal_block_moves(gen)


@register_move("purify")
class PurifyMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not target.vitals.status:
            _failed(ctx)
            return
        target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
        ctx.log(bt("moves.gap_fill.status_cured", target=target.name))
        if not ctx.user.fainted and ctx.user is not target:
            healed = ctx.user.heal((ctx.user.vitals.max_hp + 1) // 2)
            if healed:
                ctx.log(bt("moves.gap_fill.user_healed", user=ctx.user.name, hp=healed))


@register_move("revival-blessing")
class RevivalBlessingMove(SelfMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.side is None or user not in user.side.active or not ctx.engine.revivable(user.side, user):
            _failed(ctx)
            return
        ctx.engine._pending_pivot = { "user": user, "kind": REVIVAL_PIVOT }
