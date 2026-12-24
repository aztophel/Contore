from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..abilities.field_effects import Terrain, set_terrain, set_weather, terrain_duration, weather_duration
from ..basic_move import BasicMove
from ..battler import Battler, _MagnetRise, _Telekinesis
from ..context import MoveContext
from ..held_items.end_of_turn import eat_stolen_berry
from ..move import Move
from ..registry import register_move
from ..side_conditions import HAZARDS, AuroraVeil, LightScreen, Mist, Reflect, Safeguard, Tailwind, set_screen
from ..volatile import Charging, Disable, FocusEnergy, LeechSeed
from ..volatile_base import Confusion, Volatile
from ..text import bt

if TYPE_CHECKING:
    from collections.abc import Callable


_LIGHT_CLAY_SCREENS = frozenset({ "reflect", "light_screen" })


class _FieldMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return [ctx.user]


def _weather_move(slug: str, kind: str) -> type[Move]:
    @register_move(slug)
    class _WeatherMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            result = set_weather(ctx.field, kind, ctx.user, weather_duration(kind, ctx.user))
            ctx.log(bt(f"weather.start.{kind}") if result else bt("common.but_failed"))
    _WeatherMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _WeatherMove


SunnyDayMove = _weather_move("sunny-day", "sun")
RainDanceMove = _weather_move("rain-dance", "rain")
SandstormMove = _weather_move("sandstorm", "sand")
HailMove = _weather_move("hail", "hail")


def _terrain_move(slug: str, kind: str) -> type[Move]:
    @register_move(slug)
    class _TerrainMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            result = set_terrain(ctx.field, kind, terrain_duration(ctx.user))
            ctx.log(bt(f"terrain.start.{kind}") if result else bt("common.but_failed"))
    _TerrainMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TerrainMove


ElectricTerrainMove = _terrain_move("electric-terrain", "electric")
GrassyTerrainMove = _terrain_move("grassy-terrain", "grassy")
MistyTerrainMove = _terrain_move("misty-terrain", "misty")
PsychicTerrainMove = _terrain_move("psychic-terrain", "psychic")


def _screen_move(slug: str, screen_name: str) -> type[Move]:
    @register_move(slug)
    class _ScreenMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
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

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        turns = 8 if ctx.user.effective_item() == "Light Clay" else 5
        ctx.log(set_screen(ctx.user_side, "aurora_veil", turns, ctx.events))


def _room_turns(user: Battler) -> int:
    return 7 if user.effective_ability() == "persistent" else 5


def _pseudo_weather_move(
    slug: str, counter: str, start: str, *, toggles: bool,
    end: str | None = None, turns: Callable[[Battler], int] = lambda user: 5,
    register: bool = True
) -> type[Move]:
    class _PseudoWeatherMove(_FieldMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            field = ctx.field
            if getattr(field, counter) > 0:
                if toggles:
                    setattr(field, counter, 0)
                    assert end is not None
                    ctx.log(bt(end))
                    await self.after_change(ctx)
                else:
                    ctx.log(bt("common.but_failed"))
                return
            setattr(field, counter, turns(ctx.user))
            ctx.log(bt(start, user=ctx.user.name))
            await self.after_start(ctx)
            await self.after_change(ctx)

        async def after_start(self, ctx: MoveContext) -> None:
            pass

        async def after_change(self, ctx: MoveContext) -> None:
            pass
    _PseudoWeatherMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return register_move(slug)(_PseudoWeatherMove) if register else _PseudoWeatherMove


TrickRoomMove = _pseudo_weather_move(
    "trick-room", "trick_room_turns", "moves.field_effects.trick_room_start",
    toggles=True, end="moves.field_effects.trick_room_end", turns=_room_turns
)
_MagicRoomBase = _pseudo_weather_move(
    "magic-room", "magic_room_turns",
    "moves.field_effects.magic_room_start",
    toggles=True, end="moves.field_effects.magic_room_end", turns=_room_turns, register=False
)
WonderRoomMove = _pseudo_weather_move(
    "wonder-room", "wonder_room_turns",
    "moves.field_effects.wonder_room_start",
    toggles=True, end="moves.field_effects.wonder_room_end", turns=_room_turns
)
MudSportMove = _pseudo_weather_move(
    "mud-sport", "mud_sport_turns", "moves.field_effects.mud_sport_start", toggles=False
)
WaterSportMove = _pseudo_weather_move(
    "water-sport", "water_sport_turns", "moves.field_effects.water_sport_start", toggles=False
)


@register_move("magic-room")
class MagicRoomMove(_MagicRoomBase):
    async def after_change(self, ctx: MoveContext) -> None:
        ctx.engine.resync_items()


@register_move("gravity")
class GravityMove(_pseudo_weather_move(
    "gravity", "gravity_turns", "moves.field_effects.gravity_start",
    toggles=False, turns=_room_turns, register=False
)):
    async def after_start(self, ctx: MoveContext) -> None:
        for b in ctx.battle.field.all_battlers():
            charging = b.get(Charging)
            fell = False
            if charging is not None and charging.move_slug in ("fly", "bounce", "sky-drop"):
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
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        for b in ctx.battle.field.all_battlers():
            for k in b.stages:
                b.stages[k] = 0
            b.g1_speed_quarters = b.g1_attack_halves = 0
            if ctx.ruleset.number == 1:
                self._gen1_reset(ctx, b)
        ctx.log(bt("moves.field_effects.all_stat_changes_were"))

    @staticmethod
    def _gen1_reset(ctx: MoveContext, b: Battler) -> None:
        events = ctx.engine.events
        side = ctx.battle.field.side_of(b)
        for effect in (Confusion, FocusEnergy, LeechSeed, Disable):
            if b.has(effect):
                b.remove(effect, events)
        for condition in (Reflect, LightScreen, Mist):
            side.remove(condition, events)
        b.vitals.toxic_counter = 0
        if b.vitals.status == "bad_poison":
            b.vitals.status = "poison"
        if side is not ctx.battle.field.side_of(ctx.user):
            if b.vitals.status in ("sleep", "freeze"):
                b.acted_this_turn = b.gen1_loses_turn = True
            b.vitals.status = None


@register_move("ice-spinner")
class IceSpinnerMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_landed and ctx.field.remove(Terrain, ctx.engine.events) is not None:
            ctx.log(bt("moves.misc_status.terrain_disappeared"))


_SWAPPABLE = (Reflect, LightScreen, AuroraVeil, Safeguard, Mist, Tailwind, *HAZARDS)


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
        ctx.log(bt("moves.field_effects.court_change_swapped", user=ctx.user.name)
                if swapped else bt("common.but_failed"))


SnowscapeMove = _weather_move("snowscape", "snow")


@dataclass
class IonDelugeActive(Volatile):
    priority = -2
    slug: str = "ion-deluge"

    async def on_modify_move_type(self, ctx: MoveContext, owner, move_type: str) -> str | None:
        return "Electric" if move_type == "Normal" else None

    async def on_end_turn(self, ctx, owner) -> None:
        owner.remove(IonDelugeActive, ctx.engine.events)


def start_ion_deluge(ctx: MoveContext) -> bool:
    if ctx.field.has(IonDelugeActive):
        return False
    ctx.field.add(IonDelugeActive(), ctx.engine.events)
    ctx.log(bt("moves.field_effects.ion_deluge_start"))
    return True


@register_move("ion-deluge")
class IonDelugeMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not start_ion_deluge(ctx):
            ctx.log(bt("common.but_failed"))


@register_move("plasma-fists")
class PlasmaFistsMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hits_landed > 0:
            start_ion_deluge(ctx)


@register_move("teatime")
class TeatimeMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        eaters = [b for b in ctx.field.all_battlers() if not b.fainted and (b.identity.held_item or "").endswith("Berry")]
        ctx.log(bt("moves.field_effects.teatime_start"))
        if not eaters:
            ctx.log(bt("common.but_failed"))
            return
        for battler in eaters:
            berry = battler.identity.held_item
            battler.identity.held_item = None
            ctx.engine.sync_ability_and_item(battler)
            await eat_stolen_berry(ctx, battler, berry)


@register_move("chilly-reception")
class ChillyReceptionMove(_FieldMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.log(bt("moves.gap_fill.chilly_reception", user=ctx.user.name))
        if set_weather(ctx.field, "snow", ctx.user, weather_duration("snow", ctx.user)):
            ctx.log(bt("weather.start.snow"))
