from __future__ import annotations
from typing import TYPE_CHECKING

from random import randint
from dataclasses import dataclass, field
from random import random

from ..basic_move import BasicMove
from ..context import MoveContext
from ..context import MoveContext as _MC
from ..registry import register_move
from ..side_conditions import AuroraVeil, LightScreen, Reflect, Spikes, StealthRock, StickyWeb, ToxicSpikes
from ..volatile import Binding, LeechSeed, ProtectionActive
from ..volatile_base import Volatile
from ..text import bt
from ..move_spec import MoveCategory
from .self_boost import lose_hp

if TYPE_CHECKING:
    from typing import Any

    from ..battler import Battler
    from ..context import BattleContext
    from ..field import Side
    from ..move import Move


def _landed(ctx: MoveContext, target: Battler) -> bool:
    return not ctx.hit_blocked and ctx.hits_on_target >= 0


@register_move("rapid-spin")
class RapidSpinMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked:
            return
        user, events = ctx.user, ctx.engine.events
        if user.fainted or await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        if user.has(LeechSeed):
            user.remove(LeechSeed, events)
            ctx.log(bt("moves.damaging_effects.user_shed_leech_seed", user=user.name))
        side = ctx.battle.field.side_of(user)
        for cond in (Spikes, ToxicSpikes, StealthRock, StickyWeb):
            if side.remove(cond, events) is not None:
                ctx.log(bt("common.name_around_user_side", name=cond.__name__, user=user.name))
        if user.has(Binding):
            user.remove(Binding, events)
            ctx.log(bt("moves.damaging_effects.user_broke_free", user=user.name))


def _screen_breaker(slug: str) -> type[Move]:
    @register_move(slug)
    class _ScreenBreaker(BasicMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            side = ctx.battle.field.side_of(target)
            for cond in (Reflect, LightScreen, AuroraVeil):
                if side.remove(cond, ctx.engine.events) is not None:
                    ctx.log(bt("moves.damaging_effects.user_shattered_name_barrier", user=ctx.user.name, name=cond.__name__))
            await super().on_hit(ctx, target)
    _ScreenBreaker.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _ScreenBreaker


BrickBreakMove = _screen_breaker("brick-break")
PsychicFangsMove = _screen_breaker("psychic-fangs")


@register_move("clear-smog")
class ClearSmogMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked or ctx.hits_on_target <= 0 or target.fainted:
            return
        if any(target.stages.get(k, 0) for k in target.stages):
            for k in list(target.stages):
                target.stages[k] = 0
            ctx.log(bt("moves.damaging_effects.target_stat_changes_were", target=target.name))


@register_move("hyperspace-fury")
class HyperspaceFuryMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if "unbound" not in ctx.user.identity.species_name.lower():
            return bt("common.but_failed")
        return None


@register_move("synchronoise")
class SynchronoiseMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not set(target.effective_types()) & set(ctx.user.effective_types()):
            ctx.log(bt("common.doesnt_affect_target_2", target=target.name))
            ctx.hit_blocked = True
            return
        await super().on_hit(ctx, target)




def _departed_source(ctx: BattleContext, entry: dict[str, Any], source: Battler) -> Battler:
    """The Pokémon that used Future Sight/Doom Desire may have switched out (it then has no side). Showdown still
    resolves the hit using the user's recorded stats, so give it back its side for the duration of the calculation."""
    side = entry.get("source_side")
    if side is not None and source.side is None:
        source.side = side
    return source


@dataclass
class FutureMoveTracker(Volatile):
    slug: str = "futuremove"
    pending: dict[int, dict[str, Any]] = field(default_factory=dict)
    residual_order = (3, 0)
    residual_order_gen4 = (10, 11)

    def __post_init__(self) -> None:
        if self.pending is None:
            self.pending = {}

    async def on_end_turn(self, ctx: BattleContext, owner: Side) -> None:  # type: ignore[override]  # lives on a Side, not a Battler
        for slot in list(self.pending):
            entry = self.pending[slot]
            entry["turns"] -= 1
            if entry["turns"] > 0:
                continue
            del self.pending[slot]
            target = owner.active[slot] if slot < len(owner.active) else None
            source = entry["source"]
            if target is None or target.fainted or target is source:
                continue
            if source.side is None:  # the user has left the field; the hit still lands, credited to its old slot
                source = _departed_source(ctx, entry, source)
            ctx.log(bt("moves.damaging_effects.target_took_future_attack", target=target.name, attack=entry['display']))
            move = ctx.engine.moves.get(entry["slug"])
            mctx = _MC(battle=ctx, move=move, user=source)
            mctx.future_hit = True
            mctx.user_self_ko = source.fainted
            await ctx.engine._resolve_move(mctx, move, source, entry["slug"], [target])


def _delayed_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _Delayed(BasicMove):
        def never_crits(self, ctx: MoveContext) -> bool:
            return ctx.ruleset.number <= 4

        async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
            return "???" if ctx.ruleset.number <= 4 and ctx.future_hit else None

        async def on_try_use(self, ctx: MoveContext) -> str | None:
            if ctx.future_hit:
                return None
            targets = await self.get_targets(ctx)
            if not targets:
                return bt("common.but_failed")
            target = targets[0]
            side = ctx.battle.field.side_of(target)
            slot = side.active.index(target)
            tracker = side.get(FutureMoveTracker)
            if tracker is None:
                tracker = FutureMoveTracker()
                side.add(tracker, ctx.engine.events)
            if slot in tracker.pending:
                return bt("common.but_failed")
            tracker.pending[slot] = {"slug": slug, "source": ctx.user, "source_side": ctx.user.side, "turns": 3, "display": self.spec.display_name}
            ctx.user.last_move_slug = slug
            return bt("moves.damaging_effects.user_foresaw_attack", user=ctx.user.name)
    _Delayed.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _Delayed


FutureSightMove = _delayed_move("future-sight")
DoomDesireMove = _delayed_move("doom-desire")




@register_move("magnitude")
class MagnitudeMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if ctx.magnitude_power is None:
            i = randint(0, 99)
            level, power = next((m, p) for lim, m, p in ((5, 4, 10), (15, 5, 30), (35, 6, 50), (65, 7, 70), (85, 8, 90), (95, 9, 110), (100, 10, 150)) if i < lim)
            ctx.magnitude_power = power
            ctx.log(bt("moves.damaging_effects.magnitude_level", level=level))
        return ctx.magnitude_power


@register_move("present")
class PresentMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        r = randint(0, 9)
        if r < 2:
            ctx.hit_blocked = True
            amount = (2 * target.vitals.max_hp + 4) // 8 if ctx.ruleset.number >= 5 else target.vitals.max_hp // 4
            healed = target.heal(amount)
            ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed) if healed else bt("common.but_failed"))
            return
        ctx.present_power = 40 if r < 6 else 80 if r < 9 else 120
        await super().on_hit(ctx, target)

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return ctx.present_power


@register_move("beat-up")
class BeatUpMove(BasicMove):
    def _allies(self, ctx: MoveContext) -> list:
        if ctx.beat_up_allies is None:
            side = ctx.battle.field.side_of(ctx.user)
            party = [b for b in list(side.active) + list(side.bench) if b is not None]
            user_counts = ctx.ruleset.number >= 5
            ctx.beat_up_allies = [b for b in party if (user_counts and b is ctx.user) or (not b.fainted and not b.vitals.status)]
        return ctx.beat_up_allies

    def _hit_ally(self, ctx: MoveContext) -> Battler:
        allies = self._allies(ctx)
        return allies[min(ctx.current_hit_index, len(allies) - 1)]

    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return len(self._allies(ctx))

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if ctx.ruleset.number <= 4:
            return 10
        stats = self._hit_ally(ctx).identity.base_stats
        return 5 + stats.get("attack", stats.get("atk", 50)) // 10

    async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
        return "???" if ctx.ruleset.number <= 4 else None

    async def on_modify_stats(self, ctx: MoveContext, target: Battler, atk: int, dfe: int) -> tuple[int, int] | None:
        if ctx.ruleset.number > 4:
            return None
        mine, theirs = self._hit_ally(ctx).identity.base_stats, target.identity.base_stats
        return (mine.get("attack", mine.get("atk", 50)), theirs.get("defense", theirs.get("def", 50)))


@register_move("feint")
class FeintMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if ctx.ruleset.number <= 4:
            targets = await self.get_targets(ctx)
            if not any(t.has(ProtectionActive) for t in targets):
                return bt("common.but_failed")
        return None


async def _consecutive_hits(ctx: MoveContext, spec, limit: int) -> int:
    if ctx.user.effective_ability() == "skill-link" or spec.always_hits or not spec.accuracy:
        return limit
    hits = 1
    while hits < limit and random.randint(1, 100) <= spec.accuracy:
        hits += 1
    return hits


@register_move("triple-axel")
class TripleAxelMove(BasicMove):
    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return await _consecutive_hits(ctx, self.spec, 3)


@register_move("population-bomb")
class PopulationBombMove(BasicMove):
    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return await _consecutive_hits(ctx, self.spec, 10)


@register_move("photon-geyser")
class PhotonGeyserMove(BasicMove):
    ignores_ability = True

    async def on_modify_category(self, ctx: MoveContext, target, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL


@register_move("shell-side-arm")
class ShellSideArmMove(BasicMove):
    async def on_modify_category(self, ctx: MoveContext, target, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        dfe, spd = await target.stat_async("def", ctx), await target.stat_async("spd", ctx)
        return MoveCategory.PHYSICAL if atk * max(1, spd) > spa * max(1, dfe) else MoveCategory.SPECIAL


@register_move("sparkling-aria")
class SparklingAriaMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_landed and not target.fainted and target.vitals.status == "burn":
            target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
            ctx.log(bt("moves.damaging_effects.target_burn_healed", target=target.name))


@register_move("steel-beam")
class SteelBeamMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        user = ctx.user
        if user.fainted or user.effective_ability() == "magic-guard":
            return
        lose_hp(ctx, user, (user.vitals.max_hp + 1) // 2, "moves.damaging_effects.hurt_by_recoil")
        if user.fainted:
            ctx.log(bt("common.target_fainted", target=user.name))


@register_move("mortal-spin")
class MortalSpinMove(RapidSpinMove):
    pass


def _type_burner(slug: str, burned_type: str):
    @register_move(slug)
    class _TypeBurner(BasicMove):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            return None if burned_type in ctx.user.effective_types() else bt("common.but_failed")

        async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
            await super().on_after_move(ctx, connected)
            user = ctx.user
            if not connected or user.fainted or user.terastallized or burned_type not in user.effective_types():
                return
            user.type_override = ["???" if t == burned_type else t for t in user.effective_types()]
            ctx.log(bt("moves.damaging_effects.user_burned_out", user=user.name, type=burned_type))
    _TypeBurner.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TypeBurner


BurnUpMove = _type_burner("burn-up", "Fire")
DoubleShockMove = _type_burner("double-shock", "Electric")
