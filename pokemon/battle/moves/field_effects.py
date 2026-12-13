from __future__ import annotations

from ..abilities.field_effects import set_terrain, set_weather, terrain_duration, weather_duration
from ..battler import Battler, _MagnetRise, _Telekinesis
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..side_conditions import set_screen
from ..volatile import Charging
from ..text import bt


class _FieldMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return [ctx.user]


def _weather_move(slug: str, kind: str, message: str):
    @register_move(slug)
    class _WeatherMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            result = set_weather(ctx.field, kind, ctx.user, weather_duration(kind, ctx.user))
            ctx.log(message if result else bt("common.but_failed"))
    _WeatherMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _WeatherMove


SunnyDayMove = _weather_move("sunny-day", "sun", "The sunlight turned harsh!")
RainDanceMove = _weather_move("rain-dance", "rain", "It started to rain!")
SandstormMove = _weather_move("sandstorm", "sand", "A sandstorm kicked up!")
HailMove = _weather_move("hail", "hail", "It started to hail!")


def _terrain_move(slug: str, kind: str, message: str):
    @register_move(slug)
    class _TerrainMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            result = set_terrain(ctx.field, kind, terrain_duration(ctx.user))
            ctx.log(message if result else bt("common.but_failed"))
    _TerrainMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TerrainMove


ElectricTerrainMove = _terrain_move("electric-terrain", "electric",
                                     "An electric current ran across the battlefield!")
GrassyTerrainMove = _terrain_move("grassy-terrain", "grassy",
                                   "Grass grew to cover the battlefield!")
MistyTerrainMove = _terrain_move("misty-terrain", "misty",
                                  "Mist swirled around the battlefield!")
PsychicTerrainMove = _terrain_move("psychic-terrain", "psychic",
                                    "The battlefield got weird!")


_LIGHT_CLAY_SCREENS = frozenset({"reflect", "light_screen"})


def _screen_move(slug: str, screen_name: str):
    @register_move(slug)
    class _ScreenMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            side = ctx.user_side
            turns = 8 if ctx.user.effective_item() == "Light Clay" and screen_name in _LIGHT_CLAY_SCREENS else 5
            if screen_name == "tailwind":
                turns = 4 if ctx.ruleset.number >= 5 else 3
            msg = set_screen(side, screen_name, turns, ctx.events)
            ctx.log(msg)
    _ScreenMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ScreenMove


ReflectMove = _screen_move("reflect", "reflect")
LightScreenMove = _screen_move("light-screen", "light_screen")
SafeguardMove = _screen_move("safeguard", "safeguard")
MistMove = _screen_move("mist", "mist")
TailwindMove = _screen_move("tailwind", "tailwind")
LuckyChantMove = _screen_move("lucky-chant", "lucky_chant")


@register_move("aurora-veil")
class AuroraVeilMove(_FieldMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if ctx.field.weather not in ("hail", "snow"):
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        turns = 8 if ctx.user.effective_item() == "Light Clay" else 5
        ctx.log(set_screen(ctx.user_side, "aurora_veil", turns, ctx.events))


def _room_turns(user) -> int:
    return 7 if user.effective_ability() == "persistent" else 5


def _pseudo_weather_move(slug: str, counter: str, start: str, *, toggles: bool,
                         end: str | None = None, turns=lambda user: 5, register: bool = True):
    class _PseudoWeatherMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target) -> None:
            field = ctx.field
            if getattr(field, counter) > 0:
                if toggles:
                    setattr(field, counter, 0)
                    ctx.log(end)
                    await self.after_change(ctx)
                else:
                    ctx.log(bt("common.but_failed"))
                return
            setattr(field, counter, turns(ctx.user))
            ctx.log(start.format(user=ctx.user.name))
            await self.after_start(ctx)
            await self.after_change(ctx)

        async def after_start(self, ctx: MoveContext) -> None:
            pass

        async def after_change(self, ctx: MoveContext) -> None:
            pass
    _PseudoWeatherMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return register_move(slug)(_PseudoWeatherMove) if register else _PseudoWeatherMove


TrickRoomMove = _pseudo_weather_move(
    "trick-room", "trick_room_turns", "**{user}** twisted the dimensions!",
    toggles=True, end="The twisted dimensions returned to normal!", turns=_room_turns)
_MagicRoomBase = _pseudo_weather_move(
    "magic-room", "magic_room_turns",
    "**{user}** created a bizarre area in which Pokémon's held items lose their effects!",
    toggles=True, end="The area returned to normal!", turns=_room_turns, register=False)


@register_move("magic-room")
class MagicRoomMove(_MagicRoomBase):
    async def after_change(self, ctx: MoveContext) -> None:
        ctx.engine.resync_items()
WonderRoomMove = _pseudo_weather_move(
    "wonder-room", "wonder_room_turns",
    "**{user}** created a bizarre area in which Defense and Sp. Def stats are swapped!",
    toggles=True, end="The area returned to normal!", turns=_room_turns)
MudSportMove = _pseudo_weather_move(
    "mud-sport", "mud_sport_turns", "Electricity's power was weakened!", toggles=False)
WaterSportMove = _pseudo_weather_move(
    "water-sport", "water_sport_turns", "Fire's power was weakened!", toggles=False)


@register_move("gravity")
class GravityMove(_pseudo_weather_move("gravity", "gravity_turns", "Gravity intensified!",
                                       toggles=False, turns=_room_turns, register=False)):
    async def after_start(self, ctx: MoveContext) -> None:
        for b in ctx.battle.field.all_battlers():
            charging = b.get(Charging)
            fell = False
            if charging is not None and charging.move_slug in ("fly", "bounce"):
                b.remove(Charging, ctx.events)
                fell = True
            for marker in (_MagnetRise, _Telekinesis):
                if b.get(marker) is not None:
                    b.remove(marker, ctx.events)
                    fell = True
            if fell:
                ctx.log(bt("moves.field_effects.b_couldnt_stay_airborne", b=b.name))


@register_move("haze")
class HazeMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        for b in ctx.battle.field.all_battlers():
            for k in b.stages:
                b.stages[k] = 0
        ctx.log(bt("moves.field_effects.all_stat_changes_were"))
