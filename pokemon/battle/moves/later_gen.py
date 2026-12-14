# TODO: merge these moves into their relevant classes
from __future__ import annotations

import random
from dataclasses import dataclass

from ..abilities.field_effects import Terrain
from ..ability_util import lose_held_item
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..move_spec import MoveCategory
from ..registry import register_move
from ..side_conditions import (
    AuroraVeil, LightScreen, Mist, Reflect, Safeguard, Spikes, StealthRock, SteelSurge, StickyWeb, Tailwind,
    ToxicSpikes
)
from ..stats import apply_stat_change
from ..text import bt
from ..volatile import Substitute, Trapped
from ..volatile_base import Volatile
from .charging import _charge_move
from .conditional_fail import FakeOutMove, SuckerPunchMove
from .counter import MetalBurstMove
from .damaging_effects import RapidSpinMove
from .field_effects import _FieldMove, _weather_move
from .item_moves import can_take_item
from .power_callbacks import _CrashDamageMove, _positive_boosts
from .protect import _protect_move
from .self_faint import AlwaysSelfDestructMove
from .gimmick_moves import TeraBlastMove
from .weather_accuracy import _RAIN, _SUN, _weather_accuracy_move


_POISONED = ("poison", "toxic", "bad-poison")


def _terrain(ctx: MoveContext) -> str | None:
    return ctx.field.get_terrain()


def _grounded(ctx: MoveContext, battler) -> bool:
    return battler.is_grounded(field=ctx.field)


def _hp_lost_ok(user, divisor: int) -> bool:
    return user.vitals.max_hp > 1 and user.vitals.hp > user.vitals.max_hp // divisor


def _lose_hp(ctx: MoveContext, user, amount: int, cause: str) -> bool:
    amount = max(1, amount)
    user.vitals.hp = max(0, user.vitals.hp - amount)
    ctx.log(bt(cause, user=user.name))
    return not user.fainted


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


RisingVoltageMove = _bp_move("rising-voltage", _times(2, 1, lambda c, t: _terrain(c) == "electric" and _grounded(c, t)))
ExpandingForceMove = _bp_move("expanding-force", _times(3, 2, lambda c, t: _terrain(c) == "psychic" and _grounded(c, c.user)))
PsybladeMove = _bp_move("psyblade", _times(3, 2, lambda c, t: _terrain(c) == "electric"))
GravAppleMove = _bp_move("grav-apple", _times(3, 2, lambda c, t: c.field.gravity))
LashOutMove = _bp_move("lash-out", _times(2, 1, lambda c, t: c.user.stat_lowered_turn == c.engine.turn_number))
StompingTantrumMove = _bp_move("stomping-tantrum", _times(2, 1, lambda c, t: c.user.last_move_failed))
TemperFlareMove = _bp_move("temper-flare", _times(2, 1, lambda c, t: c.user.last_move_failed))
InfernalParadeMove = _bp_move("infernal-parade", _times(2, 1, lambda c, t: t.vitals.status is not None))
BarbBarrageMove = _bp_move("barb-barrage", _times(2, 1, lambda c, t: t.vitals.status in _POISONED))
FickleBeamMove = _bp_move("fickle-beam", lambda c, t, bp: bp * 2 if random.random() < 0.3 else None)
DragonEnergyMove = _bp_move("dragon-energy", lambda c, t, bp: max(1, 150 * c.user.vitals.hp // max(1, c.user.vitals.max_hp)))
HardPressMove = _bp_move("hard-press", lambda c, t, bp: max(1, 100 * t.vitals.hp // max(1, t.vitals.max_hp)))
PowerTripMove = _bp_move("power-trip", lambda c, t, bp: 20 + 20 * _positive_boosts(c.user))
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


@register_move("misty-explosion")
class MistyExplosionMove(AlwaysSelfDestructMove):
    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        if _terrain(ctx) == "misty" and _grounded(ctx, ctx.user):
            return (self.spec.base_power or 100) * 3 // 2
        return None


async def _consecutive_hits(ctx: MoveContext, spec, limit: int) -> int:
    if ctx.user.effective_ability() == "skill-link" or spec.always_hits or not spec.accuracy:
        return limit
    hits = 1
    while hits < limit and random.randint(1, 100) <= spec.accuracy:
        hits += 1
    return hits


@register_move("triple-axel")
class TripleAxelMove(BasicMove):
    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return await _consecutive_hits(ctx, self.spec, 3)


@register_move("population-bomb")
class PopulationBombMove(BasicMove):
    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return await _consecutive_hits(ctx, self.spec, 10)


@register_move("revelation-dance")
class RevelationDanceMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        types = [t for t in ctx.user.effective_types() if t != "???"]
        return types[0] if types else None


@register_move("terrain-pulse")
class TerrainPulseMove(BasicMove):
    _TYPES = { "electric": "Electric", "grassy": "Grass", "misty": "Fairy", "psychic": "Psychic" }

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        t = _terrain(ctx)
        return self._TYPES.get(t) if t and _grounded(ctx, ctx.user) else None

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        t = _terrain(ctx)
        return (self.spec.base_power or 50) * 2 if t and _grounded(ctx, ctx.user) else None


def _form(user) -> str:
    return (user.identity.form_slug or "").lower()


@register_move("aura-wheel")
class AuraWheelMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.identity.species_id == 877 else bt("common.but_failed")

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        return "Dark" if "hangry" in _form(ctx.user) else None


@register_move("raging-bull")
class RagingBullMove(BasicMove):
    _TYPES = (("combat", "Fighting"), ("blaze", "Fire"), ("aqua", "Water"))

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        form = _form(ctx.user)
        return next((t for key, t in self._TYPES if key in form), None)

    async def on_hit(self, ctx: MoveContext, target) -> None:
        side = ctx.field.side_of(target)
        for cond in (Reflect, LightScreen, AuroraVeil):
            if side.remove(cond, ctx.engine.events) is not None:
                ctx.log(bt("moves.later_gen.user_shattered_barrier", user=ctx.user.name, name=cond.__name__))
        await super().on_hit(ctx, target)


@register_move("ivy-cudgel")
class IvyCudgelMove(BasicMove):
    _TYPES = (("wellspring", "Water"), ("hearthflame", "Fire"), ("cornerstone", "Rock"))

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        user = ctx.user
        if user.terastallized and user.tera_type and user.tera_type != "Stellar":
            return user.tera_type
        form = _form(user)
        return next((t for key, t in self._TYPES if key in form), None)


@register_move("tera-starstorm")
class TeraStarstormMove(TeraBlastMove):
    @staticmethod
    def _stellar_terapagos(user) -> bool:
        return user.identity.species_id == 1024 and user.terastallized and user.tera_type == "Stellar"

    async def on_modify_type(self, ctx, target, type_name):
        return "Stellar" if self._stellar_terapagos(ctx.user) else None

    async def on_modify_category(self, ctx, target, category):
        user = ctx.user
        if not self._stellar_terapagos(user):
            return None
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL

    async def on_base_power(self, ctx, target):
        return None

    async def on_modify_type_effectiveness(self, ctx, target, effectiveness):
        if self._stellar_terapagos(ctx.user) and target.terastallized:
            return effectiveness * 2.0
        return None

    async def _apply_stat_changes(self, ctx, target, on_body=True, hit_index=0):
        return None


@register_move("photon-geyser")
class PhotonGeyserMove(BasicMove):
    ignores_ability = True

    async def on_modify_category(self, ctx: MoveContext, target, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL


@register_move("shell-side-arm")
class ShellSideArmMove(BasicMove):
    async def on_modify_category(self, ctx: MoveContext, target, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        dfe, spd = await target.stat_async("def", ctx), await target.stat_async("spd", ctx)
        return MoveCategory.PHYSICAL if atk * max(1, spd) > spa * max(1, dfe) else MoveCategory.SPECIAL


BleakwindStormMove = _weather_accuracy_move("bleakwind-storm", _RAIN, _SUN)
WildboltStormMove = _weather_accuracy_move("wildbolt-storm", _RAIN, _SUN)
SandsearStormMove = _weather_accuracy_move("sandsear-storm", _RAIN, _SUN)


SolarBladeMove = _charge_move("solar-blade", "moves.charging.solar_beam", weather_skip="sun")
MeteorBeamMove = _charge_move("meteor-beam", "moves.charging.meteor_beam", charge_boost=("spa", 1))
ElectroShotMove = _charge_move("electro-shot", "moves.charging.electro_shot", weather_skip="rain", charge_boost=("spa", 1))


def _heal_fraction(ctx: MoveContext, battler, num: int, den: int) -> int:
    return battler.heal(max(1, battler.vitals.max_hp * num // den))


@register_move("shore-up")
class ShoreUpMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return bt("common.but_failed") if ctx.user.fainted or ctx.user.vitals.hp == ctx.user.vitals.max_hp else None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        sand = ctx.field.weather == "sand"
        healed = _heal_fraction(ctx, ctx.user, 2 if sand else 1, 3 if sand else 2)
        ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed) if healed else bt("common.but_failed"))


@register_move("floral-healing")
class FloralHealingMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.vitals.hp >= target.vitals.max_hp:
            ctx.log(bt("common.but_failed"))
            return
        grassy = _terrain(ctx) == "grassy"
        healed = _heal_fraction(ctx, target, 2 if grassy else 1, 3 if grassy else 2)
        ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed))


@register_move("strength-sap")
class StrengthSapMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.stages.get("atk", 0) <= -6:
            ctx.log(bt("common.but_failed"))
            return
        amount = await target.stat_async("atk", ctx)
        healed = ctx.user.heal(max(1, amount))
        if healed:
            ctx.log(bt("moves.recovery.user_restored_healed_hp", user=ctx.user.name, healed=healed))
        await super().on_hit(ctx, target)


def _party_targets(ctx: MoveContext) -> list:
    return [ctx.user, *ctx.field.allies_of(ctx.user)]


class _PartyCure(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return _party_targets(ctx)

    async def on_hit(self, ctx: MoveContext, target) -> None:
        cured = target.vitals.status is not None
        if cured:
            target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
        healed = _heal_fraction(ctx, target, 1, 4)
        if not healed and not cured:
            ctx.log(bt("common.but_failed"))
            return
        ctx.log(bt("moves.later_gen.target_regained_health_cured" if cured else "moves.later_gen.target_regained_health", target=target.name))


@register_move("jungle-healing")
class JungleHealingMove(_PartyCure):
    pass


@register_move("lunar-blessing")
class LunarBlessingMove(_PartyCure):
    pass


@register_move("take-heart")
class TakeHeartMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if user.vitals.status is not None:
            user.vitals.status, user.vitals.status_turns, user.vitals.toxic_counter = None, 0, 0
            ctx.log(bt("moves.later_gen.user_cured_status", user=user.name))
        await apply_stat_change(ctx, user, "spa", 1)
        await apply_stat_change(ctx, user, "spd", 1)


@register_move("gear-up")
class GearUpMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return _party_targets(ctx)

    @staticmethod
    def _eligible(battler) -> bool:
        return battler.effective_ability() in ("plus", "minus")

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if any(self._eligible(b) for b in _party_targets(ctx)) else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target) -> None:
        if not self._eligible(target):
            return
        await apply_stat_change(ctx, target, "atk", 1)
        await apply_stat_change(ctx, target, "spa", 1)


class _CostlyBoost(BasicMove):
    divisor = 2
    cost_text = "moves.later_gen.cut_own_hp"

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if _hp_lost_ok(ctx.user, self.divisor) else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if not _lose_hp(ctx, user, user.vitals.max_hp // self.divisor, self.cost_text):
            return
        await super().on_hit(ctx, target)


@register_move("fillet-away")
class FilletAwayMove(_CostlyBoost):
    divisor = 2
    cost_text = "moves.later_gen.cut_own_hp_power_up"


@register_move("clangorous-soul")
class ClangorousSoulMove(_CostlyBoost):
    divisor = 3
    cost_text = "moves.later_gen.cut_own_hp_power_up"


@register_move("pollen-puff")
class PollenPuffMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target is not ctx.user and target in ctx.field.allies_of(ctx.user):
            if target.vitals.hp >= target.vitals.max_hp:
                ctx.log(bt("common.but_failed"))
                return
            healed = _heal_fraction(ctx, target, 1, 2)
            ctx.log(bt("common.target_had_hp_restored", target=target.name, healed=healed))
            return
        await super().on_hit(ctx, target)


def _hit_landed(ctx: MoveContext) -> bool:
    return not ctx.hit_blocked and ctx.hits_on_target > 0


@register_move("stone-axe")
class StoneAxeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not _hit_landed(ctx) or ctx.user.fainted:
            return
        side = ctx.target_side(target)
        if not side.has(StealthRock):
            side.add(StealthRock(), ctx.engine.events)
            ctx.log(bt("moves.examples.pointed_stones_float_air"))


@register_move("ceaseless-edge")
class CeaselessEdgeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not _hit_landed(ctx) or ctx.user.fainted:
            return
        side = ctx.target_side(target)
        existing = side.get(Spikes)
        if existing is None:
            side.add(Spikes(layers=1), ctx.engine.events)
        elif existing.layers < 3:
            existing.layers += 1
        else:
            return
        ctx.log(bt("moves.hazards.spikes_were_scattered_ground"))


@register_move("mortal-spin")
class MortalSpinMove(RapidSpinMove):
    pass


@register_move("ice-spinner")
class IceSpinnerMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if _hit_landed(ctx) and ctx.field.remove(Terrain, ctx.engine.events) is not None:
            ctx.log(bt("moves.misc_status.terrain_disappeared"))


_HAZARDS = (StealthRock, Spikes, ToxicSpikes, StickyWeb, SteelSurge)


@register_move("tidy-up")
class TidyUpMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        events = ctx.engine.events
        cleared = False
        for side in (ctx.field.side_a, ctx.field.side_b):
            for cond in _HAZARDS:
                cleared |= side.remove(cond, events) is not None
        for b in ctx.field.all_battlers():
            cleared |= b.remove(Substitute, events) is not None
        if cleared:
            ctx.log(bt("moves.later_gen.tidying_up_complete"))
        await super().on_hit(ctx, target)


_SWAPPABLE = (Reflect, LightScreen, AuroraVeil, Safeguard, Mist, Tailwind, *_HAZARDS)


@register_move("court-change")
class CourtChangeMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        events = ctx.engine.events
        mine, theirs = ctx.user_side, ctx.field.other_side(ctx.user_side)
        swapped = False
        for cond in _SWAPPABLE:
            a, b = mine.remove(cond, events), theirs.remove(cond, events)
            if a is not None:
                theirs.add(a, events)
            if b is not None:
                mine.add(b, events)
            swapped |= a is not None or b is not None
        ctx.log(bt("moves.later_gen.court_change_swapped", user=ctx.user.name)
                if swapped else bt("common.but_failed"))


SnowscapeMove = _weather_move("snowscape", "snow")


@dataclass
class LaserFocus(Volatile):
    slug: str = "laser-focus"
    turns_left: int = 2

    async def on_modify_crit_stage(self, ctx: MoveContext, owner, stage: int) -> int | None:
        return stage + 5 if ctx.user is owner else None

    async def on_end_turn(self, ctx, owner) -> None:
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(LaserFocus, ctx.engine.events)


@dataclass
class TarShot(Volatile):
    slug: str = "tar-shot"

    async def on_modify_type_effectiveness(self, ctx: MoveContext, owner, effectiveness: float) -> float | None:
        if owner is ctx.current_target and ctx.move_type == "Fire" and effectiveness > 0:
            return effectiveness * 2
        return None


@dataclass
class SaltCured(Volatile):
    slug: str = "salt-cure"

    async def on_end_turn(self, ctx, owner) -> None:
        if owner.fainted or owner.effective_ability() == "magic-guard":
            return
        types = owner.effective_types()
        amount = max(1, owner.vitals.max_hp // (4 if ("Water" in types or "Steel" in types) else 8))
        owner.vitals.hp = max(0, owner.vitals.hp - amount)
        ctx.log(bt("moves.later_gen.owner_hurt_salt_cure", owner=owner.name, amount=amount))


@dataclass
class SyrupCoated(Volatile):
    slug: str = "syrup-bomb"
    turns_left: int = 3
    source_id: object = None

    async def on_end_turn(self, ctx, owner) -> None:
        if owner.fainted:
            return
        source = next((b for b in ctx.field.all_battlers() if b.id == self.source_id), None)
        if source is None or source.fainted:
            owner.remove(SyrupCoated, ctx.engine.events)
            return
        msg = await owner.clamp_stage(ctx, "spe", -1, from_foe=True)
        if msg:
            ctx.log(msg)
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(SyrupCoated, ctx.engine.events)


@dataclass
class GlaiveRushDrawback(Volatile):
    slug: str = "glaive-rush"

    async def on_modify_damage_taken(self, ctx: MoveContext, owner, damage: int) -> int | None:
        return damage * 2 if owner is ctx.current_target else None

    async def on_set_accuracy(self, ctx: MoveContext, owner, value: float) -> float | None:
        return float("inf") if owner is ctx.current_target else None

    async def on_prepare_hit(self, ctx: MoveContext, owner) -> None:
        owner.remove(GlaiveRushDrawback, ctx.engine.events)


@dataclass
class NoRetreatTrap(Trapped):
    slug: str = "no-retreat"


@register_move("laser-focus")
class LaserFocusMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if user.has(LaserFocus):
            ctx.log(bt("common.but_failed"))
            return
        user.add(LaserFocus(), ctx.engine.events)
        ctx.log(bt("moves.later_gen.user_concentrated", user=user.name))


@register_move("no-retreat")
class NoRetreatMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return bt("common.but_failed") if ctx.user.has(NoRetreatTrap) else None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if not user.has(NoRetreatTrap) and "Ghost" not in user.effective_types():
            user.add(NoRetreatTrap(source_id=user.id), ctx.engine.events)
            ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=user.name))


@register_move("jaw-lock")
class JawLockMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if not _hit_landed(ctx) or user.fainted or target.fainted or user.has(Trapped) or target.has(Trapped):
            return
        if "Ghost" in user.effective_types() or "Ghost" in target.effective_types():
            return
        user.add(Trapped(source_id=target.id), ctx.engine.events)
        target.add(Trapped(source_id=user.id), ctx.engine.events)
        ctx.log(bt("moves.later_gen.neither_can_switch", user=user.name, target=target.name))


@register_move("tar-shot")
class TarShotMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not target.has(TarShot):
            target.add(TarShot(), ctx.engine.events)
            ctx.log(bt("moves.later_gen.target_weaker_to_fire", target=target.name))


@register_move("magic-powder")
class MagicPowderMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.effective_types() == ["Psychic"] or target.terastallized:
            ctx.log(bt("common.but_failed"))
            return
        target.type_override = ["Psychic"]
        ctx.log(bt("moves.later_gen.target_type_changed_psychic", target=target.name))


@register_move("salt-cure")
class SaltCureMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if _hit_landed(ctx) and not target.fainted and not target.has(SaltCured):
            target.add(SaltCured(), ctx.engine.events)
            ctx.log(bt("moves.later_gen.target_salt_cured", target=target.name))


@register_move("syrup-bomb")
class SyrupBombMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if _hit_landed(ctx) and not target.fainted and not target.has(SyrupCoated):
            target.add(SyrupCoated(source_id=ctx.user.id), ctx.engine.events)
            ctx.log(bt("moves.later_gen.target_sticky_syrup", target=target.name))


@register_move("glaive-rush")
class GlaiveRushMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        user = ctx.user
        if connected and not user.fainted and not user.has(GlaiveRushDrawback):
            user.add(GlaiveRushDrawback(), ctx.engine.events)


SilkTrapMove = _protect_move("silk-trap", "silk_trap")
BurningBulwarkMove = _protect_move("burning-bulwark", "burning_bulwark")


@register_move("first-impression")
class FirstImpressionMove(FakeOutMove):
    pass


@register_move("thunderclap")
class ThunderclapMove(SuckerPunchMove):
    pass


@register_move("upper-hand")
class UpperHandMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        targets = await self.get_targets(ctx)
        if not targets:
            return None
        engine = ctx.engine
        queued = engine.will_move(targets[0])
        if queued is None:
            return bt("common.but_failed")
        spec = engine.moves.spec(queued.move_slug)
        if spec.category is MoveCategory.STATUS or spec.priority <= 0:
            return bt("common.but_failed")
        return None


@register_move("poltergeist")
class PoltergeistMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        targets = await self.get_targets(ctx)
        if targets and not targets[0].identity.held_item:
            return bt("common.but_failed")
        return None


@register_move("corrosive-gas")
class CorrosiveGasMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        item = target.identity.held_item
        if not can_take_item(ctx, target, ctx.user):
            ctx.log(bt("common.but_failed"))
            return
        lose_held_item(target, ctx, taken=True)
        ctx.log(bt("moves.later_gen.user_corroded_item", user=ctx.user.name, target=target.name, item=item))


@register_move("sparkling-aria")
class SparklingAriaMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if _hit_landed(ctx) and not target.fainted and target.vitals.status == "burn":
            target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
            ctx.log(bt("moves.later_gen.target_burn_healed", target=target.name))


@register_move("axe-kick")
class AxeKickMove(_CrashDamageMove):
    pass


@register_move("supercell-slam")
class SupercellSlamMove(_CrashDamageMove):
    pass


@register_move("steel-beam")
class SteelBeamMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        user = ctx.user
        if user.fainted or user.effective_ability() == "magic-guard":
            return
        _lose_hp(ctx, user, (user.vitals.max_hp + 1) // 2, "moves.later_gen.hurt_by_recoil")
        if user.fainted:
            ctx.log(bt("common.target_fainted", target=user.name))


def _type_burner(slug: str, burned_type: str):
    @register_move(slug)
    class _TypeBurner(BasicMove):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            return None if burned_type in ctx.user.effective_types() else bt("common.but_failed")

        async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
            await super().on_after_move(ctx, connected)
            user = ctx.user
            if not connected or user.fainted or user.terastallized or burned_type not in user.effective_types():
                return
            user.type_override = ["???" if t == burned_type else t for t in user.effective_types()]
            ctx.log(bt("moves.later_gen.user_burned_out", user=user.name, type=burned_type))
    _TypeBurner.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TypeBurner


BurnUpMove = _type_burner("burn-up", "Fire")
DoubleShockMove = _type_burner("double-shock", "Electric")


@register_move("comeuppance")
class ComeuppanceMove(MetalBurstMove):
    pass
