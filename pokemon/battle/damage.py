from __future__ import annotations

import dataclasses
import math
import random

from .ability_util import attacker_breaks_mold
from .battler import Battler, _Ingrain, _Telekinesis
from .context import MoveContext
from .fixed import chain_mod, modify_raw
from .gimmicks import stab_multiplier, tera_power_floor
from .fixed import modify as _modify
from .move import Move
from .move_spec import DRAIN_HEAL, MoveCategory, MoveFlag, MoveSpec, MoveTarget, bypasses_substitute_move
from .side_conditions import LuckyChant, screen_mult
from .types import single_type_effectiveness, type_effectiveness
from .volatile import FocusEnergy, Substitute
from .volatile_base import EndureActive, SmackedDown, negates_type_immunity
from ..dex.items_repo import TYPE_BOOST_ITEMS
from .text import bt, bt_join

_ALWAYS_CRIT_MOVES = frozenset({ "storm-throw", "frost-breath" })
_PSYSHOCK_FAMILY = frozenset({ "psyshock", "psystrike", "secret-sword" })
_THAWS_FROZEN_TARGET = frozenset({ "scald", "steam-eruption", "scorching-sands", "matcha-gotcha" })


_LEGACY_BOOST_TABLE = (1, 4 / 3, 5 / 3, 2, 7 / 3, 8 / 3, 3)


_GEN2_CRIT_TABLE = (0, 17, 32, 64, 85, 128)


_GEN1_STAGE_TABLE = (25, 28, 33, 40, 50, 66, 100, 150, 200, 250, 300, 350, 400)
_GEN34_ACCURACY_TABLE = (33, 36, 43, 50, 60, 75, 100, 133, 166, 200, 233, 266, 300)

_GEN1_RESIST_FIRST = frozenset((a, r, w) for a, rs, ws in (
    ("Water", "Water Grass", "Ground"), ("Fire", "Fire Water", "Bug"), ("Grass", "Grass Fire", "Ground"),
    ("Grass", "Grass Fire Bug Poison", "Rock"), ("Electric", "Electric Grass", "Flying"),
    ("Ground", "Grass Bug", "Rock Poison"), ("Ice", "Ice Water", "Grass Ground Flying Dragon"),
    ("Psychic", "Psychic", "Fighting Poison"), ("Fighting", "Poison Flying Psychic Bug", "Rock Ice"),
    ("Poison", "Poison Ground", "Bug"), ("Flying", "Electric", "Fighting Bug Grass"),
    ("Bug", "Fire", "Grass Psychic Poison"), ("Bug", "Fighting Flying", "Psychic Poison"), ("Bug", "Ghost", "Poison"),
    ("Rock", "Fighting Ground", "Flying Bug Ice")) for r in rs.split() for w in ws.split()
)
_GEN2_RESIST_FIRST = frozenset((a, r, w) for a, rs, ws in (
    ("Fire", "Fire Water", "Grass Ice Bug Steel"), ("Fire", "Rock Dragon", "Steel"),
    ("Water", "Water Grass", "Ground Rock"), ("Water", "Grass", "Ground Rock"), ("Electric", "Electric Grass", "Flying"),
    ("Grass", "Fire", "Water Ground Rock"), ("Grass", "Grass Poison", "Ground Rock"), ("Grass", "Flying Bug", "Rock"),
    ("Ice", "Water", "Grass Ground Flying Dragon"), ("Ice", "Ice", "Ground Flying Dragon"),
    ("Fighting", "Poison Flying Psychic Bug", "Rock Dark Steel"), ("Ground", "Grass", "Poison Rock Steel"),
    ("Ground", "Bug", "Rock Steel"), ("Flying", "Electric", "Grass Fighting Bug"),
    ("Bug", "Fire", "Grass Psychic Dark"), ("Bug", "Fighting Poison Flying", "Psychic Dark"), ("Bug", "Ghost", "Dark"),
    ("Rock", "Fighting Ground", "Flying Bug"), ("Ghost", "Dark Steel", "Ghost"), ("Dark", "Fighting", "Psychic Ghost"),
    ("Steel", "Fire Water Electric", "Ice Rock")) for r in rs.split() for w in ws.split()
)


async def _gen1_check_accuracy(ctx: MoveContext, move: Move, target: Battler) -> bool:
    spec = move.spec
    if spec.always_hits or spec.accuracy is None:
        return True
    if await ctx.events.first("on_check_accuracy", ctx):
        return True
    accuracy = spec.accuracy * 255 // 100
    if not await ctx.events.first("on_ignore_accuracy_boost", ctx):
        boost = max(-6, min(6, ctx.user.stages.get("acc", 0)))
        accuracy = accuracy * _GEN1_STAGE_TABLE[boost + 6] // 100
    if not move.ignores_evasion() and not await ctx.events.first("on_ignore_evasion", ctx):
        boost = max(-6, min(6, target.stages.get("eva", 0)))
        accuracy = accuracy * _GEN1_STAGE_TABLE[6 - boost] // 100
    accuracy = max(1, min(255, accuracy))
    if spec.target is MoveTarget.USER:
        accuracy += 1
    return random.randrange(256) < accuracy


async def check_accuracy(ctx: MoveContext, move: Move, target: Battler) -> bool:
    spec = move.spec
    if ctx.ruleset.mechanics.accuracy_256_scale:
        if spec.is_ohko and await target.stat_async("spe", ctx) > await ctx.user.stat_async("spe", ctx):
            return False
        return await _gen1_check_accuracy(ctx, move, target)

    if spec.is_ohko:
        if target.identity.level > ctx.user.identity.level:
            return False
        if await ctx.events.first("on_check_accuracy", ctx):
            return True
        if await ctx.events.reduce("on_set_accuracy", ctx, 30.0) == float("inf"):
            return True
        base = 30.0
        if move.slug == "sheer-cold" and ctx.ruleset.number >= 7 and "Ice" not in ctx.user.effective_types():
            base = 20.0
        accuracy = base + ctx.user.identity.level - target.identity.level
        return random.random() * 100 <= accuracy

    if target.get(_Telekinesis) is not None:
        return True
    if spec.slug == "toxic" and ctx.ruleset.number >= 6 and "Poison" in ctx.user.effective_types():
        return True
    accuracy = await compute_accuracy(ctx, move, target)
    if accuracy is None:
        return True
    return random.random() * 100 <= accuracy


async def _legacy_accuracy(ctx: MoveContext, move: Move, target: Battler, accuracy: float) -> float | None:
    simple = lambda mon: ctx.ruleset.number == 4 and mon.identity.ability_slug == "simple"
    stage = 0
    if not await ctx.events.first("on_ignore_accuracy_boost", ctx):
        stage = max(-6, min(6, ctx.user.stages.get("acc", 0) * (2 if simple(ctx.user) else 1)))
    if not move.ignores_evasion() and not await ctx.events.first("on_ignore_evasion", ctx):
        stage -= max(-6, min(6, target.stages.get("eva", 0) * (2 if simple(target) else 1)))
    stage = max(-6, min(6, stage))
    if stage:
        accuracy = int(accuracy) * _GEN34_ACCURACY_TABLE[stage + 6] // 100
    accuracy = await ctx.events.reduce("on_set_accuracy", ctx, accuracy)
    if accuracy == float("inf"):
        return None
    modifier = await ctx.events.reduce("on_accuracy_modifier", ctx, 4096)
    if ctx.field.gravity:
        modifier = chain_mod(modifier, 6840)
    if modifier != 4096 and accuracy == int(accuracy) and accuracy >= 0:
        accuracy = (int(accuracy * modifier) + 2047) // 4096
    return accuracy


async def compute_accuracy(ctx: MoveContext, move: Move, target: Battler) -> float | None:
    spec = move.spec
    if spec.always_hits or spec.accuracy is None:
        return None
    if await ctx.events.first("on_check_accuracy", ctx):
        return None

    accuracy = float(spec.accuracy)
    accuracy = await move.on_modify_accuracy(ctx, target, accuracy) or accuracy
    if accuracy == float("inf"):
        return None

    if ctx.ruleset.number <= 4:
        return await _legacy_accuracy(ctx, move, target, accuracy)

    accuracy = await ctx.events.reduce("on_set_accuracy", ctx, accuracy)
    if accuracy == float("inf"):
        return None
    modifier = await ctx.events.reduce("on_accuracy_modifier", ctx, 4096)
    if ctx.field.gravity:
        modifier = chain_mod(modifier, 6840)
    accuracy = modify_raw(int(accuracy), int(modifier))

    boost = 0
    if not await ctx.events.first("on_ignore_accuracy_boost", ctx):
        boost = max(-6, min(6, ctx.user.stages.get("acc", 0)))
    if not move.ignores_evasion() and not await ctx.events.first("on_ignore_evasion", ctx):
        boost = max(-6, min(6, boost - max(-6, min(6, target.stages.get("eva", 0)))))
    if boost > 0:
        accuracy = accuracy * (3 + boost) // 3
    elif boost < 0:
        accuracy = accuracy * 3 // (3 - boost)

    return accuracy


async def _resolve_hit_count(ctx: MoveContext, move: Move) -> tuple[int, bool]:
    spec = move.spec
    forced = await move.on_hit_count(ctx)
    if forced is not None:
        return forced, False
    min_hits, max_hits = spec.min_hits, spec.max_hits

    if min_hits != max_hits:
        overridden = await ctx.events.first("on_modify_hits", ctx, min_hits, max_hits)
        if overridden is not None:
            min_hits, max_hits = overridden

    if min_hits == max_hits:
        n_hits = min_hits
    elif min_hits == 2 and max_hits == 5:
        weights = [3, 3, 1, 1] if ctx.ruleset.number <= 4 else [35, 35, 15, 15]
        n_hits = random.choices([2, 3, 4, 5], weights=weights)[0]
    else:
        n_hits = random.randint(min_hits, max_hits)

    pb_active = False
    if n_hits == 1 and ctx.user.effective_ability() == "parental-bond":
        pb = ctx.engine.abilities.get("parental-bond")
        if pb.applies(ctx, ctx.user):
            n_hits, pb_active = 2, True
    return n_hits, pb_active




def _damage_roll() -> int:
    return random.randint(85, 100)


async def _early_damage(
    ctx: MoveContext, spec: MoveSpec, user: Battler, target: Battler, move: Move, move_type: str, *,
    power: int, atk: int, dfe: int, is_crit: bool, stab: float, eff: float, weather_mult: float,
    bypasses_screens: bool, gen: int
) -> int:
    physical = spec.category is MoveCategory.PHYSICAL
    ak, dk = ("atk", "def") if physical else ("spa", "spd")
    level = user.identity.level
    if is_crit and (gen == 1 or user.stages.get(ak, 0) <= target.stages.get(dk, 0)):
        atk = int(await user.stat_async(ak, ctx, ignore_stages=True))
        dfe = max(1, int(await target.stat_async(dk, ctx, ignore_stages=True)))
    if gen == 1 and is_crit:
        level *= 2
    if gen == 2 and user.vitals.status == "burn" and physical and not is_crit:
        atk = max(1, atk // 2)
    if not (is_crit or bypasses_screens) and screen_mult(ctx.target_side(target), spec.category.value, is_crit=False, bypasses_screens=False) != 1.0:
        dfe *= 2
    if atk >= 256 or dfe >= 256:
        atk, dfe = max(1, (atk // 4) % 256), max(1, (dfe // 4) % 256)

    d = (((2 * level) // 5 + 2) * power * atk) // dfe // 50
    if gen == 2:
        if TYPE_BOOST_ITEMS.get(user.effective_item()) == move_type:
            d = d * 110 // 100
        if is_crit:
            d *= 2
    d = min(997, d) + 2
    if gen == 2:
        if weather_mult != 1.0:
            d = d * int(weather_mult * 10) // 10
        d = int(await ctx.events.reduce("on_modify_damage_phase2", ctx, d))
    d = d + d // 2 if stab == 1.5 else _modify(d, stab)
    d = _early_type_damage(ctx, d, move_type, target, eff, gen)
    if d == 0:
        return 0
    if d > 1:
        d = d * random.randint(217, 255) // 255

    d = int(await ctx.events.reduce("on_modify_damage", ctx, d))
    return max(1, d)


def _early_type_damage(ctx: MoveContext, d: int, move_type: str, target: Battler, eff: float, gen: int) -> int:
    types = [t for t in target.effective_types() if t != "Typeless"]
    if move_type == "Ground" and "Flying" in types and target.is_grounded(types, ctx.field):
        types.remove("Flying")
    mults = [(t, single_type_effectiveness(move_type, t, ruleset=ctx.ruleset)) for t in dict.fromkeys(types)]
    if math.prod(m for _, m in mults) != eff:
        mults = [("", eff)]
    resist_first = _GEN1_RESIST_FIRST if gen == 1 else _GEN2_RESIST_FIRST
    mults.sort(key=lambda m: m[1])
    if len(mults) == 2 and mults[0][1] < 1 < mults[1][1] and (move_type, mults[0][0], mults[1][0]) not in resist_first:
        mults.reverse()
    for _, mult in mults:
        d = d * int(mult * 10) // 10
        if d == 0:
            if gen == 1:
                return 0
            d = 1
    return d


async def _legacy_damage(ctx: MoveContext, spec: MoveSpec, user: Battler, target: Battler, *, base: int, power_mult: float, is_crit: bool, stab: float,
                         eff: float, weather_mult: float, scr_mult: float, gen: int) -> int:
    d = base
    if (user.vitals.status == "burn" and d and spec.category is MoveCategory.PHYSICAL
            and not await user.consult_first("on_negates_burn_penalty", ctx)):
        d = _modify(d, 0.5)
    if scr_mult != 1.0:
        d = _modify(d, scr_mult)
    if ctx.spread_modifier != 1.0:
        d = _modify(d, 0.5 if gen == 3 else ctx.spread_modifier)
    if weather_mult != 1.0:
        d = _modify(d, weather_mult)
    if gen == 3 and spec.category is MoveCategory.PHYSICAL and not d:
        d = 1
    d += 2
    if is_crit:
        d = _modify(d, 2.0)
    d = int(await ctx.events.reduce("on_modify_damage_phase2", ctx, d))
    async def final_hooks(v: int) -> int:
        v = int(await ctx.events.reduce("on_modify_damage", ctx, v))
        return int(await ctx.events.reduce("on_modify_damage_taken", ctx, v))
    if gen == 4:
        d = (d * _damage_roll()) // 100
    d = _modify(d, stab)
    steps = round(math.log2(eff)) if eff > 0 else 0
    for _ in range(steps):
        d *= 2
    for _ in range(-steps):
        d //= 2
    d = await final_hooks(d)
    if gen == 3:
        d = (d * _damage_roll()) // 100
    return max(1, d)


def _thaws_target(ctx: MoveContext, spec: MoveSpec, move_type: str) -> bool:
    if spec.flags & MoveFlag.THAWS_TARGET:
        return True
    if move_type != "Fire" or spec.category is MoveCategory.STATUS:
        return False
    return ctx.ruleset.number >= 3 or spec.ailment == "burn"


def _gen1_crit_threshold(user: Battler, move: Move) -> int:
    chance = user.identity.base_stats["spe"] // 2
    chance = chance // 2 if user.has(FocusEnergy) else max(1, min(255, chance * 2))
    if move.spec.crit_rate_stage == 0:
        chance //= 2
    elif move.spec.crit_rate_stage == 1:
        chance = max(1, min(255, chance * 4))
    return chance


async def _crit_roll(ctx: MoveContext, move: Move, target: Battler) -> bool:
    target_side = ctx.target_side(target)
    if target_side.has(LuckyChant):
        return False
    if move.never_crits(ctx):
        return False

    denominators = ctx.ruleset.mechanics.crit_stage_denominators
    gen = ctx.ruleset.number
    if move.slug in _ALWAYS_CRIT_MOVES:
        is_crit = True
    elif gen == 1:
        is_crit = random.randrange(256) < _gen1_crit_threshold(ctx.user, move)
    elif gen == 2:
        stage = await ctx.events.reduce("on_modify_crit_stage", ctx, move.spec.crit_rate_stage)
        is_crit = random.randrange(256) < _GEN2_CRIT_TABLE[max(0, min(5, stage + 1))]
    else:
        stage = await ctx.events.reduce("on_modify_crit_stage", ctx, move.spec.crit_rate_stage)
        stage = max(0, min(len(denominators) - 1, stage))
        is_crit = random.randint(1, denominators[stage]) == 1
    if is_crit and await ctx.events.first("on_check_crit_immune", ctx):
        is_crit = False
    return is_crit


def _weather_suppressed(user: Battler, target: Battler) -> bool:
    return user.identity.ability_slug in ("air-lock", "cloud-nine") or \
        target.identity.ability_slug in ("air-lock", "cloud-nine")


async def calculate_and_apply_damage(ctx: MoveContext, move: Move, target: Battler) -> None:
    user = ctx.user
    n_hits, pb_active = await _resolve_hit_count(ctx, move)

    bypasses_walls = bool(await ctx.events.first("on_bypass_substitute", ctx))
    bypasses_substitute = bypasses_substitute_move(move.slug, ctx.ruleset.number) or (bypasses_walls and ctx.ruleset.number >= 6)

    for hit_i in range(n_hits):
        if target.fainted or (user.fainted and not ctx.user_self_ko):
            break
        power_mult = 0.5 if (pb_active and hit_i == 1) else 1.0
        ctx.current_hit_index = hit_i
        await _resolve_one_hit(ctx, move, target, hit_i, bypasses_substitute, bypasses_walls, power_mult)
        ctx.result.hits += 1


async def _resolve_one_hit(
    ctx: MoveContext, move: Move, target: Battler, hit_i: int,
    bypasses_substitute: bool, bypasses_screens: bool, power_mult: float = 1.0,
) -> None:
    user = ctx.user
    spec = move.spec

    first_hit = ctx.gen1_first_hit if (ctx.ruleset.number == 1 and hit_i > 0) else None
    if hit_i == 0:
        ctx.gen1_first_hit = None
    if first_hit is not None:
        is_crit = first_hit[0]
    else:
        is_crit = await _crit_roll(ctx, move, target)
    ctx.result.critical = is_crit

    move_type = await move.on_modify_type(ctx, target, spec.type_name) or spec.type_name
    move_type = await ctx.events.reduce("on_modify_move_type", ctx, move_type)
    ctx.move_type = move_type
    new_category = await move.on_modify_category(ctx, target, spec.category)
    if new_category is not None and new_category is not spec.category:
        spec = dataclasses.replace(spec, category=new_category)

    immune = await target.consult_first("on_type_immunity", ctx, move_type)
    if immune:
        ctx.hit_blocked = True
        return

    if ctx.ruleset.number == 2 and spec.drain > 0 and target is not user and target.get(Substitute) is not None and not bypasses_substitute:
        ctx.log(bt("engine.user_attack_missed_target", user=user.name, target=target.name))
        ctx.hit_blocked = True
        return

    defender_types = target.effective_types()
    if move_type == "Ground":
        if not target.is_grounded(
            defender_types, ctx.field, ignore_ability=attacker_breaks_mold(ctx),
            negate_immunity=target.effective_item() == "Ring Target",
        ):
            if (target.effective_ability() in ("levitate", "eelevate") and "Flying" not in defender_types and not attacker_breaks_mold(ctx)):
                ctx.log(bt("damage.target_makes_ground_moves", target=target.name))
            else:
                ctx.log(bt("common.doesnt_affect_target", target=target.name))
            ctx.hit_blocked = True
            return
        defender_types = [t for t in defender_types if t != "Flying"]

    if negates_type_immunity(target, move_type) or await ctx.events.first("on_ignore_type_immunity", ctx, move_type):
        eff = 1.0
        for dt in defender_types:
            if dt != "Typeless":
                eff *= single_type_effectiveness(move_type, dt, ruleset=ctx.ruleset) or 1.0
    else:
        eff = type_effectiveness(move_type, defender_types, ruleset=ctx.ruleset)
    if (move_type == "Ground" and ctx.ruleset.number >= 5 and target.effective_item() == "Iron Ball" and "Flying" in target.effective_types()
            and not ctx.field.gravity and not target.has(SmackedDown) and target.get(_Ingrain) is None):
        eff = 1.0
    eff = await move.on_modify_type_effectiveness(ctx, target, eff) or eff
    eff = await ctx.events.reduce("on_modify_type_effectiveness", ctx, eff)

    weather_suppressed = _weather_suppressed(user, target)
    if (ctx.field.weather == "strong-winds" and not weather_suppressed and "Flying" in target.effective_types()):
        flying_part = single_type_effectiveness(move_type, "Flying", ruleset=ctx.ruleset)
        if flying_part > 1.0:
            eff = eff / flying_part
            if hit_i == 0:
                ctx.log(bt("damage.mysterious_air_current_weakened"))

    ctx.result.effectiveness = eff

    if eff == 0.0:
        ctx.log(bt("common.doesnt_affect_target", target=target.name))
        ctx.hit_blocked = True
        return

    ign_off = bool(await ctx.events.first("on_ignore_offensive_boosts", ctx))
    ign_def = move.ignores_defensive_boosts() or bool(await ctx.events.first("on_ignore_defensive_boosts", ctx))
    if spec.slug == "foul-play":
        atk = await target.stat_async("atk", ctx, crit_ignore_neg=is_crit)
        dfe = await target.stat_async("def", ctx, crit_ignore_pos=is_crit, ignore_stages=ign_def)
    elif spec.slug == "body-press":
        atk = await user.stat_async("def", ctx, crit_ignore_neg=is_crit, ignore_stages=ign_off)
        dfe = await target.stat_async("def", ctx, crit_ignore_pos=is_crit, ignore_stages=ign_def)
    elif spec.slug in _PSYSHOCK_FAMILY:
        atk = await user.stat_async("spa", ctx, crit_ignore_neg=is_crit, ignore_stages=ign_off)
        dfe = await target.stat_async("def", ctx, crit_ignore_pos=is_crit, ignore_stages=ign_def)
    else:
        physical = spec.category is MoveCategory.PHYSICAL
        atk = await user.stat_async("atk" if physical else "spa", ctx, crit_ignore_neg=is_crit, ignore_stages=ign_off)
        def_key = "def" if physical else "spd"
        dfe = await target.stat_async(def_key, ctx, crit_ignore_pos=is_crit, ignore_stages=ign_def)

    atk_hook = "on_source_modify_atk" if (spec.slug == "foul-play" or (
        spec.slug not in _PSYSHOCK_FAMILY and spec.category is MoveCategory.PHYSICAL)) else "on_source_modify_spa"
    if spec.slug != "body-press":
        atk = int(await target.consult_reduce(atk_hook, ctx, int(atk)))
        atk = int(await ctx.events.reduce("on_modify_atk_any" if atk_hook == "on_source_modify_atk" else "on_modify_spa_any", ctx, int(atk)))
    dfe = int(await ctx.events.reduce("on_modify_def_any" if (spec.category is MoveCategory.PHYSICAL or spec.slug in _PSYSHOCK_FAMILY) else "on_modify_spd_any", ctx, int(dfe)))

    if (ctx.ruleset.number <= 4 and spec.slug in ("explosion", "self-destruct")
            and spec.category is MoveCategory.PHYSICAL and not ctx.field.wonder_room):
        dfe = max(1, dfe // 2)
    final_stats = await move.on_modify_stats(ctx, target, int(atk), int(dfe))
    if final_stats is not None:
        atk, dfe = final_stats

    crit_mult = await ctx.events.reduce("on_modify_crit_multiplier", ctx, (1.5 if ctx.ruleset.number >= 6 else 2.0) if is_crit else 1.0)
    stab = stab_multiplier(user, move_type, ctx)
    if ctx.force_stab:
        stab = max(stab, 1.5)
    stab = await ctx.events.reduce("on_modify_stab", ctx, stab)

    power = spec.base_power or 0
    power = await move.on_base_power(ctx, target) or power
    if spec.slug in ("triple-kick", "triple-axel"):
        power = power * (hit_i + 1)
    power = await move.on_modify_power(ctx, target, power) or power
    power = int(await ctx.events.reduce("on_modify_power", ctx, power))
    power = int(await target.consult_reduce("on_source_base_power", ctx, power))
    power = tera_power_floor(user, spec, move_type, power)
    if ctx.pursuit_doubled:
        power = (power or 40) * 2
    if ctx.me_first_boost and power:
        power = int(power * 1.5)
    if power > 0:
        rules = ctx.field.terrain_rules
        if rules is not None:
            mod = rules.base_power_modifier(
                user, target, move_type, spec.slug, ctx.field, ctx.ruleset.number,
                defender_ignores_ability=attacker_breaks_mold(ctx)
            )
            if mod != 4096:
                power = max(1, modify_raw(power, mod))
        if ctx.field.sport_mult(move_type) != 1.0:
            power = max(1, modify_raw(power, 2048 if ctx.ruleset.number <= 4 else 1352))
    if power <= 0:
        return

    level = user.identity.level
    gen = ctx.ruleset.number

    atk_i, dfe_i = int(atk), max(1, int(dfe))
    d = ((((2 * level) // 5 + 2) * power * atk_i) // dfe_i) // 50 + 2
    screen_category = "physical" if spec.slug in _PSYSHOCK_FAMILY else spec.category.value
    shielded = ctx.field.weather_for(target) is None
    weather_mult = 1.0 if weather_suppressed or shielded else ctx.field.damage_mult(move_type)
    if weather_mult == 0.0:
        ctx.log(bt("damage.water_type_attack_evaporated") if move_type == "Water"
                else bt("damage.fire_type_attack_fizzled"))
        ctx.hit_blocked = True
        return
    if gen <= 2:
        damage = await _early_damage(
            ctx, spec, user, target, move, move_type, power=power, atk=atk_i, dfe=dfe_i,
            is_crit=is_crit, stab=stab, eff=eff, weather_mult=weather_mult,
            bypasses_screens=bypasses_screens, gen=gen
        )
        if gen == 1:
            if first_hit is not None:
                damage = first_hit[1]
            else:
                ctx.gen1_first_hit = (is_crit, damage)
            if damage == 0:
                ctx.log(bt("engine.user_attack_missed_target", user=user.name, target=target.name))
                ctx.hit_blocked = True
                return
    elif gen <= 4:
        scr = screen_mult(ctx.target_side(target), screen_category, is_crit=is_crit, bypasses_screens=bypasses_screens, gen=gen)
        damage = await _legacy_damage(
            ctx, spec, user, target, base=d - 2, power_mult=power_mult, is_crit=is_crit, stab=stab,
            eff=eff, weather_mult=weather_mult, scr_mult=scr, gen=gen
        )
    else:
        if ctx.spread_modifier != 1.0:
            d = _modify(d, ctx.spread_modifier)
        if power_mult != 1.0:
            d = _modify(d, 0.25 if gen > 6 else 0.5)
        if weather_mult != 1.0:
            d = _modify(d, weather_mult)
        if is_crit:
            d = int(d * crit_mult)
        d = (d * _damage_roll()) // 100
        d = _modify(d, stab)
        if ctx.__dict__.get("protect_broken"):
            d = _modify(d, 0.25)
        type_steps = round(math.log2(eff)) if eff > 0 else 0
        for _ in range(type_steps):
            d *= 2
        for _ in range(-type_steps):
            d //= 2
        if (user.vitals.status == "burn" and spec.category is MoveCategory.PHYSICAL
                and not (gen >= 6 and spec.slug == "facade")
                and not await user.consult_first("on_negates_burn_penalty", ctx)):
            d = _modify(d, 0.5)
        if gen == 5 and d == 0:
            d = 1
        scr_mult = screen_mult(ctx.target_side(target), screen_category, is_crit=is_crit, bypasses_screens=bypasses_screens, gen=gen)
        if scr_mult != 1.0:
            d = _modify(d, scr_mult)

        ctx.hit_substitute = target.get(Substitute) is not None and not bypasses_substitute
        damage = int(await ctx.events.reduce("on_modify_damage", ctx, d))
        damage = int(await ctx.events.reduce("on_modify_damage_taken", ctx, damage))
        if gen != 5 and damage == 0 and not ctx.damage_absorbed:
            damage = 1
        ctx.damage_absorbed = False
    damage &= 0xFFFF

    sub = target.get(Substitute)
    if sub is not None and not bypasses_substitute:
        sub_dmg = min(damage, sub.hp)
        sub.hp = max(0, sub.hp - sub_dmg)
        broke = sub.hp == 0
        ctx.sub_absorbed = ctx.sub_absorbed + 1
        if broke:
            target.remove(Substitute, ctx.events)
        ctx.log(bt_join(bt("common.substitute_took_damage_target", target=target.name), bt("common.broke") if broke else ""))
        return

    if target.has(EndureActive) and target.vitals.hp > 0 and damage >= target.vitals.hp:
        damage = target.vitals.hp - 1
        ctx.log(bt("common.target_endured_hit", target=target.name))
    if spec.slug in ("false-swipe", "hold-back"):
        damage = max(0, min(damage, target.vitals.hp - 1))

    pre_hp = target.vitals.hp
    target.vitals.hp = max(0, target.vitals.hp - damage)
    dealt = min(damage, pre_hp)
    ctx.result.total_damage += dealt
    ctx.result.effectiveness = eff

    if dealt and target.vitals.status == "freeze" and target.vitals.hp > 0 and _thaws_target(ctx, spec, move_type):
        target.vitals.status = None
        ctx.log(bt("damage.target_thawed_out", target=target.name))

    pct = int(damage * 100 / max(1, target.vitals.max_hp))
    crit_note = bt("damage.critical_hit") if is_crit else ""
    eff_note = (bt("damage.super_effective") if eff > 1.0 else
                bt("damage.not_very_effective") if eff < 1.0 else "")
    ctx.log(bt_join(bt("damage.took_damage", target=target.name, damage=damage, pct=pct), crit_note, eff_note))

    if target.fainted and target not in ctx.result.fainted:
        ctx.result.fainted.append(target)
        ctx.log(bt("common.target_fainted", target=target.name))

    if dealt > 0:
        target.last_damage_taken = dealt
        target.times_hit += 1
        target.last_damage_category = spec.category
        target.last_damage_type = move_type
        target.last_damage_from = user
        target.last_damage_turn = ctx.engine.turn_number

    if (dealt > 0 and not target.fainted and target.vitals.status == "freeze"
            and (move_type == "Fire" or (spec.slug in _THAWS_FROZEN_TARGET and ctx.ruleset.number >= 6))):
        target.vitals.status = None
        ctx.log(bt("damage.target_thawed_out", target=target.name))

    if not user.fainted and dealt > 0 and move.spec.drain > 0:
        await _apply_drain_recoil(ctx, move, user, dealt)

    await ctx.events.run("on_after_damaged", ctx, dealt)


async def _apply_drain_recoil(ctx: MoveContext, move: Move, user: Battler, dealt: int) -> None:
    pct = abs(move.spec.drain)
    num, den = (1, 3) if (pct == 33 and ctx.ruleset.number <= 4) else (pct, 100)
    if ctx.ruleset.number >= 5:
        amount = max(1, (2 * dealt * num + den) // (2 * den))
    else:
        amount = max(1, dealt * num // den)
    if move.spec.drain > 0:
        if ctx.ruleset.number <= 4:
            amount = await user.consult_reduce("on_modify_incoming_drain", ctx, amount)
            amount = await ctx.events.reduce("on_modify_drain", ctx, amount)
        else:
            amount = await ctx.events.reduce("on_modify_drain", ctx, amount)
            if amount > 0:
                amount = await user.consult_reduce("on_modify_incoming_drain", ctx, amount)
        if amount > 0:
            healed = user.heal(amount, cause=DRAIN_HEAL)
            if healed > 0:
                ctx.log(bt("damage.user_had_energy_drained", user=user.name, healed=healed))
        elif amount < 0:
            user.vitals.hp = max(0, user.vitals.hp + amount)
            ctx.log(bt("damage.user_hurt_liquid_ooze", user=user.name, amount=amount))
    else:
        recoil = await user.consult_reduce("on_indirect_damage", ctx, amount, "recoil")
        if recoil > 0:
            user.vitals.hp = max(0, user.vitals.hp - recoil)
            ctx.log(bt("common.user_hurt_recoil_recoil", user=user.name, recoil=recoil))
            if user.fainted:
                ctx.log(bt("common.user_fainted", user=user.name))
