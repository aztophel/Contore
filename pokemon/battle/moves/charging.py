from __future__ import annotations

from ..ability_util import lose_held_item, weather_suppressed
from ..basic_move import BasicMove
from ..context import MoveContext
from ..registry import register_move
from ..stats import apply_stat_change
from ..volatile import Charging


def _charge_move(slug: str, charge_message: str, *, weather_skip: str | None = None, charge_boost: tuple[str, int] | None = None):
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
            return charge_message.format(name=user.name)
    _ChargeMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ChargeMove


FlyMove = _charge_move("fly", "**{name}** flew up high!")
DigMove = _charge_move("dig", "**{name}** dug a hole!")
DiveMove = _charge_move("dive", "**{name}** hid underwater!")
BounceMove = _charge_move("bounce", "**{name}** sprang up!")
PhantomForceMove = _charge_move("phantom-force", "**{name}** vanished instantly!")
ShadowForceMove = _charge_move("shadow-force", "**{name}** vanished instantly!")
RazorWindMove = _charge_move("razor-wind", "**{name}** whipped up a whirlwind!")
SkyAttackMove = _charge_move("sky-attack", "**{name}** is glowing!")
SolarBeamMove = _charge_move("solar-beam", "**{name}** took in sunlight!", weather_skip="sun")
SkullBashMove = _charge_move("skull-bash", "**{name}** tucked in its head!", charge_boost=("def", 1))
FreezeShockMove = _charge_move("freeze-shock", "**{name}** became cloaked in a freezing light!")
IceBurnMove = _charge_move("ice-burn", "**{name}** became cloaked in freezing air!")
GeomancyMove = _charge_move("geomancy", "**{name}** is absorbing power!")
