from __future__ import annotations
from functools import wraps
from typing import TYPE_CHECKING

from random import choice, random

from ..ability import Ability
from ..ability_util import attacker_breaks_mold, weather_suppressed
from ..fixed import chain_mod, modify, modify_raw
from ..registry import _ability_classes, register_ability
from .field_effects import get_raw_weather, get_weather
from ..text import bt, status_name
from pokemon.dex.stat_keys import CORE_STAGE_KEYS, STAGE_KEYS

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..field import Field
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


def _sun(field: Field) -> bool:
    return get_weather(field) in ("sun", "harsh-sun")


def _rain(field: Field) -> bool:
    return get_weather(field) in ("rain", "heavy-rain")


@register_ability("dry-skin")
class DrySkin(Ability):
    async def on_source_base_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.current_target or ctx.move_type != "Fire" or attacker_breaks_mold(ctx):
            return None
        return modify(power, 1.25)

    async def on_type_immunity(self, ctx: MoveContext, owner: Battler, type_name: str) -> bool | None:
        if type_name != "Water" or attacker_breaks_mold(ctx):
            return None
        if owner.vitals.hp < owner.vitals.max_hp:
            healed = owner.heal(max(1, owner.vitals.max_hp // 4))
            if healed:
                ctx.log(bt("abilities.weather_and_recovery.dry_skin_restored_owner", owner=owner.name, heal=healed))
            else:
                ctx.log(bt("abilities.weather_and_recovery.dry_skin_made_owner", owner=owner.name))
        else:
            ctx.log(bt("abilities.weather_and_recovery.dry_skin_made_owner", owner=owner.name))
        return True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        field = ctx.field
        if weather_suppressed(field) or owner.fainted:
            return
        if _sun(field):
            dmg = max(1, owner.vitals.max_hp // 8)
            dmg = await owner.consult_reduce("on_indirect_damage", ctx, dmg, "weather")
            if dmg > 0:
                owner.vitals.hp = max(0, owner.vitals.hp - dmg)
                ctx.log(bt("abilities.weather_and_recovery.owner_dry_skin_drained", owner=owner.name, dmg=dmg))
        elif _rain(field) and owner.vitals.hp < owner.vitals.max_hp:
            healed = owner.heal(max(1, owner.vitals.max_hp // 8))
            if healed:
                ctx.log(bt("abilities.weather_and_recovery.owner_dry_skin_restored", owner=owner.name, heal=healed))


def _weather_recovery(slug: str, weather_check: Callable[[Field], bool], fraction: int, display: str) -> type[Ability]:
    @register_ability(slug)
    class _WeatherRecovery(Ability):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            field = ctx.field
            if weather_suppressed(field) or owner.fainted or owner.vitals.hp >= owner.vitals.max_hp:
                return
            if not weather_check(field):
                return
            healed = owner.heal(max(1, owner.vitals.max_hp // fraction))
            if healed:
                ctx.log(bt("abilities.weather_and_recovery.owner_display_restored_heal", owner=owner.name, display=display, heal=healed))
    _WeatherRecovery.__name__ = display.replace(" ", "") + "Ability"
    return _WeatherRecovery


RainDish = _weather_recovery("rain-dish", _rain, 16, "Rain Dish")
IceBody = _weather_recovery("ice-body", lambda f: get_weather(f) in ("hail", "snow"), 16, "Ice Body")


@register_ability("solar-power")
class SolarPower(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        field = ctx.field
        if weather_suppressed(field) or owner.fainted or not _sun(field):
            return
        dmg = max(1, owner.vitals.max_hp // 8)
        dmg = await owner.consult_reduce("on_indirect_damage", ctx, dmg, "weather")
        if dmg > 0:
            owner.vitals.hp = max(0, owner.vitals.hp - dmg)
            ctx.log(bt("abilities.weather_and_recovery.owner_solar_power_cost", owner=owner.name, dmg=dmg))

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if _sun(ctx.field):
            return int(value * 1.5)
        return None


@register_ability("hydration")
class Hydration(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        field = ctx.field
        if weather_suppressed(field) or not _rain(field) or not owner.vitals.status:
            return
        ctx.log(bt("abilities.weather_and_recovery.owner_hydration_cured_title", owner=owner.name, title=status_name(owner.vitals.status)))
        owner.vitals.status = None


@register_ability("poison-heal")
class PoisonHeal(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        if owner.vitals.status not in ("poison", "bad_poison") or source != "status":
            return None
        return -max(1, owner.vitals.max_hp // 8)


@register_ability("shed-skin")
class ShedSkin(Ability):
    async def on_early_residual(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.vitals.status and random() < 0.33:
            owner.vitals.status = None
            owner.vitals.toxic_counter = 0
            ctx.log(bt("abilities.weather_and_recovery.owner_shed_skin", owner=owner.name))


@register_ability("harvest")
class Harvest(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        used = owner.berry_used
        last = owner.last_consumed_berry
        if not (used and last) or owner.identity.held_item:
            return
        thresh = 1.0 if (not weather_suppressed(ctx.field) and _sun(ctx.field)) else 0.5
        if random() < thresh:
            owner.identity.held_item = last
            ctx.engine.sync_ability_and_item(owner)
            owner.berry_used = False
            ctx.log(bt("abilities.weather_and_recovery.owner_harvest_restored_item", owner=owner.name, item=last))


@register_ability("bad-dreams")
class BadDreams(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        for foe in ctx.field.all_battlers():
            if ctx.field.side_of(foe) is ctx.field.side_of(owner) or foe.vitals.status != "sleep":
                continue
            dmg = max(1, foe.vitals.max_hp // 8)
            dmg = await foe.consult_reduce("on_indirect_damage", ctx, dmg, "ability")
            if dmg > 0:
                foe.vitals.hp = max(0, foe.vitals.hp - dmg)
                ctx.log(bt("abilities.weather_and_recovery.foe_hurt_bad_dreams", foe=foe.name, dmg=dmg))


@register_ability("speed-boost")
class SpeedBoost(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        msg = await owner.clamp_stage(ctx, "spe", 1)
        if msg:
            ctx.log(msg)


@register_ability("moody")
class Moody(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        pool = STAGE_KEYS if ctx.ruleset.number <= 7 else CORE_STAGE_KEYS
        raisable = [s for s in pool if owner.stages.get(s, 0) < 6]
        up = choice(raisable) if raisable else None
        lowerable = [s for s in pool if s != up and owner.stages.get(s, 0) > -6]
        down = choice(lowerable) if lowerable else None
        up_msg = await owner.clamp_stage(ctx, up, 2) if up else ""
        down_msg = await owner.clamp_stage(ctx, down, -1) if down else ""
        if up_msg:
            ctx.log(up_msg)
        if down_msg:
            ctx.log(down_msg)


@register_ability("slow-start")
class SlowStart(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        owner.slow_start_turns = 5

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        turns = owner.slow_start_turns
        if turns <= 0:
            return
        owner.slow_start_turns = turns - 1
        if owner.slow_start_turns == 0:
            ctx.log(bt("abilities.weather_and_recovery.owner_slow_start_wore", owner=owner.name))

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner.slow_start_turns > 0:
            return value // 2
        return None

    async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
        if owner.slow_start_turns > 0:
            return value // 2
        return None


def _weather_speed_double(slug: str, weather_check: Callable[[Field], bool], display: str) -> type[Ability]:
    @register_ability(slug)
    class _WeatherSpeed(Ability):
        async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
            if weather_suppressed(ctx.field) or not weather_check(ctx.field):
                return None
            return value * 2
    _WeatherSpeed.__name__ = display.replace(" ", "") + "Ability"
    return _WeatherSpeed


Chlorophyll = _weather_speed_double("chlorophyll", _sun, "Chlorophyll")
SwiftSwim = _weather_speed_double("swift-swim", _rain, "Swift Swim")
SandRush = _weather_speed_double("sand-rush", lambda f: get_weather(f) == "sand", "Sand Rush")
SlushRush = _weather_speed_double("slush-rush", lambda f: get_weather(f) in ("hail", "snow"), "Slush Rush")


@register_ability("sand-veil")
class SandVeil(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        if source == "weather" and get_raw_weather(ctx.field) == "sand":
            return 0
        return None

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        if owner not in ctx.targets or get_raw_weather(ctx.field) != "sand":
            return None
        return chain_mod(mod, 3277)


@register_ability("snow-cloak")
class SnowCloak(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        if source == "weather" and get_raw_weather(ctx.field) == "hail":
            return 0
        return None

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        if owner not in ctx.targets or get_raw_weather(ctx.field) not in ("hail", "snow"):
            return None
        return chain_mod(mod, 3277)


@register_ability("sand-force")
class SandForce(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        if source == "weather" and get_raw_weather(ctx.field) == "sand":
            return 0
        return None

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or get_raw_weather(ctx.field) != "sand":
            return None
        if ctx.move.spec.type_name in ("Rock", "Ground", "Steel"):
            return modify_raw(power, 5325)
        return None


_UMBRELLA_BLOCKED = {
    "swift-swim": ("on_modify_spe",), "chlorophyll": ("on_modify_spe",), "rain-dish": ("on_end_turn",),
    "dry-skin": ("on_end_turn",), "solar-power": ("on_modify_spa", "on_end_turn"),
    "leaf-guard": ("on_status_immunity",), "hydration": ("on_end_turn",)
}


def _umbrella_hook(fn):
    @wraps(fn)
    async def hook(self, ctx, owner, *args):
        if owner.effective_item() == "Utility Umbrella":
            return None
        return await fn(self, ctx, owner, *args)
    return hook


for _slug, _hooks in _UMBRELLA_BLOCKED.items():
    _cls = _ability_classes.get(_slug)
    for _name in _hooks:
        if _cls is not None and _name in dir(_cls):
            setattr(_cls, _name, _umbrella_hook(getattr(_cls, _name)))
