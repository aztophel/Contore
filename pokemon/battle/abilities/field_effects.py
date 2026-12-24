from __future__ import annotations
from typing import TYPE_CHECKING

from dataclasses import dataclass

from ...ecs.component import Component
from ..ability import Ability
from ..ability_util import weather_suppressed, is_hit_target, lose_held_item
from ..registry import register_ability
from ..text import bt
from pokemon.dex.stat_keys import CORE_STAGE_KEYS
from ..move_spec import MoveCategory
from ..fixed import modify_raw

if TYPE_CHECKING:
    from ..field import Field
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


@dataclass
class Weather(Component):
    kind: str
    turns_remaining: int | None = 5
    source_id: str | None = None


@dataclass
class Terrain(Component):
    kind: str
    turns_remaining: int = 5


def get_weather(field: Field) -> str | None:
    w = field.get(Weather)
    return w.kind if w and not weather_suppressed(field) else None


def get_raw_weather(field: Field) -> str | None:
    w = field.get(Weather)
    return w.kind if w else None


def get_terrain(field: Field) -> str | None:
    t = field.get(Terrain)
    return t.kind if t else None


PRIMAL_WEATHER = frozenset({ "harsh-sun", "heavy-rain", "strong-winds" })


def _set_weather(field: Field, kind: str, owner: Battler, turns: int | None = 5) -> str | None:
    current = field.get(Weather)
    if current is not None and current.kind == kind:
        return None
    if current is not None and current.kind in PRIMAL_WEATHER and kind not in PRIMAL_WEATHER:
        return None
    field.add(Weather(kind=kind, turns_remaining=turns, source_id=owner.id))
    return kind


WEATHER_ROCKS = {
    "sun": "Heat Rock",
    "rain": "Damp Rock",
    "sand": "Smooth Rock",
    "hail": "Icy Rock",
    "snow": "Icy Rock"
}


def weather_duration(kind: str, owner: Battler) -> int:
    return 8 if owner.effective_item() == WEATHER_ROCKS.get(kind) else 5


def _set_terrain(field: Field, kind: str, turns: int = 5) -> str | None:
    current = field.get(Terrain)
    if current is not None and current.kind == kind:
        return None
    field.add(Terrain(kind=kind, turns_remaining=turns))
    return kind


def terrain_duration(owner: Battler) -> int:
    return 8 if owner.effective_item() == "Terrain Extender" else 5


def set_weather(field: Field, kind: str, owner: Battler, turns: int = 5) -> str | None:
    return _set_weather(field, kind, owner, turns)


def set_terrain(field: Field, kind: str, turns: int = 5) -> str | None:
    return _set_terrain(field, kind, turns)


def announce_weather(ctx: BattleContext, owner: Battler, display: str, kind: str) -> None:
    ctx.log(bt("abilities.field_effects.weather_setter", owner=owner.name, display=display, weather=bt(f"weather.start.{kind}")))


def announce_terrain(ctx: BattleContext, owner: Battler, display: str, kind: str) -> None:
    ctx.log(bt("abilities.field_effects.terrain_setter", owner=owner.name, display=display, terrain=bt(f"terrain.start.{kind}")))


def _weather_setter(slug: str, kind: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _WeatherSetter(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            if _set_weather(ctx.field, kind, owner, weather_duration(kind, owner)):
                announce_weather(ctx, owner, display, kind)
    _WeatherSetter.__name__ = f"{display.replace(' ', '')}Ability"
    return _WeatherSetter


def _terrain_setter(slug: str, kind: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _TerrainSetter(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            if _set_terrain(ctx.field, kind, terrain_duration(owner)):
                announce_terrain(ctx, owner, display, kind)
    _TerrainSetter.__name__ = f"{display.replace(' ', '')}Ability"
    return _TerrainSetter


Drizzle = _weather_setter("drizzle", "rain", "Drizzle")
Drought = _weather_setter("drought", "sun", "Drought")
SandStream = _weather_setter("sand-stream", "sand", "Sand Stream")

@register_ability("snow-warning")
class SnowWarning(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        kind = "snow" if ctx.ruleset.number >= 9 else "hail"
        if _set_weather(ctx.field, kind, owner, weather_duration(kind, owner)):
            announce_weather(ctx, owner, "Snow Warning", kind)

ElectricSurge = _terrain_setter("electric-surge", "electric", "Electric Surge")
GrassySurge = _terrain_setter("grassy-surge", "grassy", "Grassy Surge")
PsychicSurge = _terrain_setter("psychic-surge", "psychic", "Psychic Surge")
MistySurge = _terrain_setter("misty-surge", "misty", "Misty Surge")


@register_ability("air-lock")
class AirLock(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        ctx.log(bt("abilities.field_effects.owner_air_lock_eliminated", owner=owner.name))


@register_ability("cloud-nine")
class CloudNine(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        ctx.log(bt("abilities.field_effects.owner_cloud_nine_eliminated", owner=owner.name))


def _primal(slug: str, kind: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _Primal(Ability):
        async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
            if _set_weather(ctx.field, kind, owner, None):
                ctx.log(bt(f"weather.primal.{kind.replace('-', '_')}_start"))

        async def _leave(self, ctx: Context, owner: Battler) -> None:
            w = ctx.field.get(Weather)
            if w is None or w.kind != kind or w.source_id != owner.id:
                return
            other = next((b for b in ctx.field.all_battlers()
                          if b is not owner and not b.fainted and b.effective_ability() == slug), None)
            if other is not None:
                w.source_id = other.id
                return
            ctx.field.remove(Weather)
            ctx.log(bt(f"weather.primal.{kind.replace('-', '_')}_end"))

        async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
            await self._leave(ctx, owner)

        async def on_faint(self, ctx: BattleContext, owner: Battler) -> None:
            await self._leave(ctx, owner)
    _Primal.__name__ = display.replace(" ", "") + "Ability"
    return _Primal


DesolateLand = _primal("desolate-land", "harsh-sun", "Desolate Land")
PrimordialSea = _primal("primordial-sea", "heavy-rain", "Primordial Sea")
DeltaStream = _primal("delta-stream", "strong-winds", "Delta Stream")


@register_ability("orichalcum-pulse")
class OrichalcumPulse(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if set_weather(ctx.field, "sun", owner, 5):
            announce_weather(ctx, owner, "Orichalcum Pulse", "sun")

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner is ctx.user and get_raw_weather(ctx.field) == "sun" and ctx.move.category is MoveCategory.PHYSICAL:
            return modify_raw(value, 5461)
        return None


@register_ability("hadron-engine")
class HadronEngine(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if set_terrain(ctx.field, "electric", terrain_duration(owner)):
            announce_terrain(ctx, owner, "Hadron Engine", "electric")

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner is ctx.user and ctx.field.terrain == "electric" and ctx.move.category is MoveCategory.SPECIAL:
            return modify_raw(value, 5461)
        return None


def _paradox(slug: str, source: str):
    def best_stat(owner: Battler) -> str:
        return max(CORE_STAGE_KEYS, key=lambda s: owner.stat_unmodified(s) if s != "hp" else 0)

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

    for stat in CORE_STAGE_KEYS:
        setattr(_Paradox, f"on_modify_{stat}", hook(stat, 6144 if stat == "spe" else 5325))
    return _Paradox


_paradox("protosynthesis", "sun")
_paradox("quark-drive", "terrain")


@register_ability("surge-surfer")
class SurgeSurfer(Ability):
    async def on_modify_spe(self, ctx, owner: Battler, value: int) -> int | None:
        return value * 2 if ctx.field.terrain == "electric" else None


def _after_hit_field(slug: str, kind: str, terrain: bool, display: str):
    @register_ability(slug)
    class _FieldOnHit(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if not (is_hit_target(ctx, owner) and damage > 0) or owner.fainted:
                return
            if terrain:
                if set_terrain(ctx.field, kind, terrain_duration(owner)):
                    announce_terrain(ctx, owner, display, kind)
            elif set_weather(ctx.field, kind, owner, 5):
                announce_weather(ctx, owner, display, kind)
    return _FieldOnHit


_after_hit_field("sand-spit", "sand", False, "Sand Spit")
_after_hit_field("seed-sower", "grassy", True, "Seed Sower")


_TERRAIN_TYPES = { "electric": "Electric", "grassy": "Grass", "misty": "Fairy", "psychic": "Psychic" }


@register_ability("mega-sol")
class MegaSol(Ability):
    pass


@register_ability("mimicry")
class Mimicry(Ability):
    def _sync(self, ctx: Context, owner: Battler) -> None:
        new_type = _TERRAIN_TYPES.get(ctx.field.get_terrain() or "")
        if new_type:
            if owner.type_override != [new_type]:
                owner.type_override = [new_type]
                owner.mimicry_active = True
                ctx.log(bt("abilities.modern.type_changed", owner=owner.name, type=new_type))
        elif owner.mimicry_active:
            owner.type_override, owner.mimicry_active = None, False

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        self._sync(ctx, owner)

    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        self._sync(ctx, owner)


@register_ability("teraform-zero")
class TeraformZero(Ability):
    async def on_after_tera(self, ctx: BattleContext, owner: Battler) -> None:
        cleared = [ctx.field.remove(kind) for kind in (Weather, Terrain)]
        if any(c is not None for c in cleared):
            ctx.log(bt("abilities.modern.teraform_zero", owner=owner.name))
