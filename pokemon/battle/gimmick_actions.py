from __future__ import annotations

from typing import TYPE_CHECKING

from .gimmick_data import DYNAMAX_LEVEL_RATIO, DYNAMAX_TURNS
from .gimmicks import gimmick_owner, gimmick_status, z_option
from .moves.gimmick_moves import make_max_move, make_z_move
from .volatile import Substitute, Torment
from .volatile_base import DynamaxState
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .context import BattleContext
    from .engine import BattleEngine
    from .move import Move


def powered_move(engine: BattleEngine, user: Battler, move: Move, gimmick: str | None) -> tuple[Move, bool]:
    slug = move.slug
    if slug == "struggle":
        return move, False
    if user.dynamax_turns:
        return make_max_move(engine, user, move), True

    if gimmick == "z":
        option = z_option(engine, user, slug)
        if option is not None and gimmick_status(engine, user, "z") == "ready":
            side, owner = user.require_side(), gimmick_owner(user)
            side.gear_used.setdefault("z", set()).add(owner)
            return make_z_move(engine, user, move, option), True
    return move, False


async def perform_dynamax(engine: BattleEngine, ctx: BattleContext, user: Battler) -> None:
    side, owner = user.require_side(), gimmick_owner(user)
    side.gear_used.setdefault("dynamax", set()).add(owner)
    user.remove(Substitute, engine.events)
    user.remove(Torment, engine.events)
    user.dynamax_turns = DYNAMAX_TURNS
    user.undynamaxed_max_hp = user.vitals.max_hp
    user.vitals.max_hp = int(user.vitals.max_hp * DYNAMAX_LEVEL_RATIO)
    user.vitals.hp = int(user.vitals.hp * DYNAMAX_LEVEL_RATIO)
    user.choice_locked_move = None
    user.add(DynamaxState(), engine.events)
    engine.log.append(bt("gimmicks.user_dynamaxed", user=user.name))
