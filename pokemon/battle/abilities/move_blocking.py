from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold, active_allies
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..stats import apply_stat_change
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


def _flag_blocker(slug: str, flag_name: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _FlagBlocker(Ability):
        async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
            if owner not in ctx.targets or attacker_breaks_mold(ctx):
                return None
            if not ctx.move.has_flag(getattr(MoveFlag, flag_name)):
                return None
            ctx.log(bt("abilities.move_blocking.display_blocked_attack", display=display))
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
            ctx.log(bt("abilities.move_blocking.overcoat_protected_owner_from", owner=owner.name))
            return True
        return None


_MENTAL_MOVES_OBLIVIOUS = frozenset({ "taunt", "attract", "captivate" })
_MENTAL_MOVES_AROMA_VEIL = frozenset({ "attract", "disable", "encore", "heal-block", "taunt", "torment" })


def _mental_blocker(slug: str, move_set: frozenset[str], display: str) -> type[Ability]:
    @register_ability(slug)
    class _MentalBlocker(Ability):
        async def on_block_mental_move(self, ctx: MoveContext, owner: Battler, move_slug: str) -> bool | None:
            if owner not in ctx.targets or attacker_breaks_mold(ctx) or move_slug not in move_set:
                return None
            ctx.log(bt("abilities.move_blocking.display_prevents_title", display=display, title=move_slug.replace('-', ' ').title()))
            return True
    _MentalBlocker.__name__ = display.replace(" ", "") + "Ability"
    return _MentalBlocker


Oblivious = _mental_blocker("oblivious", _MENTAL_MOVES_OBLIVIOUS, "Oblivious")
AromaVeil = _mental_blocker("aroma-veil", _MENTAL_MOVES_AROMA_VEIL, "Aroma Veil")


@register_ability("flower-veil")
class FlowerVeil(Ability):
    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat: str) -> bool | None:
        if attacker_breaks_mold(ctx) or "Grass" not in owner.identity.types:
            return None
        ctx.log(bt("abilities.move_blocking.owner_flower_veil_shielded", owner=owner.name))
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
        ctx.log(bt("abilities.move_blocking.wind_rider_made_owner", owner=owner.name))
        await apply_stat_change(ctx, owner, "atk", 1)
        return True


@register_ability("stall")
class Stall(Ability):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is not ctx.user:
            return None
        return bonus - 0.1


def _priority_block(slug: str):
    @register_ability(slug)
    class _Block(Ability):
        async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
            target = ctx.current_target
            if target is None or ctx.user is target or ctx.user in ctx.field.side_of(owner).active or attacker_breaks_mold(ctx):
                return None
            if target is not owner and target not in active_allies(ctx, owner):
                return None
            if ctx.move.spec.priority <= 0:
                return None
            ctx.log(bt("abilities.gap_fill.priority_blocked", owner=owner.name, ability=slug.replace("-", " ").title()))
            return True
    return _Block


for _slug in ("dazzling", "queenly-majesty", "armor-tail"):
    _priority_block(_slug)


@register_ability("good-as-gold")
class GoodAsGold(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if (ctx.current_target is owner and ctx.user is not owner and ctx.move.category is MoveCategory.STATUS
                and not attacker_breaks_mold(ctx)):
            ctx.log(bt("abilities.gap_fill.good_as_gold", owner=owner.name))
            return True
        return None
