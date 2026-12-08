from __future__ import annotations

import random as _random
from dataclasses import dataclass

from ..basic_move import BasicMove
from ..context import MoveContext
from ..context import MoveContext as _MC
from ..registry import register_move
from ..side_conditions import AuroraVeil, LightScreen, Reflect, Spikes, StealthRock, StickyWeb, ToxicSpikes
from ..volatile import Binding, LeechSeed, ProtectionActive
from ..volatile_base import Volatile


def _landed(ctx: MoveContext, target) -> bool:
    return not ctx.hit_blocked and ctx.hits_on_target >= 0


@register_move("rapid-spin")
class RapidSpinMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked:
            return
        user, events = ctx.user, ctx.engine.events
        if user.fainted or await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        if user.has(LeechSeed):
            user.remove(LeechSeed, events)
            ctx.log(f"**{user.name}** shed Leech Seed!")
        side = ctx.battle.field.side_of(user)
        for cond in (Spikes, ToxicSpikes, StealthRock, StickyWeb):
            if side.remove(cond, events) is not None:
                ctx.log(f"The {cond.__name__} around **{user.name}**'s side were blown away!")
        if user.has(Binding):
            user.remove(Binding, events)
            ctx.log(f"**{user.name}** broke free!")


def _screen_breaker(slug: str):
    @register_move(slug)
    class _ScreenBreaker(BasicMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            side = ctx.battle.field.side_of(target)
            for cond in (Reflect, LightScreen, AuroraVeil):
                if side.remove(cond, ctx.engine.events) is not None:
                    ctx.log(f"**{ctx.user.name}** shattered the {cond.__name__} barrier!")
            await super().on_hit(ctx, target)
    _ScreenBreaker.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _ScreenBreaker


BrickBreakMove = _screen_breaker("brick-break")
PsychicFangsMove = _screen_breaker("psychic-fangs")


@register_move("clear-smog")
class ClearSmogMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked or ctx.hits_on_target <= 0 or target.fainted:
            return
        if any(target.stages.get(k, 0) for k in target.stages):
            for k in list(target.stages):
                target.stages[k] = 0
            ctx.log(f"**{target.name}**'s stat changes were removed!")


@register_move("hyperspace-fury")
class HyperspaceFuryMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext):
        if "unbound" not in ctx.user.identity.species_name.lower():
            return "But it failed!"
        return None


@register_move("synchronoise")
class SynchronoiseMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if not set(target.effective_types()) & set(ctx.user.effective_types()):
            ctx.log(f"It doesn't affect **{target.name}**...")
            ctx.hit_blocked = True
            return
        await super().on_hit(ctx, target)




@dataclass
class FutureMoveTracker(Volatile):
    slug: str = "futuremove"
    pending: dict = None
    residual_order = (3, 0)
    residual_order_gen4 = (10, 11)

    def __post_init__(self):
        if self.pending is None:
            self.pending = {}

    async def on_end_turn(self, ctx, owner) -> None:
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
            ctx.log(f"**{target.name}** took the {entry['display']} attack!")
            move = ctx.engine.moves.get(entry["slug"])
            mctx = _MC(battle=ctx, move=move, user=source)
            mctx.future_hit = True
            mctx.user_self_ko = source.fainted
            await ctx.engine._resolve_move(mctx, move, source, entry["slug"], [target])


def _delayed_move(slug: str):
    @register_move(slug)
    class _Delayed(BasicMove):
        def never_crits(self, ctx: MoveContext) -> bool:
            return ctx.ruleset.number <= 4

        async def on_modify_type(self, ctx: MoveContext, target, current_type: str) -> str | None:
            return "???" if ctx.ruleset.number <= 4 and ctx.future_hit else None

        async def on_try_use(self, ctx: MoveContext):
            if ctx.future_hit:
                return None
            targets = await self.get_targets(ctx)
            if not targets:
                return "But it failed!"
            target = targets[0]
            side = ctx.battle.field.side_of(target)
            slot = side.active.index(target)
            tracker = side.get(FutureMoveTracker)
            if tracker is None:
                tracker = FutureMoveTracker()
                side.add(tracker, ctx.engine.events)
            if slot in tracker.pending:
                return "But it failed!"
            tracker.pending[slot] = {"slug": slug, "source": ctx.user, "turns": 3, "display": self.spec.display_name}
            ctx.user.last_move_slug = slug
            return f"**{ctx.user.name}** foresaw an attack!"
    _Delayed.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _Delayed


FutureSightMove = _delayed_move("future-sight")
DoomDesireMove = _delayed_move("doom-desire")




@register_move("magnitude")
class MagnitudeMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        if ctx.magnitude_power is None:
            i = _random.randint(0, 99)
            level, power = next((m, p) for lim, m, p in ((5, 4, 10), (15, 5, 30), (35, 6, 50), (65, 7, 70), (85, 8, 90), (95, 9, 110), (100, 10, 150)) if i < lim)
            ctx.magnitude_power = power
            ctx.log(f"Magnitude **{level}**!")
        return ctx.magnitude_power


@register_move("present")
class PresentMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        r = _random.randint(0, 9)
        if r < 2:
            ctx.hit_blocked = True
            amount = (2 * target.vitals.max_hp + 4) // 8 if ctx.ruleset.number >= 5 else target.vitals.max_hp // 4
            healed = target.heal(amount)
            ctx.log(f"**{target.name}** had its HP restored! (+**{healed:,}** HP)" if healed else "But it failed!")
            return
        ctx.present_power = 40 if r < 6 else 80 if r < 9 else 120
        await super().on_hit(ctx, target)

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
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

    def _hit_ally(self, ctx: MoveContext):
        allies = self._allies(ctx)
        return allies[min(ctx.current_hit_index, len(allies) - 1)]

    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return len(self._allies(ctx))

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        if ctx.ruleset.number <= 4:
            return 10
        stats = self._hit_ally(ctx).identity.base_stats
        return 5 + stats.get("attack", stats.get("atk", 50)) // 10

    async def on_modify_type(self, ctx: MoveContext, target, current_type: str) -> str | None:
        return "???" if ctx.ruleset.number <= 4 else None

    async def on_modify_stats(self, ctx: MoveContext, target, atk: int, dfe: int):
        if ctx.ruleset.number > 4:
            return None
        mine, theirs = self._hit_ally(ctx).identity.base_stats, target.identity.base_stats
        return (mine.get("attack", mine.get("atk", 50)), theirs.get("defense", theirs.get("def", 50)))


@register_move("feint")
class FeintMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext):
        if ctx.ruleset.number <= 4:
            targets = await self.get_targets(ctx)
            if not any(t.has(ProtectionActive) for t in targets):
                return "But it failed!"
        return None
