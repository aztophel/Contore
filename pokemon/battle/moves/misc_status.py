from __future__ import annotations
from typing import TYPE_CHECKING

import random
from dataclasses import dataclass, field, replace

from ..abilities.field_effects import Terrain
from ..ability_util import ally_blocks, weather_suppressed
from ..basic_move import BasicMove
from ..battler import Battler, _EmbargoMarker, _Ingrain, _MagnetRise, _PowerShiftMarker, _PowerSplitOverride, _PowerTrickMarker, _Telekinesis
from ..context import MoveContext
from ..fixed import modify_raw
from ..forms import effective_form_slug
from ..move import Move
from ..move_spec import WISH_HEAL
from ..registry import register_move
from ..side_conditions import AuroraVeil, LightScreen, Mist, Reflect, Safeguard, Spikes, StealthRock, StickyWeb, ToxicSpikes
from ..stats import apply_stat_change
from ..status import inflict_status
from ..text import bt
from ..types import type_effectiveness
from ..volatile import FocusEnergy, Substitute, Torment
from ..volatile_base import SmackedDown, Volatile
from .call_moves import _data
from .field_effects import _FieldMove
from pokemon.dex.stat_keys import CORE_STAGE_KEYS, STAGE_KEYS

if TYPE_CHECKING:
    from ..context import BattleContext
    from ..field import Side
    from ..context import Context


def _failed(ctx: Context) -> None:
    ctx.log(bt("common.but_failed"))


def _can_set_type(mon: Battler, ctx: Context) -> bool:
    if ctx.ruleset.number >= 5 and mon.identity.species_name in ("Arceus", "Silvally"):
        return False
    if ctx.ruleset.number == 4 and mon.effective_ability() == "multitype":
        return False
    return True


def _move_type(ctx: Context, slug: str) -> str:
    return ctx.engine.moves.get(slug).spec.type_name


def _alive_allies(ctx: MoveContext, user: Battler) -> list[Battler]:
    side = ctx.battle.field.side_of(user)
    return [b for b in side.active if b is not None and not b.fainted and b is not user]


@dataclass
class WishTracker(Volatile):
    slug: str = "wish"
    pending: dict[int, list[int]] = field(default_factory=dict)
    residual_order = (4, 0)

    def __post_init__(self) -> None:
        if self.pending is None:
            self.pending = {}

    async def on_end_turn(self, ctx: BattleContext, owner: Side) -> None:
        for slot in list(self.pending):
            self.pending[slot][0] -= 1
            if self.pending[slot][0] > 0:
                continue
            _, hp = self.pending.pop(slot)
            mon = owner.active[slot] if slot < len(owner.active) else None
            if mon is not None and not mon.fainted:
                healed = mon.heal(hp, cause=WISH_HEAL)
                if healed:
                    ctx.log(bt("moves.misc_status.wish_came_true_mon", mon=mon.name, healed=healed))


@register_move("wish")
class WishMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        side = ctx.battle.field.side_of(user)
        slot = side.active.index(user)
        tracker = side.get(WishTracker)
        if tracker is None:
            tracker = WishTracker()
            side.add(tracker, ctx.engine.events)
        if slot in tracker.pending:
            _failed(ctx)
            return
        tracker.pending[slot] = [2, user.vitals.max_hp // 2]
        ctx.log(bt("moves.misc_status.user_made_wish", user=user.name))


def _swap_atk_def_overrides(mon: Battler) -> None:
    ov = mon.get(_PowerSplitOverride)
    if ov is not None:
        a, d = ov.values.pop("atk", None), ov.values.pop("def", None)
        if a is not None:
            ov.values["def"] = a
        if d is not None:
            ov.values["atk"] = d


@register_move("power-trick")
class PowerTrickMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.get(_PowerTrickMarker) is not None:
            user.remove(_PowerTrickMarker, ctx.engine.events)
        else:
            user.add(_PowerTrickMarker(), ctx.engine.events)
        _swap_atk_def_overrides(user)
        ctx.log(bt("moves.misc_status.user_switched_attack_defense", user=user.name))


@register_move("power-shift")
class PowerShiftMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.get(_PowerShiftMarker) is not None:
            user.remove(_PowerShiftMarker, ctx.engine.events)
        else:
            user.add(_PowerShiftMarker(), ctx.engine.events)
        _swap_atk_def_overrides(user)
        ctx.log(bt("moves.misc_status.user_switched_attack_defense", user=user.name))


def _split(stats: tuple[str, ...], label: str) -> type[Move]:
    class _Split(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            user = ctx.user
            for key in stats:
                avg = (int(user._raw_stat(key)) + int(target._raw_stat(key))) // 2
                for mon in (user, target):
                    ov = mon.get(_PowerSplitOverride)
                    if ov is None:
                        ov = _PowerSplitOverride()
                        mon.add(ov, ctx.engine.events)
                    k = {"atk": "def", "def": "atk"}.get(key, key) if mon.get(_PowerTrickMarker) is not None else key
                    ov.values[k] = avg
            ctx.log(bt("moves.misc_status.user_shared_label_target", user=user.name, label=label))
    return _Split


GuardSplitMove = register_move("guard-split")(_split(("def", "spd"), "guard"))
PowerSplitMove = register_move("power-split")(_split(("atk", "spa"), "power"))


@register_move("camouflage")
class CamouflageMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user, gen = ctx.user, ctx.ruleset.number
        if gen >= 6:
            new = { "electric": "Electric", "grassy": "Grass", "misty": "Fairy", "psychic": "Psychic" }.get(ctx.field.terrain or "", "Normal")
            if user.effective_types() == [new] or not _can_set_type(user, ctx):
                _failed(ctx)
                return
        elif gen == 5:
            new = "Ground"
            if not _can_set_type(user, ctx):
                _failed(ctx)
                return
        else:
            new = "Normal"
            if user.effective_types().__contains__("Normal") or not _can_set_type(user, ctx):
                _failed(ctx)
                return
        user.type_override = [new]
        ctx.log(bt("moves.misc_status.user_transformed_into_new", user=user.name, new=new))


@register_move("conversion")
class ConversionMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user, gen = ctx.user, ctx.ruleset.number
        slugs = [s.move_slug for s in user.moves.slots]
        if gen >= 6:
            new = _move_type(ctx, slugs[0])
            if new in user.effective_types() or not _can_set_type(user, ctx):
                _failed(ctx)
                return
        else:
            banned = { 3: { "curse" }, 4: { "conversion", "curse" }, 5: { "conversion" }}[max(3, gen)]
            options = [t for t in (_move_type(ctx, s) for s in slugs if s not in banned) if t not in user.effective_types()]
            if not options or not _can_set_type(user, ctx):
                _failed(ctx)
                return
            new = random.choice(options)
        user.type_override = [new]
        ctx.log(bt("moves.misc_status.user_transformed_into_new", user=user.name, new=new))


@register_move("reflect-type")
class ReflectTypeMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        types = [t for t in target.effective_types() if t != "???"]
        if not _can_set_type(user, ctx) or not types:
            _failed(ctx)
            return
        user.type_override = list(types)
        ctx.log(bt("moves.misc_status.user_type_changed_match", user=user.name, target=target.name))


def _add_type_move(slug: str, new: str) -> type[Move]:
    @register_move(slug)
    class _AddType(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            types = list(target.effective_types())
            if new in types:
                _failed(ctx)
                return
            target.type_override = types + [new]
            ctx.log(bt("moves.misc_status.new_type_added_target", new=new, target=target.name))
    _AddType.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _AddType


ForestsCurseMove = _add_type_move("forests-curse", "Grass")
TrickOrTreatMove = _add_type_move("trick-or-treat", "Ghost")


class _GrassFieldMove(_FieldMove):
    boosts: tuple = ()
    needs_grounded: bool = False

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        targets = [b for b in ctx.battle.field.all_battlers()
                   if not b.fainted and "Grass" in b.effective_types() and (not self.needs_grounded or b.is_grounded(field=ctx.field))]
        if not targets:
            _failed(ctx)
            return
        for b in targets:
            for stat, delta in self.boosts:
                await apply_stat_change(ctx, b, stat, delta)


@register_move("flower-shield")
class FlowerShieldMove(_GrassFieldMove):
    boosts = (("def", 1),)


@register_move("rototiller")
class RototillerMove(_GrassFieldMove):
    boosts = (("atk", 1), ("spa", 1))
    needs_grounded = True


@register_move("magnetic-flux")
class MagneticFluxMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        side = ctx.battle.field.side_of(ctx.user)
        targets = [b for b in side.active if b is not None and not b.fainted and b.effective_ability() in ("plus", "minus")]
        if not targets:
            _failed(ctx)
            return
        for b in targets:
            await apply_stat_change(ctx, b, "def", 1)
            await apply_stat_change(ctx, b, "spd", 1)


@register_move("venom-drench")
class VenomDrenchMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.vitals.status not in ("poison", "bad_poison"):
            _failed(ctx)
            return
        for stat in ("atk", "spa", "spe"):
            await apply_stat_change(ctx, target, stat, -1)


@register_move("aromatic-mist")
class AromaticMistMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return _alive_allies(ctx, ctx.user)[:1]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await apply_stat_change(ctx, target, "spd", 1)


async def _residual_heal(ctx: Context, owner: Battler, message: str) -> None:
    if owner.fainted:
        return
    amount = max(1, owner.vitals.max_hp // 16)
    amount = await owner.consult_reduce("on_modify_incoming_drain", ctx, amount)
    healed = owner.heal(amount)
    if healed:
        ctx.log(bt(message, owner=owner.name, healed=healed))


@dataclass
class IngrainTick(Volatile):
    slug: str = "ingrain"
    traps_switching: bool = True
    residual_order = (7, 0)

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        await _residual_heal(ctx, owner, "moves.misc_status.ingrain_heal")


@dataclass
class AquaRing(Volatile):
    slug: str = "aqua-ring"
    residual_order = (6, 0)

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        await _residual_heal(ctx, owner, "moves.misc_status.aqua_ring_heal")


@dataclass
class MagnetRiseTick(Volatile):
    slug: str = "magnet-rise"
    turns_remaining: int = 5
    residual_order = (18, 0)

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(MagnetRiseTick, ctx.engine.events)
            owner.remove(_MagnetRise, ctx.engine.events)
            if not owner.fainted:
                ctx.log(bt("moves.misc_status.owner_electromagnetism_wore_off", owner=owner.name))


@register_move("ingrain")
class IngrainMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(IngrainTick):
            _failed(ctx)
            return
        user.add(IngrainTick(), ctx.engine.events)
        user.add(_Ingrain(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_planted_roots", user=user.name))


@register_move("aqua-ring")
class AquaRingMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(AquaRing):
            _failed(ctx)
            return
        user.add(AquaRing(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_surrounded_itself_veil", user=user.name))


@register_move("magnet-rise")
class MagnetRiseMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(MagnetRiseTick) or user.get(_Ingrain) is not None or user.has(SmackedDown) or ctx.field.gravity:
            _failed(ctx)
            return
        user.add(MagnetRiseTick(), ctx.engine.events)
        user.add(_MagnetRise(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_levitated_electromagnetism", user=user.name))


@register_move("captivate")
class CaptivateMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        pair = {ctx.user.identity.gender, target.identity.gender}
        if pair != { "male", "female" }:
            _failed(ctx)
            return
        await apply_stat_change(ctx, target, "spa", -2)


@register_move("tri-attack")
class TriAttackMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        for _ in range(ctx.hits_on_target):
            chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, 20)
            if chance and random.randint(1, 100) <= chance:
                await inflict_status(ctx, target, random.choice(["burn", "paralysis", "freeze"]))


@register_move("acupressure")
class AcupressureMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        options = [k for k in CORE_STAGE_KEYS if target.stages.get(k, 0) < 6]
        if not options:
            _failed(ctx)
            return
        await apply_stat_change(ctx, target, random.choice(options), 2)


def _swap_move(slug: str, keys: tuple[str, ...], message: str) -> type[Move]:
    @register_move(slug)
    class _Swap(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            user = ctx.user
            for k in keys:
                user.stages[k], target.stages[k] = target.stages.get(k, 0), user.stages.get(k, 0)
            ctx.log(bt(message, user=user.name))
    _Swap.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _Swap


GuardSwapMove = _swap_move("guard-swap", ("def", "spd"), "moves.misc_status.guard_swap")
PowerSwapMove = _swap_move("power-swap", ("atk", "spa"), "moves.misc_status.power_swap")
HeartSwapMove = _swap_move("heart-swap", STAGE_KEYS, "moves.misc_status.heart_swap")


@register_move("psych-up")
class PsychUpMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        for k in STAGE_KEYS:
            user.stages[k] = target.stages.get(k, 0)
        if ctx.ruleset.number >= 6:
            user.remove(FocusEnergy, ctx.engine.events)
            if target.has(FocusEnergy):
                user.add(FocusEnergy(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_copied_target_stat", user=user.name, target=target.name))


@register_move("topsy-turvy")
class TopsyTurvyMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        changed = False
        for k in STAGE_KEYS:
            v = target.stages.get(k, 0)
            if v:
                target.stages[k] = -v
                changed = True
        ctx.log(bt("moves.misc_status.all_target_stat_changes", target=target.name) if changed else bt("common.but_failed"))


@register_move("conversion-2")
class Conversion2Move(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        last = target.last_move_slug
        if not last or not _can_set_type(user, ctx):
            _failed(ctx)
            return
        attack = _move_type(ctx, last)
        mine = user.effective_types()
        options = [t for t in _data(ctx.ruleset.number)["type_order"] if (t not in mine or ctx.ruleset.number == 3) and type_effectiveness(attack, [t], ruleset=ctx.ruleset) < 1.0]
        if not options:
            _failed(ctx)
            return
        new = random.choice(options)
        user.type_override = [new]
        ctx.log(bt("moves.misc_status.user_transformed_into_new", user=user.name, new=new))


@dataclass
class Imprison(Volatile):
    slug: str = "imprison"


@register_move("imprison")
class ImprisonMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(Imprison):
            _failed(ctx)
            return
        user.add(Imprison(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_sealed_any_moves", user=user.name))


@register_move("defog")
class DefogMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        gen, user, events = ctx.ruleset.number, ctx.user, ctx.engine.events
        success = False
        if not target.has(Substitute) or (gen >= 6 and await ctx.events.first("on_bypass_substitute", ctx)):
            before = target.stages.get("eva", 0)
            await apply_stat_change(ctx, target, "eva", -1)
            success = target.stages.get("eva", 0) != before
        hazards = (StealthRock, Spikes, ToxicSpikes) + ((StickyWeb,) if gen >= 6 else ())
        field = ctx.battle.field
        tside, uside = field.side_of(target), field.side_of(user)
        for cond in (Reflect, LightScreen, AuroraVeil, Safeguard, Mist) + hazards:
            if tside.remove(cond, events) is not None and cond in hazards:
                ctx.log(bt("moves.misc_status.name_around_target_side", name=cond.__name__, target=target.name))
                success = True
        if gen >= 6:
            for cond in hazards:
                if uside.remove(cond, events) is not None:
                    ctx.log(bt("common.name_around_user_side", name=cond.__name__, user=user.name))
                    success = True
        if gen >= 8 and ctx.field.remove(Terrain, events) is not None:
            ctx.log(bt("moves.misc_status.terrain_disappeared"))
        if not success:
            _failed(ctx)


@dataclass
class EmbargoTick(Volatile):
    slug: str = "embargo"
    turns_remaining: int = 5
    residual_order = (21, 0)

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        self.turns_remaining -= 1
        marker = owner.get(_EmbargoMarker)
        if marker is not None:
            marker.turns_remaining = self.turns_remaining
        if self.turns_remaining <= 0:
            owner.remove(EmbargoTick, ctx.engine.events)
            owner.remove(_EmbargoMarker, ctx.engine.events)
            if not owner.fainted:
                ctx.log(bt("moves.misc_status.owner_can_use_items", owner=owner.name))


@register_move("embargo")
class EmbargoMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(EmbargoTick):
            _failed(ctx)
            return
        target.add(EmbargoTick(), ctx.engine.events)
        target.add(_EmbargoMarker(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.target_cant_use_items", target=target.name))


@dataclass
class TelekinesisTick(Volatile):
    slug: str = "telekinesis"
    turns_remaining: int = 3
    residual_order = (19, 0)

    async def on_end_turn(self, ctx: Context, owner: Battler) -> None:
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(TelekinesisTick, ctx.engine.events)
            owner.remove(_Telekinesis, ctx.engine.events)
            if not owner.fainted:
                ctx.log(bt("moves.misc_status.owner_freed_from_telekinesis", owner=owner.name))


@register_move("telekinesis")
class TelekinesisMove(Move):
    IMMUNE = ("Diglett", "Dugtrio", "Sandygast", "Palossand")

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if (ctx.field.gravity or target.has(TelekinesisTick) or target.identity.species_name in self.IMMUNE or effective_form_slug(target) == "gengar-mega"
                or target.has(SmackedDown) or target.get(_Ingrain) is not None):
            _failed(ctx)
            return
        target.add(TelekinesisTick(), ctx.engine.events)
        target.add(_Telekinesis(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.target_hurled_into_air", target=target.name))


@register_move("growth")
class GrowthMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        gen = ctx.ruleset.number
        if gen < 5:
            await apply_stat_change(ctx, ctx.user, "spa", 1)
            return
        amount = 2 if ctx.field.weather in ("sun", "harsh-sun") and not weather_suppressed(ctx.field) else 1
        await apply_stat_change(ctx, ctx.user, "atk", amount)
        await apply_stat_change(ctx, ctx.user, "spa", amount)


WishTracker.residual_order_gen4 = (7, 0)
IngrainTick.residual_order_gen4 = (10, 1)
AquaRing.residual_order_gen4 = (10, 2)
MagnetRiseTick.residual_order_gen4 = (10, 16)
EmbargoTick.residual_order_gen4 = (10, 18)


@register_move("secret-power")
class SecretPowerMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        terrain = ctx.field.terrain
        if terrain not in ("grassy", "misty", "psychic") or ctx.ruleset.number < 6:
            await super().on_secondary_effect(ctx, target)
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        chance = await ctx.events.reduce("on_modify_secondary_chance", ctx, 30)
        if random.randint(1, 100) > chance:
            return
        if terrain == "grassy":
            await inflict_status(ctx, target, "sleep")
        elif terrain == "misty":
            await apply_stat_change(ctx, target, "spa", -1)
        else:
            await apply_stat_change(ctx, target, "spe", -1)


@dataclass
class FollowMeActive(Volatile):
    slug: str = "follow-me"
    powder: bool = False


def _redirector(slug: str, powder: bool) -> type[Move]:
    @register_move(slug)
    class _Redirector(Move):
        async def get_targets(self, ctx: MoveContext) -> list:
            return [ctx.user]

        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            ctx.user.add(FollowMeActive(powder=powder), ctx.engine.events)
            ctx.log(bt("moves.misc_status.user_became_center_attention", user=ctx.user.name))
    _Redirector.__name__ = slug.replace("-", " ").title().replace(" ", "") + "Move"
    return _Redirector


FollowMeMove = _redirector("follow-me", False)
RagePowderMove = _redirector("rage-powder", True)


@dataclass
class HelpingHandActive(Volatile):
    slug: str = "helping-hand"
    multiplier: float = 1.5

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user:
            return None
        return modify_raw(power, int(self.multiplier * 4096))


@register_move("helping-hand")
class HelpingHandMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return _alive_allies(ctx, ctx.user)[:1]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        existing = target.get(HelpingHandActive)
        if existing is not None:
            existing.multiplier *= 1.5
        else:
            target.add(HelpingHandActive(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.user_ready_help_target", user=ctx.user.name, target=target.name))


@register_move("hold-hands")
class HoldHandsMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return _alive_allies(ctx, ctx.user)[:1]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.log(bt("moves.misc_status.user_held_hands_target", user=ctx.user.name, target=target.name))


@register_move("torment")
class TormentMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:torment"):
            return
        if target.has(Torment):
            _failed(ctx)
            return
        target.add(Torment(), ctx.engine.events)
        ctx.log(bt("moves.misc_status.target_subjected_torment", target=target.name))


@register_move("howl")
class HowlMove(BasicMove):
    async def get_targets(self, ctx: MoveContext) -> list:
        if ctx.ruleset.number < 8:
            return [ctx.user]
        return await super().get_targets(ctx)


@register_move("spite")
class SpiteMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        slug = target.last_move_slug
        slot = next((s for s in target.moves.slots if s.move_slug == slug), None) if slug else None
        if slot is None or slot.pp <= 0 or target.last_move_powered == "z":
            _failed(ctx)
            return
        amount = 4 if ctx.ruleset.number >= 4 else random.randint(2, 5)
        slot.pp = max(0, slot.pp - amount)
        ctx.log(bt("moves.gap_fill.spite_reduced", target=target.name, move=ctx.engine.moves.spec(slot.move_slug).display_name, amount=min(amount, slot.pp + amount)))


_NO_MIMIC = frozenset({
    "chatter", "mimic", "sketch", "struggle", "transform", "metronome", "me-first", "mirror-move", "nature-power",
    "assist", "copycat", "sleep-talk", "sketch", "counter", "mirror-coat", "encore", "hold-hands"
})


@register_move("mimic")
class MimicMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        slug = target.last_move_slug
        mine = [s.move_slug for s in user.moves.slots]
        if (not slug or target.last_move_powered or slug in _NO_MIMIC or slug in mine or "mimic" not in mine or user.mimic_backup is not None
                or target.is_semi_invulnerable() or slug.startswith(("max-", "g-max-"))):
            _failed(ctx)
            return
        try:
            spec = ctx.engine.moves.spec(slug)
        except KeyError:
            _failed(ctx)
            return
        index = mine.index("mimic")
        old = user.moves.slots[index]
        user.mimic_backup = (index, old)
        pp = spec.pp if ctx.ruleset.number >= 5 else min(5, spec.pp)
        user.moves.slots[index] = replace(old, move_slug=slug, pp=pp, max_pp=pp)
        ctx.log(bt("moves.gap_fill.mimic_learned", user=user.name, move=spec.display_name))


@register_move("sketch")
class SketchMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        slug = target.last_move_slug
        mine = [s.move_slug for s in user.moves.slots]
        if not slug or target.last_move_powered or slug in ("sketch", "struggle", "chatter") or slug in mine and slug != "sketch" or "sketch" not in mine:
            _failed(ctx)
            return
        try:
            spec = ctx.engine.moves.spec(slug)
        except KeyError:
            _failed(ctx)
            return
        index = mine.index("sketch")
        user.moves.slots[index] = replace(user.moves.slots[index], move_slug=slug, pp=spec.pp, max_pp=spec.pp)
        ctx.log(bt("moves.gap_fill.sketched", user=user.name, move=spec.display_name))


@register_move("speed-swap")
class SpeedSwapMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        mine, theirs = int(user._raw_stat("spe")), int(target._raw_stat("spe"))
        user.ensure(_PowerSplitOverride, _PowerSplitOverride).values["spe"] = theirs
        target.ensure(_PowerSplitOverride, _PowerSplitOverride).values["spe"] = mine
        ctx.log(bt("moves.gap_fill.speeds_swapped", user=user.name, target=target.name))


@register_move("spotlight")
class SpotlightMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        target.add(FollowMeActive(), ctx.engine.events)
        ctx.log(bt("moves.gap_fill.spotlight", target=target.name))
