from __future__ import annotations

import random

from .battler import Battler
from .confusion import apply_confusion
from .context import MoveContext
from .damage import calculate_and_apply_damage
from .move import Move
from .move_spec import MoveCategory, StatChange, _self_boost_moves
from .stats import apply_stat_change
from .status import inflict_status
from .volatile import FocusPunchCharge, try_flinch


class BasicMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if self.category is not MoveCategory.STATUS:
            hits_before = ctx.result.hits
            ctx.sub_absorbed = 0
            await calculate_and_apply_damage(ctx, self, target)
            ctx.hits_landed = max(1, ctx.result.hits - hits_before)
            ctx.hits_on_target = max(0, ctx.hits_landed - ctx.sub_absorbed)
        if ctx.hit_blocked:
            return
        landed = ctx.hits_landed
        for i in range(1 if self.spec.slug in _self_boost_moves() else landed):
            await self._apply_stat_changes(ctx, target, on_body=i < ctx.hits_on_target, hit_index=i)

    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        spec = self.spec
        if not spec.ailment and not spec.flinch_chance and self.category is MoveCategory.STATUS:
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        for _ in range(ctx.hits_on_target):
            if spec.ailment and spec.ailment_chance:
                chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, spec.ailment_chance)
                if random.randint(1, 100) <= chance:
                    if spec.ailment == "confusion":
                        await apply_confusion(ctx, target, announce_failure=False)
                    else:
                        await inflict_status(ctx, target, spec.ailment)
            if spec.flinch_chance or self.category is not MoveCategory.STATUS:
                chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, spec.flinch_chance)
                if chance and random.randint(1, 100) <= chance:
                    if not target.has(FocusPunchCharge):
                        await try_flinch(ctx, target)

    def _stat_changes(self, ctx: MoveContext) -> tuple[StatChange, ...]:
        changes = self.spec.stat_changes
        if not ctx.ruleset.mechanics.unified_special:
            return changes
        seen: set[int] = set()
        kept: list[StatChange] = []
        for sc in changes:
            if sc.stat in ("special-attack", "special-defense", "spa", "spd"):
                if sc.change in seen:
                    continue
                seen.add(sc.change)
            kept.append(sc)
        return tuple(kept)

    async def _apply_stat_changes(self, ctx: MoveContext, target: Battler, on_body: bool = True, hit_index: int = 0) -> None:
        spec = self.spec
        if not spec.stat_changes:
            return
        stat_changes = self._stat_changes(ctx)
        if spec.slug in _self_boost_moves():
            for sc in stat_changes:
                await apply_stat_change(ctx, ctx.user, sc.stat, sc.change)
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        if spec.stat_chance and self.category is not MoveCategory.STATUS:
            ctx.secondary_on_user = self.category is not MoveCategory.STATUS and all(sc.change > 0 for sc in stat_changes)
            chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, spec.stat_chance)
            ctx.secondary_on_user = False
            if random.randint(1, 100) > chance:
                return
        for sc in stat_changes:
            recipient = ctx.user if sc.change > 0 and self.category is not MoveCategory.STATUS else target
            if recipient is target and not on_body:
                continue
            if recipient is ctx.user and self.category is not MoveCategory.STATUS:
                done = ctx.__dict__.setdefault("_self_boosts_done", set())
                if ctx.ruleset.number >= 7 and (sc.stat, sc.change, hit_index) in done:
                    continue
                done.add((sc.stat, sc.change, hit_index))
            await apply_stat_change(ctx, recipient, sc.stat, sc.change)
