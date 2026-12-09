from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..stats import apply_stat_change

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


def _flag_blocker(slug: str, flag_name: str, display: str):
    @register_ability(slug)
    class _FlagBlocker(Ability):
        async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
            if owner not in ctx.targets or attacker_breaks_mold(ctx):
                return None
            if not ctx.move.has_flag(getattr(MoveFlag, flag_name)):
                return None
            ctx.log(f"{display} blocked the attack!")
            return True
    _FlagBlocker.__name__ = display.replace(" ", "") + "Ability"
    return _FlagBlocker


Soundproof = _flag_blocker("soundproof", "SOUND", "Soundproof")
Bulletproof = _flag_blocker("bulletproof", "BULLET", "Bulletproof")


@register_ability("overcoat")
class Overcoat(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner not in ctx.targets or attacker_breaks_mold(ctx) or ctx.ruleset.number < 6:
            return None
        if ctx.move.has_flag(MoveFlag.POWDER):
            ctx.log(f"Overcoat protected **{owner.name}** from the powder!")
            return True
        return None


_MENTAL_MOVES_OBLIVIOUS = frozenset({"taunt", "attract", "captivate"})
_MENTAL_MOVES_AROMA_VEIL = frozenset({"attract", "disable", "encore", "heal-block", "taunt", "torment"})


def _mental_blocker(slug: str, move_set: frozenset[str], display: str):
    @register_ability(slug)
    class _MentalBlocker(Ability):
        async def on_block_mental_move(self, ctx: MoveContext, owner: Battler, move_slug: str) -> bool | None:
            if owner not in ctx.targets or attacker_breaks_mold(ctx) or move_slug not in move_set:
                return None
            ctx.log(f"{display} prevents {move_slug.replace('-', ' ').title()}!")
            return True
    _MentalBlocker.__name__ = display.replace(" ", "") + "Ability"
    return _MentalBlocker


Oblivious = _mental_blocker("oblivious", _MENTAL_MOVES_OBLIVIOUS, "Oblivious")
AromaVeil = _mental_blocker("aroma-veil", _MENTAL_MOVES_AROMA_VEIL, "Aroma Veil")


@register_ability("flower-veil")
class FlowerVeil(Ability):
    async def on_stat_drop_immunity(self, ctx: BattleContext, owner: Battler, stat: str) -> bool | None:
        if attacker_breaks_mold(ctx) or "Grass" not in owner.identity.types:
            return None
        ctx.log(f"**{owner.name}**'s Flower Veil shielded it from the stat drop!")
        return True


@register_ability("shield-dust")
class ShieldDust(Ability):
    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        if owner not in ctx.targets or ctx.secondary_on_user or attacker_breaks_mold(ctx):
            return None
        return 0


@register_ability("serene-grace")
class SereneGrace(Ability):
    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        if owner is not ctx.user:
            return None
        return chance * 2


@register_ability("magic-bounce")
class MagicBounce(Ability):
    async def on_bounce_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner not in ctx.targets or ctx.move.category is not MoveCategory.STATUS:
            return None
        if ctx.is_bounced or attacker_breaks_mold(ctx):
            return None
        return True


@register_ability("sticky-hold")
class StickyHold(Ability):
    pass


@register_ability("klutz")
class Klutz(Ability):
    pass


@register_ability("wind-rider")
class WindRider(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is not ctx.current_target or owner is ctx.user or attacker_breaks_mold(ctx):
            return None
        if MoveFlag.WIND not in ctx.move.spec.flags:
            return None
        ctx.log(f"Wind Rider made **{owner.name}** immune to the attack!")
        await apply_stat_change(ctx, owner, "attack", 1)
        return True


@register_ability("stall")
class Stall(Ability):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is not ctx.user:
            return None
        return bonus - 0.1
