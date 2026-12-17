# TODO: move these into proper files

from __future__ import annotations
from typing import TYPE_CHECKING

import random

from ..ability import Ability
from ..ability_util import attacker_breaks_mold, makes_contact
from ..fixed import modify_raw
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..text import bt
from .field_effects import get_raw_weather, set_terrain, set_weather, terrain_duration
from .type_conversion import _type_convert

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext, MoveContext

_STATS = ("atk", "def", "spa", "spd", "spe")


async def _boost(ctx, owner: Battler, stat: str, amount: int, *, from_foe: bool = False) -> None:
    msg = await owner.clamp_stage(ctx, stat, amount, from_foe=from_foe)
    if msg:
        ctx.log(msg)


def _mtype(ctx: MoveContext) -> str:
    return ctx.move_type or ctx.move.spec.type_name


def _hit_target(ctx: MoveContext, owner: Battler) -> bool:
    return owner in ctx.targets and owner is not ctx.user


def _allies(ctx, owner: Battler) -> list[Battler]:
    side = ctx.field.side_of(owner)
    return [b for b in side.active if b is not None and b is not owner and not b.fainted]


# --- type-boosting abilities ---------------------------------------------------------------------------------------------

def _boost_type(slug: str, type_name: str, numerator: int, display: str):
    @register_ability(slug)
    class _TypeBoost(Ability):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is ctx.user and _mtype(ctx) == type_name:
                n = 5325 if (slug == "transistor" and ctx.ruleset.number >= 9) else numerator
                return modify_raw(power, n)
            return None
    _TypeBoost.__name__ = display
    return _TypeBoost


_boost_type("steelworker", "Steel", 6144, "Steelworker")
_boost_type("dragons-maw", "Dragon", 6144, "DragonsMaw")
_boost_type("transistor", "Electric", 6144, "Transistor")
_boost_type("rocky-payload", "Rock", 6144, "RockyPayload")
Galvanize = _type_convert("galvanize", "Galvanize")


@register_ability("steely-spirit")
class SteelySpirit(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if _mtype(ctx) != "Steel" or not (ctx.user is owner or ctx.user in _allies(ctx, owner)):
            return None
        return modify_raw(power, 6144)


@register_ability("water-bubble")
class WaterBubble(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        return modify_raw(power, 8192) if owner is ctx.user and _mtype(ctx) == "Water" else None

    async def on_source_base_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is ctx.current_target and _mtype(ctx) == "Fire" and not attacker_breaks_mold(ctx):
            return modify_raw(power, 2048)
        return None

    async def on_status_immunity(self, ctx, owner: Battler, status: str) -> bool | None:
        return True if status == "burn" and not attacker_breaks_mold(ctx) else None


@register_ability("punk-rock")
class PunkRock(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is ctx.user and MoveFlag.SOUND in ctx.move.spec.flags:
            return modify_raw(power, 5325)
        return None

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner in ctx.targets and MoveFlag.SOUND in ctx.move.spec.flags and not attacker_breaks_mold(ctx):
            return damage // 2
        return None


@register_ability("liquid-voice")
class LiquidVoice(Ability):
    async def on_modify_move_type(self, ctx: MoveContext, owner: Battler, move_type: str) -> str | None:
        return "Water" if owner is ctx.user and MoveFlag.SOUND in ctx.move.spec.flags else None


@register_ability("long-reach")
class LongReach(Ability):
    pass  # makes_contact() checks for it


@register_ability("supreme-overlord")
class SupremeOverlord(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or owner.side is None:
            return None
        fallen = min(5, sum(1 for b in owner.side.roster if b.fainted and b is not owner))
        return modify_raw(power, (4096, 4506, 4915, 5325, 5734, 6144)[fallen]) if fallen else None


@register_ability("stakeout")
class Stakeout(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return value * 2 if owner is ctx.user and ctx.current_target is not None and ctx.current_target.turns_active == 0 else None

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return value * 2 if owner is ctx.user and ctx.current_target is not None and ctx.current_target.turns_active == 0 else None


def _ruin(slug: str, hook: str, user_side: bool):
    @register_ability(slug)
    class _Ruin(Ability):
        pass

    async def handler(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        holder = ctx.user if user_side else ctx.current_target
        if holder is None or holder is owner or holder.effective_ability() == slug:
            return None
        return int(value * 0.75)
    setattr(_Ruin, hook, handler)
    return _Ruin


_ruin("tablets-of-ruin", "on_modify_atk_any", True)
_ruin("vessel-of-ruin", "on_modify_spa_any", True)
_ruin("sword-of-ruin", "on_modify_def_any", False)
_ruin("beads-of-ruin", "on_modify_spd_any", False)


@register_ability("gorilla-tactics")
class GorillaTactics(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return int(value * 1.5) if owner is ctx.user and ctx.move.category is MoveCategory.PHYSICAL else None


# --- weather / terrain engines and paradox abilities ----------------------------------------------------------------------------

@register_ability("orichalcum-pulse")
class OrichalcumPulse(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        message = set_weather(ctx.field, "sun", owner, 5)
        if message:
            ctx.log(message)

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner is ctx.user and get_raw_weather(ctx.field) == "sun" and ctx.move.category is MoveCategory.PHYSICAL:
            return modify_raw(value, 5461)
        return None


@register_ability("hadron-engine")
class HadronEngine(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if set_terrain(ctx.field, "electric", terrain_duration(owner)):
            ctx.log(bt("terrain.start.electric"))

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner is ctx.user and ctx.field.terrain == "electric" and ctx.move.category is MoveCategory.SPECIAL:
            return modify_raw(value, 5461)
        return None


def _paradox(slug: str, source: str):
    """Protosynthesis (sun) and Quark Drive (Electric Terrain): the highest stat is boosted while active."""
    def best_stat(owner: Battler) -> str:
        return max(_STATS, key=lambda s: owner.stat_unmodified(s) if s != "hp" else 0)

    def active_source(ctx, owner: Battler) -> bool:
        wanted = get_raw_weather(ctx.field) == "sun" if source == "sun" else ctx.field.terrain == "electric"
        return wanted or owner.paradox_booster

    @register_ability(slug)
    class _Paradox(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            await self._refresh(ctx, owner)

        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            await self._refresh(ctx, owner)

        async def _refresh(self, ctx, owner: Battler) -> None:
            if owner.fainted:
                return
            if owner.paradox_stat is None:
                if get_raw_weather(ctx.field) == "sun" if source == "sun" else ctx.field.terrain == "electric":
                    owner.paradox_stat, owner.paradox_booster = best_stat(owner), False
                    ctx.log(bt("abilities.gap_fill.paradox_active", owner=owner.name, stat=owner.paradox_stat))
                elif owner.effective_item() == "Booster Energy":
                    from ..ability_util import lose_held_item
                    owner.paradox_stat, owner.paradox_booster = best_stat(owner), True
                    lose_held_item(owner, ctx)
                    ctx.log(bt("abilities.gap_fill.booster_energy", owner=owner.name, stat=owner.paradox_stat))
            elif not owner.paradox_booster and not (get_raw_weather(ctx.field) == "sun" if source == "sun" else ctx.field.terrain == "electric"):
                owner.paradox_stat = None
                ctx.log(bt("abilities.gap_fill.paradox_ended", owner=owner.name))

        async def on_switch_out(self, ctx, owner: Battler) -> None:
            owner.paradox_stat, owner.paradox_booster = None, False

    def hook(stat: str, mult_num: int):
        async def handler(self, ctx, owner: Battler, value: int) -> int | None:
            if owner.paradox_stat != stat:
                return None
            attacker_stat = (stat in ("atk", "spa")) and owner is ctx.user
            defender_stat = (stat in ("def", "spd")) and getattr(ctx, "current_target", None) is owner
            if stat == "spe" or attacker_stat or defender_stat:
                return modify_raw(value, mult_num)
            return None
        return handler

    for stat in _STATS:
        setattr(_Paradox, f"on_modify_{stat}", hook(stat, 6144 if stat == "spe" else 5325))
    return _Paradox


_paradox("protosynthesis", "sun")
_paradox("quark-drive", "terrain")


@register_ability("surge-surfer")
class SurgeSurfer(Ability):
    async def on_modify_spe(self, ctx, owner: Battler, value: int) -> int | None:
        return value * 2 if ctx.field.terrain == "electric" else None


# --- priority, accuracy and protection abilities -----------------------------------------------------------------------------------

@register_ability("triage")
class Triage(Ability):
    async def on_modify_priority(self, ctx: MoveContext, owner: Battler, priority: int) -> int | None:
        from ..moves.call_moves import _data
        spec = ctx.move.spec
        if owner is ctx.user and (spec.slug in _data(ctx.ruleset.number)["heal"] or (spec.drain or 0) > 0 or (spec.healing or 0) > 0):
            return priority + 3
        return None


@register_ability("quick-draw")
class QuickDraw(Ability):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        if owner is ctx.user and ctx.move.category is not MoveCategory.STATUS and random.random() < 0.3:
            ctx.log(bt("abilities.gap_fill.quick_draw", owner=owner.name))
            return 0.1
        return None


@register_ability("unseen-fist")
class UnseenFist(Ability):
    pass  # ProtectionActive.on_try_hit looks for it


@register_ability("guard-dog")
class GuardDog(Ability):
    pass  # Intimidate raises the Attack of a Guard Dog Pokémon instead


def _priority_block(slug: str):
    @register_ability(slug)
    class _Block(Ability):
        async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
            target = ctx.current_target
            if target is None or ctx.user is target or ctx.user in ctx.field.side_of(owner).active or attacker_breaks_mold(ctx):
                return None
            if target is not owner and target not in _allies(ctx, owner):
                return None
            if ctx.move.spec.priority <= 0:
                return None
            ctx.log(bt("abilities.gap_fill.priority_blocked", owner=owner.name, ability=slug.replace("-", " ").title()))
            return True
    return _Block


for _slug in ("dazzling", "queenly-majesty", "armor-tail"):
    _priority_block(_slug)


@register_ability("shadow-shield")
class ShadowShield(Ability):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if ctx.fixed_damage or owner not in ctx.targets or attacker_breaks_mold(ctx) or owner.vitals.hp != owner.vitals.max_hp:
            return None
        return damage // 2


@register_ability("power-spot")
class PowerSpot(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        return modify_raw(power, 5325) if ctx.user in _allies(ctx, owner) else None


@register_ability("battery")
class Battery(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if ctx.user in _allies(ctx, owner) and ctx.move.category is MoveCategory.SPECIAL:
            return modify_raw(power, 5325)
        return None


# --- reactions to being hit ----------------------------------------------------------------------------------------------------

@register_ability("stamina")
class Stamina(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _hit_target(ctx, owner) and damage > 0:
            await _boost(ctx, owner, "def", 1)


@register_ability("water-compaction")
class WaterCompaction(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _hit_target(ctx, owner) and damage > 0 and _mtype(ctx) == "Water":
            await _boost(ctx, owner, "def", 2)


@register_ability("steam-engine")
class SteamEngine(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _hit_target(ctx, owner) and damage > 0 and _mtype(ctx) in ("Fire", "Water"):
            await _boost(ctx, owner, "spe", 6)


@register_ability("thermal-exchange")
class ThermalExchange(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _hit_target(ctx, owner) and damage > 0 and _mtype(ctx) == "Fire":
            await _boost(ctx, owner, "atk", 1)

    async def on_status_immunity(self, ctx, owner: Battler, status: str) -> bool | None:
        return True if status == "burn" and not attacker_breaks_mold(ctx) else None


@register_ability("fluffy")
class Fluffy(Ability):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if ctx.fixed_damage or owner not in ctx.targets or attacker_breaks_mold(ctx):
            return None
        if makes_contact(ctx):
            damage //= 2
        if _mtype(ctx) == "Fire":
            damage *= 2
        return damage


@register_ability("ice-scales")
class IceScales(Ability):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if ctx.fixed_damage or owner not in ctx.targets or attacker_breaks_mold(ctx) or ctx.move.category is not MoveCategory.SPECIAL:
            return None
        return damage // 2


@register_ability("purifying-salt")
class PurifyingSalt(Ability):
    async def on_status_immunity(self, ctx, owner: Battler, status: str) -> bool | None:
        return True if not attacker_breaks_mold(ctx) else None

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner in ctx.targets and _mtype(ctx) == "Ghost" and not attacker_breaks_mold(ctx):
            return damage // 2
        return None


@register_ability("electromorphosis")
class Electromorphosis(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..moves.volatile_moves import Charge
        if _hit_target(ctx, owner) and damage > 0 and not owner.has(Charge):
            owner.add(Charge(), ctx.engine.events)
            ctx.log(bt("abilities.gap_fill.charged", owner=owner.name))


@register_ability("wind-power")
class WindPower(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..moves.volatile_moves import Charge
        if _hit_target(ctx, owner) and MoveFlag.WIND in ctx.move.spec.flags and not owner.has(Charge):
            owner.add(Charge(), ctx.engine.events)
            ctx.log(bt("abilities.gap_fill.charged", owner=owner.name))


@register_ability("cotton-down")
class CottonDown(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if not (_hit_target(ctx, owner) and damage > 0):
            return
        for other in ctx.field.all_battlers():
            if other is not owner and not other.fainted:
                await _boost(ctx, other, "spe", -1, from_foe=True)


@register_ability("tangling-hair")
class TanglingHair(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _hit_target(ctx, owner) and damage > 0 and makes_contact(ctx):
            await _boost(ctx, ctx.user, "spe", -1, from_foe=True)


@register_ability("toxic-chain")
class ToxicChain(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..status import inflict_status
        if owner is not ctx.user or ctx.move.category is MoveCategory.STATUS or random.random() >= 0.3:
            return
        for target in ctx.targets:
            if target is not owner and not target.fainted and target.vitals.hp > 0:
                await inflict_status(ctx, target, "bad_poison")


@register_ability("toxic-debris")
class ToxicDebris(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..side_conditions import ToxicSpikes
        if not (_hit_target(ctx, owner) and damage > 0 and ctx.move.category is MoveCategory.PHYSICAL):
            return
        side = ctx.field.other_side(ctx.field.side_of(owner))
        existing = side.get(ToxicSpikes)
        if existing is None:
            side.add(ToxicSpikes(layers=1), ctx.engine.events)
        elif existing.layers < 2:
            existing.layers += 1
        else:
            return
        ctx.log(bt("abilities.gap_fill.toxic_debris", owner=owner.name))


@register_ability("perish-body")
class PerishBody(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..volatile import PerishSong
        user = ctx.user
        if not (_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx)) or owner.has(PerishSong) and user.has(PerishSong):
            return
        ctx.log(bt("abilities.gap_fill.perish_body", owner=owner.name))
        for mon in (owner, user):
            if not mon.has(PerishSong):
                mon.add(PerishSong(), ctx.engine.events)


@register_ability("wandering-spirit")
class WanderingSpirit(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..moves.ability_moves import _give_ability
        user = ctx.user
        if not (_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx)):
            return
        mine, theirs = owner.identity.ability_slug, user.identity.ability_slug
        if mine == theirs or theirs in ("wonder-guard", "illusion", "multitype", "stance-change", "zen-mode", "schooling", "disguise"):
            return
        await _give_ability(ctx, owner, theirs)
        await _give_ability(ctx, user, mine)
        ctx.log(bt("abilities.gap_fill.wandering_spirit", owner=owner.name, user=user.name))


@register_ability("lingering-aroma")
class LingeringAroma(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        from ..moves.ability_moves import _give_ability
        user = ctx.user
        if (_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx) and user.identity.ability_slug not in ("lingering-aroma", "wonder-guard", "multitype")):
            await _give_ability(ctx, user, "lingering-aroma")


@register_ability("berserk")
class Berserk(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if _hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage:
            await _boost(ctx, owner, "spa", 1)


@register_ability("anger-shell")
class AngerShell(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if _hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage:
            for stat, amount in (("atk", 1), ("spa", 1), ("spe", 1), ("def", -1), ("spd", -1)):
                await _boost(ctx, owner, stat, amount)


def _after_hit_field(slug: str, kind: str, terrain: bool):
    @register_ability(slug)
    class _FieldOnHit(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if not (_hit_target(ctx, owner) and damage > 0) or owner.fainted:
                return
            if terrain:
                if set_terrain(ctx.field, kind, terrain_duration(owner)):
                    ctx.log(bt(f"terrain.start.{kind}"))
            else:
                message = set_weather(ctx.field, kind, owner, 5)
                if message:
                    ctx.log(message)
    return _FieldOnHit


_after_hit_field("sand-spit", "sand", False)
_after_hit_field("seed-sower", "grassy", True)


@register_ability("emergency-exit")
@register_ability("wimp-out")
class EmergencyExit(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if (_hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage
                and owner.side is not None and owner.side.alive_bench() and ctx.engine._pending_pivot is None):
            ctx.log(bt("abilities.gap_fill.emergency_exit", owner=owner.name))
            ctx.engine._pending_pivot = {"user": owner, "kind": "switch"}


# --- reactions to knocking something out ----------------------------------------------------------------------------------------

def _ko_boost(slug: str, stat: str | None):
    @register_ability(slug)
    class _KoBoost(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if owner is not ctx.user or not any(t.fainted for t in ctx.targets):
                return
            chosen = stat or max(_STATS[:5], key=lambda s: owner.stat_unmodified(s))
            await _boost(ctx, owner, chosen, 1)
    return _KoBoost


_ko_boost("beast-boost", None)
_ko_boost("chilling-neigh", "atk")
_ko_boost("grim-neigh", "spa")


# --- switch-in abilities -------------------------------------------------------------------------------------------------------

def _once_per_battle(slug: str, stat: str, amount: int):
    @register_ability(slug)
    class _OnceBoost(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            if slug in owner.used_once_abilities:
                return
            owner.used_once_abilities.add(slug)
            await _boost(ctx, owner, stat, amount)
    return _OnceBoost


_once_per_battle("intrepid-sword", "atk", 1)
_once_per_battle("dauntless-shield", "def", 1)


@register_ability("screen-cleaner")
class ScreenCleaner(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        from ..side_conditions import AuroraVeil, LightScreen, Reflect
        removed = False
        for side in (ctx.field.side_a, ctx.field.side_b):
            for kind in (Reflect, LightScreen, AuroraVeil):
                if side.get(kind) is not None:
                    side.remove(kind, ctx.engine.events)
                    removed = True
        if removed:
            ctx.log(bt("abilities.gap_fill.screen_cleaner", owner=owner.name))


@register_ability("curious-medicine")
class CuriousMedicine(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if "curious-medicine" in owner.used_once_abilities:
            return
        owner.used_once_abilities.add("curious-medicine")
        for ally in _allies(ctx, owner):
            if any(ally.stages.values()):
                for key in ally.stages:
                    ally.stages[key] = 0
                ctx.log(bt("abilities.gap_fill.curious_medicine", owner=owner.name, ally=ally.name))


@register_ability("supersweet-syrup")
class SupersweetSyrup(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if "supersweet-syrup" in owner.used_once_abilities:
            return
        owner.used_once_abilities.add("supersweet-syrup")
        for foe in ctx.field.other_side(ctx.field.side_of(owner)).active:
            if foe is not None and not foe.fainted:
                await _boost(ctx, foe, "eva", -1, from_foe=True)


@register_ability("hospitality")
class Hospitality(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        for ally in _allies(ctx, owner):
            healed = ally.heal(max(1, ally.vitals.max_hp // 4))
            if healed:
                ctx.log(bt("abilities.gap_fill.hospitality", owner=owner.name, ally=ally.name))


@register_ability("anticipation")
class Anticipation(Ability):
    pass  # only ever shows a message in the games


@register_ability("mycelium-might")
class MyceliumMight(Ability):
    async def on_fractional_priority(self, ctx: MoveContext, owner: Battler, bonus: float, priority: int) -> float | None:
        return -0.1 if owner is ctx.user and ctx.move.category is MoveCategory.STATUS else None


@register_ability("good-as-gold")
class GoodAsGold(Ability):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if (ctx.current_target is owner and ctx.user is not owner and ctx.move.category is MoveCategory.STATUS
                and not attacker_breaks_mold(ctx)):
            ctx.log(bt("abilities.gap_fill.good_as_gold", owner=owner.name))
            return True
        return None


@register_ability("mirror-armor")
class MirrorArmor(Ability):
    async def on_stat_drop_immunity(self, ctx, owner: Battler, key: str) -> bool | None:
        source = getattr(ctx, "user", None)
        if source is None or source is owner or source.fainted or attacker_breaks_mold(ctx) or getattr(ctx, "mirror_armor_active", False):
            return None
        ctx.mirror_armor_active = True
        try:
            ctx.log(bt("abilities.gap_fill.mirror_armor", owner=owner.name))
            msg = await source.clamp_stage(ctx, key, owner.incoming_drop or -1, from_foe=True)
            if msg:
                ctx.log(msg)
        finally:
            ctx.mirror_armor_active = False
        return True
