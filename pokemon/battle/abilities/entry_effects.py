from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice

from ..ability import Ability
from ..ability_util import ABILITY_CANT_BE_GIVEN, set_ability
from ..registry import register_ability
from ..volatile import Substitute, transform_into

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext

_STAT_EMOJI = { "atk": "⚔", "spa": "✨" }

_ANTI_INTIMIDATE = frozenset({
    "clear-body", "white-smoke", "hyper-cutter", "full-metal-body"
})
_ANTI_INTIMIDATE_GEN8 = frozenset({"inner-focus", "oblivious", "own-tempo", "scrappy"})


@register_ability("intimidate")
class Intimidate(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        foes = [b for b in ctx.field.all_battlers() if ctx.field.side_of(b) is not ctx.field.side_of(owner)]
        if not foes:
            return
        ctx.log(f"{owner.name}'s Intimidate lowered the opposing side's Attack!")    # announce first, then the per-target results
        for foe in foes:
            foe_ab = foe.identity.ability_slug
            if foe_ab in _ANTI_INTIMIDATE or (ctx.ruleset.number >= 8 and foe_ab in _ANTI_INTIMIDATE_GEN8):
                continue
            if foe_ab == "flower-veil" and "Grass" in foe.identity.types:
                ctx.log(f"Flower Veil protected **{foe.name}** from Intimidate!")
                continue
            msg = await foe.clamp_stage(ctx, "atk", -1, from_foe=True)
            if msg:
                ctx.log(msg)


@register_ability("download")
class Download(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner_side = ctx.field.side_of(owner)
        foes = [b for b in ctx.field.all_battlers()
                if ctx.field.side_of(b) is not owner_side and not b.fainted and not b.has(Substitute)]
        total_def = sum(f.stat_unmodified("def") for f in foes)
        total_spd = sum(f.stat_unmodified("spd") for f in foes)
        if total_def and total_def >= total_spd:
            stat, label = "spa", "Sp. Atk"
        elif total_spd:
            stat, label = "atk", "Attack"
        else:
            return
        msg = await owner.clamp_stage(ctx, stat, 1)
        ctx.log(msg if msg else f"{owner.name}'s Download raised {label}!")


@register_ability("trace")
class Trace(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        foes = [b for b in ctx.field.all_battlers() if ctx.field.side_of(b) is not ctx.field.side_of(owner)]
        traceable = [f for f in foes if f.identity.ability_slug not in (ABILITY_CANT_BE_GIVEN | {"trace"})]
        if not traceable:
            return
        target = choice(traceable)
        traced_slug = target.identity.ability_slug
        set_ability(ctx, owner, traced_slug)
        ctx.log(f"{owner.name} traced {target.name}'s ability!")


@register_ability("imposter")
class Imposter(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        side = ctx.field.side_of(owner)
        opposite_side = ctx.field.other_side(side)
        my_slot = side.active.index(owner)
        across = len(opposite_side.active) - 1 - my_slot
        if across < 0:
            return
        target = opposite_side.active[across]
        if target is None or target.fainted:
            return
        await transform_into(ctx, owner, target)


@register_ability("frisk")
class Frisk(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        foes = [b for b in ctx.field.all_battlers() if ctx.field.side_of(b) is not ctx.field.side_of(owner)]
        for foe in foes:
            item = foe.identity.held_item
            if item:
                ctx.log(f"{owner.name}'s Frisk revealed that **{foe.name}** holds a **{item}**!")


@register_ability("forewarn")
class Forewarn(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        registry = ctx.engine.moves
        foes = [b for b in ctx.field.all_battlers() if ctx.field.side_of(b) is not ctx.field.side_of(owner)]
        best_slug, best_power, best_foe = None, 0, None
        for foe in foes:
            for slot in foe.moves.slots:
                spec = registry.spec(slot.move_slug)
                power = spec.base_power or (150 if spec.is_ohko else 0)
                if power > best_power:
                    best_slug, best_power, best_foe = slot.move_slug, power, foe
        if best_slug:
            move = registry.get(best_slug)
            ctx.log(f"{owner.name}'s Forewarn revealed **{best_foe.name}**'s **{move.spec.display_name}**!")
