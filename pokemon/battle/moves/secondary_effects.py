from __future__ import annotations

import random

from ..ability_util import lose_held_item
from ..basic_move import BasicMove
from ..confusion import apply_confusion
from ..context import MoveContext
from ..registry import register_move
from ..stats import apply_stat_change
from ..status import inflict_status
from ..text import bt
from ..types import type_effectiveness
from ..battler import Battler, Boosts
from .ability_moves import suppress_ability

_STATS = ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion")


async def _secondary_allowed(ctx: MoveContext, target: Battler) -> bool:
    if target.fainted or ctx.hits_on_target <= 0:
        return False
    return not await ctx.events.first("on_suppress_secondary_effect", ctx)


@register_move("alluring-voice")
class AlluringVoiceMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if await _secondary_allowed(ctx, target) and target.stat_raised_turn == ctx.engine.turn_number:
            await apply_confusion(ctx, target, announce_failure=False)


@register_move("dire-claw")
class DireClawMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if not await _secondary_allowed(ctx, target):
            return

        for _ in range(ctx.hits_on_target):
            chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, 50)
            if random.randint(1, 100) <= chance:
                await inflict_status(ctx, target, random.choice(("poison", "paralysis", "sleep")))


@register_move("eerie-spell")
class EerieSpellMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if not await _secondary_allowed(ctx, target) or target.last_move_powered == "z":
            return

        slug = target.last_move_slug
        slot = next((s for s in target.moves.slots if s.move_slug == slug), None) if slug else None
        if slot is None or slot.pp <= 0:
            return
        deducted = min(3, slot.pp)
        slot.pp -= deducted
        ctx.log(bt("moves.secondary_effects.eerie_spell_reduced", target=target.name, move=ctx.engine.moves.spec(slot.move_slug).display_name, amount=deducted))


@register_move("fell-stinger")
class FellStingerMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if connected and not ctx.user.fainted and any(t.fainted for t in ctx.targets):
            await apply_stat_change(ctx, ctx.user, "atk", 2 if ctx.ruleset.number <= 6 else 3)


@register_move("flame-burst")
class FlameBurstMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hits_landed <= 0 or target.side is None:
            return

        for ally in target.side.active:
            if ally is None or ally is target or ally.fainted:
                continue
            amount = await ally.consult_reduce("on_indirect_damage", ctx, max(1, ally.vitals.max_hp // 16), "flame-burst")
            if amount > 0:
                ally.vitals.hp = max(0, ally.vitals.hp - amount)
                ctx.log(bt("moves.secondary_effects.flame_burst_splash", target=ally.name))


@register_move("incinerate")
class IncinerateMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        item = target.identity.held_item
        if not item or target.fainted or ctx.hits_on_target <= 0 or target.identity.ability_slug == "sticky-hold":
            return

        if item.endswith(" Berry") or (item.endswith(" Gem") and ctx.ruleset.number >= 6):
            lose_held_item(target, ctx, taken=True)
            ctx.log(bt("moves.conditional_power.target_lost_item_name", target=target.name, item_name=item))


@register_move("core-enforcer")
class CoreEnforcerMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hits_landed > 0 and not target.fainted and target.acted_this_turn:
            await suppress_ability(ctx, target)


@register_move("spectral-thief")
class SpectralThiefMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        stages = target.ensure(Boosts, Boosts).stages
        stolen = {stat: stage for stat, stage in stages.items() if stat in _STATS and stage > 0}
        if stolen:
            ctx.log(bt("moves.secondary_effects.spectral_thief_stole", user=ctx.user.name, target=target.name))
            for stat in stolen:
                stages[stat] = 0
            for stat, stage in stolen.items():
                await apply_stat_change(ctx, ctx.user, stat, stage)

        await super().on_hit(ctx, target)


@register_move("grassy-glide")
class GrassyGlideMove(BasicMove):
    async def on_modify_priority(self, ctx: MoveContext, priority: int) -> int | None:
        if ctx.field.get_terrain() == "grassy" and ctx.user.is_grounded(field=ctx.field):
            return priority + 1
        return None


class _IgnoresAbility(BasicMove):
    ignores_ability = True


register_move("moongeist-beam")(type("MoongeistBeamMove", (_IgnoresAbility,), {}))
register_move("sunsteel-strike")(type("SunsteelStrikeMove", (_IgnoresAbility,), {}))
register_move("photon-geyser")(type("PhotonGeyserMove", (_IgnoresAbility,), {}))


GRENINJA_ID = 658


@register_move("water-shuriken")
class WaterShurikenMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user = ctx.user
        if user.identity.species_id == GRENINJA_ID and user.identity.form_slug == "ash" and user.effective_ability() == "battle-bond":
            return (self.spec.base_power or 15) + 5
        return None


@register_move("dragon-darts")
class DragonDartsMove(BasicMove):
    smart_target = True

    async def smart_target_survivors(self, ctx: MoveContext, survivors: list[Battler]) -> list[Battler]:
        return [t for t in survivors if not await _type_immune(ctx, self, t)]

    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return 1 if ctx.smart_split else None


async def _type_immune(ctx: MoveContext, move: BasicMove, target: Battler) -> bool:
    move_type = await move.on_modify_type(ctx, target, move.spec.type_name) or move.spec.type_name
    move_type = await ctx.events.reduce("on_modify_move_type", ctx, move_type)
    if await target.consult_first("on_type_immunity", ctx, move_type):
        return True
    return type_effectiveness(move_type, target.effective_types(), ruleset=ctx.ruleset) == 0.0


@register_move("burning-jealousy")
class BurningJealousyMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        if target.stat_raised_turn == ctx.engine.turn_number:
            await super().on_secondary_effect(ctx, target)
