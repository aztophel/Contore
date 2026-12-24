from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice

from ..ability import Ability
from ..ability_util import ABILITY_CANT_BE_GIVEN, set_ability, boost_stat
from ..registry import register_ability
from ..volatile import Substitute, transform_into
from ..text import bt, stat_name
from ..side_conditions import AuroraVeil, LightScreen, Reflect

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..battler import Battler
    from ..context import BattleContext, MoveContext
    from ..field import Side

_STAT_EMOJI = { "atk": "⚔", "spa": "✨" }

_ANTI_INTIMIDATE = frozenset({
    "clear-body", "white-smoke", "hyper-cutter", "full-metal-body"
})
_ANTI_INTIMIDATE_GEN8 = frozenset({ "inner-focus", "oblivious", "own-tempo", "scrappy" })


@register_ability("intimidate")
class Intimidate(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        foes = [b for b in ctx.field.all_battlers() if ctx.field.side_of(b) is not ctx.field.side_of(owner)]
        if not foes:
            return
        ctx.log(bt("abilities.entry_effects.owner_intimidate_lowered_opposing", owner=owner.name))
        for foe in foes:
            foe_ab = foe.identity.ability_slug
            if foe_ab == "guard-dog":
                msg = await foe.clamp_stage(ctx, "atk", 1)
                if msg:
                    ctx.log(msg)
                continue
            if foe_ab in _ANTI_INTIMIDATE or (ctx.ruleset.number >= 8 and foe_ab in _ANTI_INTIMIDATE_GEN8):
                continue
            if foe_ab == "flower-veil" and "Grass" in foe.identity.types:
                ctx.log(bt("abilities.entry_effects.flower_veil_protected_foe", foe=foe.name))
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
            stat = "spa"
        elif total_spd:
            stat = "atk"
        else:
            return
        msg = await owner.clamp_stage(ctx, stat, 1)
        ctx.log(msg if msg else bt("abilities.entry_effects.owner_download_raised_label", owner=owner.name, label=stat_name(stat)))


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
        ctx.log(bt("abilities.entry_effects.owner_traced_target_ability", owner=owner.name, target=target.name))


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
                ctx.log(bt("abilities.entry_effects.owner_frisk_revealed_that", owner=owner.name, foe=foe.name, item=item))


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
        if best_slug and best_foe is not None:
            move = registry.get(best_slug)
            ctx.log(bt("abilities.entry_effects.owner_forewarn_revealed_best", owner=owner.name, best_foe=best_foe.name, move=move.spec.display_name))


def party_order(side: Side) -> list[Battler]:
    return [b for b in side.active if b is not None] + list(side.bench)


def break_illusion(log: Callable[[str], None], owner: Battler) -> None:
    if owner.illusion is None:
        return
    owner.illusion = None
    log(bt("common.owner_illusion_wore_off", owner=owner.name))


@register_ability("illusion")
class Illusion(Ability):
    async def on_before_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner.illusion = None
        side = owner.side
        if side is None:
            return
        party = party_order(side)
        if owner not in party:
            return
        for candidate in reversed(party[party.index(owner) + 1:]):
            if not candidate.fainted:
                owner.illusion = candidate
                break

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner.illusion is not None and owner in ctx.targets and (damage > 0 or owner.fainted):
            break_illusion(ctx.log, owner)

    async def on_faint(self, ctx: BattleContext, owner: Battler) -> None:
        owner.illusion = None


def _once_per_battle(slug: str, stat: str, amount: int):
    @register_ability(slug)
    class _OnceBoost(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            if slug in owner.used_once_abilities:
                return
            owner.used_once_abilities.add(slug)
            await boost_stat(ctx, owner, stat, amount)
    return _OnceBoost


_once_per_battle("intrepid-sword", "atk", 1)
_once_per_battle("dauntless-shield", "def", 1)


@register_ability("screen-cleaner")
class ScreenCleaner(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        removed = False
        for side in (ctx.field.side_a, ctx.field.side_b):
            for kind in (Reflect, LightScreen, AuroraVeil):
                if side.get(kind) is not None:
                    side.remove(kind, ctx.engine.events)
                    removed = True
        if removed:
            ctx.log(bt("abilities.gap_fill.screen_cleaner", owner=owner.name))


@register_ability("supersweet-syrup")
class SupersweetSyrup(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if "supersweet-syrup" in owner.used_once_abilities:
            return
        owner.used_once_abilities.add("supersweet-syrup")
        for foe in ctx.field.other_side(ctx.field.side_of(owner)).active:
            if foe is not None and not foe.fainted:
                await boost_stat(ctx, foe, "eva", -1, from_foe=True)


@register_ability("anticipation")
class Anticipation(Ability):
    pass


@register_ability("special-order")
class SpecialOrder(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        await boost_stat(ctx, owner, "spa", 1)
