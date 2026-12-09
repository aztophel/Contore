from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import ABILITY_STATUS_IMMUNITY, attacker_breaks_mold, field_of
from ..registry import register_ability
from ..status import inflict_status
from .field_effects import get_weather

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context

def _fixed_status_immunity(slug: str, display: str):
    statuses = ABILITY_STATUS_IMMUNITY[slug]

    @register_ability(slug)
    class _FixedStatusImmunity(Ability):
        async def on_status_immunity(self, ctx: Context, owner: Battler, status: str) -> bool | None:
            if status not in statuses:
                return None
            if attacker_breaks_mold(ctx):
                return None
            ctx.log(f"**{owner.name}**'s {display} protects it!")
            return True
    _FixedStatusImmunity.__name__ = display.replace(" ", "").replace(".", "") + "Ability"
    return _FixedStatusImmunity


Immunity = _fixed_status_immunity("immunity", "Immunity")
Insomnia = _fixed_status_immunity("insomnia", "Insomnia")
VitalSpirit = _fixed_status_immunity("vital-spirit", "Vital Spirit")
Limber = _fixed_status_immunity("limber", "Limber")
WaterVeil = _fixed_status_immunity("water-veil", "Water Veil")
MagmaArmor = _fixed_status_immunity("magma-armor", "Magma Armor")
SweetVeil = _fixed_status_immunity("sweet-veil", "Sweet Veil")
PastelVeil = _fixed_status_immunity("pastel-veil", "Pastel Veil")


@register_ability("own-tempo")
class OwnTempo(Ability):
    async def on_status_immunity(self, ctx: Context, owner: Battler, status: str) -> bool | None:
        if status != "confusion" or attacker_breaks_mold(ctx):
            return None
        ctx.log(f"**{owner.name}**'s Own Tempo prevents confusion!")
        return True


@register_ability("comatose")
class Comatose(Ability):
    async def on_status_immunity(self, ctx: Context, owner: Battler, status: str) -> bool | None:
        if status not in ABILITY_STATUS_IMMUNITY["comatose"]:
            return None
        return True


@register_ability("leaf-guard")
class LeafGuard(Ability):
    async def on_status_immunity(self, ctx: Context, owner: Battler, status: str) -> bool | None:
        if attacker_breaks_mold(ctx):
            return None
        field = field_of(ctx)

        if get_weather(field) not in ("sun", "harsh-sun"):
            return None
        ctx.log(f"**{owner.name}**'s Leaf Guard protects it from status in the sun!")
        return True


@register_ability("synchronize")
class Synchronize(Ability):
    _MIRRORED = frozenset({"poison", "bad_poison", "burn", "paralysis"})

    async def on_afflicted_with_status(self, ctx: Context, owner: Battler, status: str) -> None:
        if status not in self._MIRRORED:
            return
        source = getattr(ctx, "user", None)
        if source is None or source is owner or source.fainted:
            return

        await inflict_status(ctx, source, status)
        ctx.log(f"**{owner.name}**'s Synchronize passed the status to **{source.name}**!")


@register_ability("magic-guard")
class MagicGuard(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        return 0
