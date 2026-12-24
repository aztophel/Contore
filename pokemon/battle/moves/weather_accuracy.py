from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..registry import register_move

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import MoveContext
    from ..move import Move

_RAIN = frozenset({ "rain", "heavy-rain" })
_SUN = frozenset({ "sun", "harsh-sun" })
_COLD = frozenset({ "hail", "snow" })


def _weather_accuracy_move(slug: str, never_misses_in: frozenset[str], half_in: frozenset[str] = frozenset(), min_gen: int = 1) -> type[Move]:
    @register_move(slug)
    class _WeatherAccuracyMove(BasicMove):
        async def on_modify_accuracy(self, ctx: MoveContext, target: Battler, accuracy: float) -> float | None:
            weather = ctx.field.weather_for(target)
            if min_gen > ctx.ruleset.number:
                return None
            if weather in never_misses_in:
                return float("inf")
            if weather in half_in:
                return 50.0
            return None
    _WeatherAccuracyMove.__name__ = slug.title().replace("-", "") + "Move"
    return _WeatherAccuracyMove


Thunder = _weather_accuracy_move("thunder", _RAIN, _SUN)
Hurricane = _weather_accuracy_move("hurricane", _RAIN, _SUN)
Blizzard = _weather_accuracy_move("blizzard", _COLD, min_gen=4)
BleakwindStormMove = _weather_accuracy_move("bleakwind-storm", _RAIN, _SUN)
WildboltStormMove = _weather_accuracy_move("wildbolt-storm", _RAIN, _SUN)
SandsearStormMove = _weather_accuracy_move("sandsear-storm", _RAIN, _SUN)
