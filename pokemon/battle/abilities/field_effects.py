from __future__ import annotations
from typing import TYPE_CHECKING

from dataclasses import dataclass

from ...ecs.component import Component
from ..ability import Ability
from ..ability_util import weather_suppressed
from ..registry import register_ability
from ..text import bt

if TYPE_CHECKING:
    from ..field import Field
    from ..battler import Battler
    from ..context import Context, BattleContext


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
