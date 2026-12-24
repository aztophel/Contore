from __future__ import annotations
from typing import TYPE_CHECKING
from random import random

from ..ability_util import lose_held_item
from ..basic_move import BasicMove
from ..context import MoveContext
from ..damage import calculate_and_apply_damage
from ..move import Move
from ..registry import register_move
from ..text import bt
from .power_callbacks import positive_boosts

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("return")
class ReturnMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return max(1, (ctx.user.identity.friendship * 10) // 25)


@register_move("frustration")
class FrustrationMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return max(1, ((255 - ctx.user.identity.friendship) * 10) // 25)


@register_move("facade")
class FacadeMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user = ctx.user
        if user.vitals.status and user.vitals.status != "sleep":
            return int((self.spec.base_power or 70) * 2)
        return None


@register_move("hex")
class HexMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.vitals.status or target.identity.ability_slug == "comatose":
            return int((self.spec.base_power or 65) * 2)
        return None


@register_move("venoshock")
class VenoshockMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.vitals.status in ("poison", "bad_poison"):
            return int((self.spec.base_power or 65) * 2)
        return None


@register_move("payback")
class PaybackMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.acted_this_turn:
            return int((self.spec.base_power or 50) * 2)
        return None


@register_move("assurance")
class AssuranceMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if target.last_damage_turn == ctx.engine.turn_number:
            return int((self.spec.base_power or 60) * 2)
        return None


@register_move("retaliate")
class RetaliateMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if ctx.user_side.fainted_last_turn:
            return int((self.spec.base_power or 70) * 2)
        return None


@register_move("knock-off")
class KnockOffMove(Move):
    def _removable(self, target: Battler) -> bool:
        return bool(target.identity.held_item) and target.identity.ability_slug != "sticky-hold"

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if self._removable(target) and ctx.ruleset.number >= 6:
            return int((self.spec.base_power or 65) * 1.5)
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        had_item = self._removable(target)
        item_name = target.identity.held_item
        hp_before = target.vitals.hp
        await calculate_and_apply_damage(ctx, self, target)
        if had_item and target.vitals.hp < hp_before:
            lose_held_item(target, ctx, taken=True)
            ctx.log(bt("moves.conditional_power.target_lost_item_name", target=target.name, item_name=item_name))


_POISONED = ("poison", "toxic", "bad-poison")


def _bp_move(slug: str, calc):
    @register_move(slug)
    class _BpMove(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target) -> int | None:
            return calc(ctx, target, self.spec.base_power or 0)
    _BpMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _BpMove


def _times(num: int, den: int, cond):
    def calc(ctx, target, bp):
        return bp * num // den if cond(ctx, target) else None
    return calc


RisingVoltageMove = _bp_move("rising-voltage", _times(2, 1, lambda c, t: c.field.get_terrain() == "electric" and t.is_grounded(field=c.field)))
ExpandingForceMove = _bp_move("expanding-force", _times(3, 2, lambda c, t: c.field.get_terrain() == "psychic" and c.user.is_grounded(field=c.field)))
PsybladeMove = _bp_move("psyblade", _times(3, 2, lambda c, t: c.field.get_terrain() == "electric"))
GravAppleMove = _bp_move("grav-apple", _times(3, 2, lambda c, t: c.field.gravity))
LashOutMove = _bp_move("lash-out", _times(2, 1, lambda c, t: c.user.stat_lowered_turn == c.engine.turn_number))
StompingTantrumMove = _bp_move("stomping-tantrum", _times(2, 1, lambda c, t: c.user.last_move_failed))
TemperFlareMove = _bp_move("temper-flare", _times(2, 1, lambda c, t: c.user.last_move_failed))
InfernalParadeMove = _bp_move("infernal-parade", _times(2, 1, lambda c, t: t.vitals.status is not None))
BarbBarrageMove = _bp_move("barb-barrage", _times(2, 1, lambda c, t: t.vitals.status in _POISONED))
FickleBeamMove = _bp_move("fickle-beam", lambda c, t, bp: bp * 2 if random() < 0.3 else None)
DragonEnergyMove = _bp_move("dragon-energy", lambda c, t, bp: max(1, 150 * c.user.vitals.hp // max(1, c.user.vitals.max_hp)))
HardPressMove = _bp_move("hard-press", lambda c, t, bp: max(1, 100 * t.vitals.hp // max(1, t.vitals.max_hp)))
PowerTripMove = _bp_move("power-trip", lambda c, t, bp: 20 + 20 * positive_boosts(c.user))
RageFistMove = _bp_move("rage-fist", lambda c, t, bp: min(350, 50 + 50 * c.user.times_hit))


def _fainted_allies(ctx: MoveContext) -> int:
    return sum(1 for b in ctx.user_side.roster if b is not ctx.user and b.fainted)


LastRespectsMove = _bp_move("last-respects", lambda c, t, bp: min(350, 50 + 50 * _fainted_allies(c)))


def _super_effective_boost(slug: str):
    @register_move(slug)
    class _SuperEffectiveBoost(BasicMove):
        async def on_modify_power(self, ctx: MoveContext, target, power: int) -> int | None:
            if (ctx.result.effectiveness or 1.0) > 1.0:
                return power * 5461 // 4096
            return None
    _SuperEffectiveBoost.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _SuperEffectiveBoost


CollisionCourseMove = _super_effective_boost("collision-course")
ElectroDriftMove = _super_effective_boost("electro-drift")


def _first_mover_double(slug: str):
    @register_move(slug)
    class _MovesFirst(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            return (self.spec.base_power or 85) * 2 if not target.acted_this_turn else None
    _MovesFirst.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _MovesFirst


for _slug in ("bolt-beak", "fishious-rend"):
    _first_mover_double(_slug)
