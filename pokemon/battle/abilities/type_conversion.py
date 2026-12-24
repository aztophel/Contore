from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..fixed import modify_raw
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..text import bt
from pokemon.dex.abilities_repo import NORMAL_CONVERT_ABILITY

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


_ATE_SKIPS = frozenset({ "judgment", "multi-attack", "natural-gift", "revelation-dance", "techno-blast", "terrain-pulse", "weather-ball" })
_NORMALIZE_SKIPS = _ATE_SKIPS | { "hidden-power", "struggle" }


def _z_attack(ctx: MoveContext) -> bool:
    return ctx.move.powered == "z" and ctx.move.category is not MoveCategory.STATUS


def converted_move_type(ability: str | None, move_slug: str, spec_type: str) -> str | None:
    if ability == "normalize":
        return None if move_slug in _NORMALIZE_SKIPS else "Normal"
    new_type = NORMAL_CONVERT_ABILITY.get(ability or "")
    if new_type is not None and spec_type == "Normal" and move_slug not in _ATE_SKIPS:
        return new_type
    return None


def _type_boost(gen: int) -> int:
    return 5325 if gen <= 6 else 4915


def _type_convert(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _TypeConvert(Ability):
        def _converts(self, ctx: MoveContext) -> bool:
            return not _z_attack(ctx) and converted_move_type(slug, ctx.move.slug, ctx.move.spec.type_name) is not None

        async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
            if owner is not ctx.user or _z_attack(ctx):
                return None
            return converted_move_type(slug, ctx.move.slug, ctx.move.spec.type_name)

        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or not self._converts(ctx):
                return None
            return modify_raw(power, _type_boost(ctx.ruleset.number))
    _TypeConvert.__name__ = display + "Ability"
    return _TypeConvert


Aerilate = _type_convert("aerilate", "Aerilate")
Pixilate = _type_convert("pixilate", "Pixilate")
Refrigerate = _type_convert("refrigerate", "Refrigerate")


@register_ability("normalize")
class Normalize(Ability):
    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        if owner is not ctx.user or _z_attack(ctx):
            return None
        return converted_move_type("normalize", ctx.move.slug, ctx.move.spec.type_name)

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or _z_attack(ctx) or ctx.move.slug in _NORMALIZE_SKIPS or ctx.ruleset.number < 7:
            return None
        return modify_raw(power, 4915)


@register_ability("suction-cups")
class SuctionCups(Ability):
    async def on_drag_out(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is not ctx.drag_target or attacker_breaks_mold(ctx):
            return None
        ctx.log(bt("abilities.type_conversion.owner_suction_cups_held", owner=owner.name))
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


Galvanize = _type_convert("galvanize", "Galvanize")


@register_ability("liquid-voice")
class LiquidVoice(Ability):
    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        return "Water" if owner is ctx.user and MoveFlag.SOUND in ctx.move.spec.flags else None


_type_convert("dragonize", "Dragonize")
