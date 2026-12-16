from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability_util import lose_held_item, weather_suppressed
from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..stats import apply_stat_change
from ..text import bt
from ..volatile import Charging

if TYPE_CHECKING:
    from ..move import Move


def _charge_move(slug: str, charge_message: str, *, weather_skip: str | None = None, charge_boost: tuple[str, int] | None = None) -> type[Move]:
    @register_move(slug)
    class _ChargeMove(BasicMove):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            user = ctx.user
            existing = user.get(Charging)
            if existing is not None and existing.move_slug == slug:
                user.remove(Charging, ctx.battle.engine.events)
                return None

            if charge_boost is not None:
                await apply_stat_change(ctx, user, *charge_boost)

            if user.effective_item() == "Power Herb":
                lose_held_item(user, ctx)
                return None

            if weather_skip is not None:
                if ctx.field.weather == weather_skip and not weather_suppressed(ctx.field):
                    return None

            user.add(Charging(move_slug=slug), ctx.battle.engine.events)
            return bt(charge_message, name=user.name)
    _ChargeMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ChargeMove


FlyMove = _charge_move("fly", "moves.charging.fly")
DigMove = _charge_move("dig", "moves.charging.dig")
DiveMove = _charge_move("dive", "moves.charging.dive")
BounceMove = _charge_move("bounce", "moves.charging.bounce")
PhantomForceMove = _charge_move("phantom-force", "moves.charging.phantom_force")
ShadowForceMove = _charge_move("shadow-force", "moves.charging.shadow_force")
RazorWindMove = _charge_move("razor-wind", "moves.charging.razor_wind")
SkyAttackMove = _charge_move("sky-attack", "moves.charging.sky_attack")
SolarBeamMove = _charge_move("solar-beam", "moves.charging.solar_beam", weather_skip="sun")
SkullBashMove = _charge_move("skull-bash", "moves.charging.skull_bash", charge_boost=("def", 1))
FreezeShockMove = _charge_move("freeze-shock", "moves.charging.freeze_shock")
IceBurnMove = _charge_move("ice-burn", "moves.charging.ice_burn")
GeomancyMove = _charge_move("geomancy", "moves.charging.geomancy")
SolarBladeMove = _charge_move("solar-blade", "moves.charging.solar_beam", weather_skip="sun")
MeteorBeamMove = _charge_move("meteor-beam", "moves.charging.meteor_beam", charge_boost=("spa", 1))
ElectroShotMove = _charge_move("electro-shot", "moves.charging.electro_shot", weather_skip="rain", charge_boost=("spa", 1))
