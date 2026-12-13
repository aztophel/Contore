from __future__ import annotations

from dataclasses import dataclass

from ...ecs.component import Component
from ..ability import Ability
from ..ability_util import weather_suppressed
from ..registry import register_ability
from ..text import bt


@dataclass
class Weather(Component):
    kind: str
    turns_remaining: int | None = 5
    source_id: str | None = None


@dataclass
class Terrain(Component):
    kind: str
    turns_remaining: int = 5


def get_weather(field) -> str | None:
    w = field.get(Weather)
    return w.kind if w and not weather_suppressed(field) else None


def get_raw_weather(field) -> str | None:
    w = field.get(Weather)
    return w.kind if w else None


def get_terrain(field) -> str | None:
    t = field.get(Terrain)
    return t.kind if t else None


PRIMAL_WEATHER = frozenset({"harsh-sun", "heavy-rain", "strong-winds"})


def _set_weather(field, kind: str, owner, turns: int | None = 5) -> str | None:
    current = field.get(Weather)
    if current is not None and current.kind == kind:
        return None
    if current is not None and current.kind in PRIMAL_WEATHER and kind not in PRIMAL_WEATHER:
        return None
    field.add(Weather(kind=kind, turns_remaining=turns, source_id=owner.id))
    return kind


WEATHER_ROCKS = {"sun": "Heat Rock", "rain": "Damp Rock", "sand": "Smooth Rock", "hail": "Icy Rock", "snow": "Icy Rock"}


def weather_duration(kind: str, owner) -> int:
    return 8 if owner.effective_item() == WEATHER_ROCKS.get(kind) else 5


def _set_terrain(field, kind: str, turns: int = 5) -> str | None:
    current = field.get(Terrain)
    if current is not None and current.kind == kind:
        return None
    field.add(Terrain(kind=kind, turns_remaining=turns))
    return kind


def terrain_duration(owner) -> int:
    return 8 if owner.effective_item() == "Terrain Extender" else 5


def set_weather(field, kind: str, owner, turns: int = 5) -> str | None:
    return _set_weather(field, kind, owner, turns)


def set_terrain(field, kind: str, turns: int = 5) -> str | None:
    return _set_terrain(field, kind, turns)


_WEATHER_MESSAGES = {
    "rain": "It started to rain!",
    "sun": "The sunlight turned harsh!",
    "sand": "A sandstorm kicked up!",
    "hail": "It started to hail!",
    "snow": "It started to snow!"
}
_TERRAIN_MESSAGES = {
    "electric": "An electric current ran across the battlefield!",
    "grassy": "Grass grew to cover the battlefield!",
    "psychic": "The battlefield got weird!",
    "misty": "Mist swirled around the battlefield!"
}


def _weather_setter(slug: str, kind: str, display: str):
    @register_ability(slug)
    class _WeatherSetter(Ability):
        async def on_switch_in(self, ctx, owner) -> None:
            if _set_weather(ctx.field, kind, owner, weather_duration(kind, owner)):
                ctx.log(f"{owner.name}'s {display} {_WEATHER_MESSAGES[kind]}")
    _WeatherSetter.__name__ = f"{display.replace(' ', '')}Ability"
    return _WeatherSetter


def _terrain_setter(slug: str, kind: str, display: str):
    @register_ability(slug)
    class _TerrainSetter(Ability):
        async def on_switch_in(self, ctx, owner) -> None:
            if _set_terrain(ctx.field, kind, terrain_duration(owner)):
                ctx.log(f"{owner.name}'s {display}! {_TERRAIN_MESSAGES[kind]}")
    _TerrainSetter.__name__ = f"{display.replace(' ', '')}Ability"
    return _TerrainSetter


Drizzle = _weather_setter("drizzle", "rain", "Drizzle")
Drought = _weather_setter("drought", "sun", "Drought")
SandStream = _weather_setter("sand-stream", "sand", "Sand Stream")

@register_ability("snow-warning")
class SnowWarning(Ability):
    async def on_switch_in(self, ctx, owner) -> None:
        kind = "snow" if ctx.ruleset.number >= 9 else "hail"
        if _set_weather(ctx.field, kind, owner, weather_duration(kind, owner)):
            ctx.log(f"{owner.name}'s Snow Warning {_WEATHER_MESSAGES[kind]}")

ElectricSurge = _terrain_setter("electric-surge", "electric", "Electric Surge")
GrassySurge = _terrain_setter("grassy-surge", "grassy", "Grassy Surge")
PsychicSurge = _terrain_setter("psychic-surge", "psychic", "Psychic Surge")
MistySurge = _terrain_setter("misty-surge", "misty", "Misty Surge")


@register_ability("air-lock")
class AirLock(Ability):
    async def on_switch_in(self, ctx, owner) -> None:
        ctx.log(bt("abilities.field_effects.owner_air_lock_eliminated", owner=owner.name))


@register_ability("cloud-nine")
class CloudNine(Ability):
    async def on_switch_in(self, ctx, owner) -> None:
        ctx.log(bt("abilities.field_effects.owner_cloud_nine_eliminated", owner=owner.name))


def _primal(slug: str, kind: str, display: str, start: str, end: str):
    @register_ability(slug)
    class _Primal(Ability):
        async def on_switch_in(self, ctx, owner) -> None:
            if _set_weather(ctx.field, kind, owner, None):
                ctx.log(start)

        async def _leave(self, ctx, owner) -> None:
            w = ctx.field.get(Weather)
            if w is None or w.kind != kind or w.source_id != owner.id:
                return
            other = next((b for b in ctx.field.all_battlers()
                          if b is not owner and not b.fainted and b.effective_ability() == slug), None)
            if other is not None:
                w.source_id = other.id
                return
            ctx.field.remove(Weather)
            ctx.log(end)

        async def on_switch_out(self, ctx, owner) -> None:
            await self._leave(ctx, owner)

        async def on_faint(self, ctx, owner) -> None:
            await self._leave(ctx, owner)
    _Primal.__name__ = display.replace(" ", "") + "Ability"
    return _Primal


DesolateLand = _primal("desolate-land", "harsh-sun", "Desolate Land",
                       "The sunlight turned extremely harsh!", "The harsh sunlight faded.")
PrimordialSea = _primal("primordial-sea", "heavy-rain", "Primordial Sea",
                        "A heavy rain began to fall!", "The heavy rain has lifted!")
DeltaStream = _primal("delta-stream", "strong-winds", "Delta Stream",
                      "Mysterious strong winds are protecting Flying-type Pokémon!",
                      "The mysterious air current has dissipated!")
