from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..fixed import modify_raw
from ..move_spec import MoveCategory
from ..registry import register_ability

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


NORMAL_CONVERT_ABILITY = { "aerilate": "Flying", "pixilate": "Fairy", "refrigerate": "Ice" }

_ATE_SKIPS = frozenset({ "judgment", "multi-attack", "natural-gift", "revelation-dance", "techno-blast", "terrain-pulse", "weather-ball" })
_NORMALIZE_SKIPS = _ATE_SKIPS | { "hidden-power", "struggle" }


def _type_boost(gen: int) -> int:
    return 5325 if gen <= 6 else 4915


def _type_convert(slug: str, new_type: str, display: str):
    @register_ability(slug)
    class _TypeConvert(Ability):
        def _converts(self, ctx: MoveContext) -> bool:
            return ctx.move.spec.type_name == "Normal" and ctx.move.slug not in _ATE_SKIPS

        async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
            if owner is not ctx.user or not self._converts(ctx):
                return None
            return new_type

        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or not self._converts(ctx):
                return None
            return modify_raw(power, _type_boost(ctx.ruleset.number))
    _TypeConvert.__name__ = display + "Ability"
    return _TypeConvert


Aerilate = _type_convert("aerilate", "Flying", "Aerilate")
Pixilate = _type_convert("pixilate", "Fairy", "Pixilate")
Refrigerate = _type_convert("refrigerate", "Ice", "Refrigerate")


@register_ability("normalize")
class Normalize(Ability):
    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        if owner is not ctx.user or ctx.move.slug in _NORMALIZE_SKIPS:
            return None
        return "Normal"

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or ctx.move.slug in _NORMALIZE_SKIPS or ctx.ruleset.number < 7:
            return None
        return modify_raw(power, 4915)


@register_ability("suction-cups")
class SuctionCups(Ability):
    async def on_drag_out(self, ctx: BattleContext, owner: Battler) -> bool | None:
        if owner is not ctx.drag_target or attacker_breaks_mold(ctx):
            return None
        ctx.log(f"**{owner.name}**'s Suction Cups held it in place!")
        return True

    async def on_check_trapped(self, ctx, owner: Battler, fleeing: bool) -> bool | None:
        if fleeing is not owner or attacker_breaks_mold(ctx):
            return None
        # TODO: this needs a `MoveContext`, but `on_check_trapped` is defined as taking a `BattleContext`
        if getattr(ctx.move, "slug", None) not in ("roar", "whirlwind"):
            return None
        ctx.log(f"**{owner.name}**'s Suction Cups held it in place!")
        return True


@register_ability("stench")
class Stench(Ability):
    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        if owner is not ctx.user or chance or ctx.move.category is MoveCategory.STATUS:
            return None
        return 10


@register_ability("steadfast")
class Steadfast(Ability):
    async def on_flinched(self, ctx: MoveContext, owner: Battler) -> None:
        msg = await owner.clamp_stage(ctx, "spe", 1)
        if msg:
            ctx.log(msg)


@register_ability("inner-focus")
class InnerFocus(Ability):
    async def on_check_flinch_immune(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner not in ctx.targets or attacker_breaks_mold(ctx):
            return None
        return True


@register_ability("heavy-metal")
class HeavyMetal(Ability):
    async def on_modify_weight(self, ctx: Context, owner: Battler, weight_kg: float) -> float | None:
        return weight_kg * 2.0


@register_ability("light-metal")
class LightMetal(Ability):
    async def on_modify_weight(self, ctx: Context, owner: Battler, weight_kg: float) -> float | None:
        return weight_kg / 2.0
