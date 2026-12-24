from __future__ import annotations

from typing import TYPE_CHECKING

from ..dex.species import get_default_repository as get_species_repo
from .forms import set_battle_form
from .gimmick_data import DYNAMAX_TURNS, dynamax_hp_ratio
from .gimmicks import gimmick_owner, gimmick_status, gmax_for, z_option
from .moves.gimmick_moves import make_max_move, make_z_move
from .volatile import Substitute, Torment
from .volatile_base import DynamaxState
from .text import bt

SHEDINJA_ID = 292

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


def _find_gmax_form(user: Battler):
    species = get_species_repo().get(user.identity.species_id)
    if species is None:
        return None
    forms = [f for f in getattr(species, "forms", ()) if "-gmax" in f.slug]
    if not forms:
        return None
    current = user.identity.form_slug or ""

    match = next((f for f in forms if current and f.slug.startswith(current + "-")), None)
    if match is not None:
        return match
    if len(forms) == 1:
        return forms[0]

    form_slugs = {f.slug for f in species.forms}
    default_gmax = [f for f in forms if f.slug[:-len("-gmax")] not in form_slugs]
    return min(default_gmax or forms, key=lambda f: len(f.slug))


async def perform_dynamax(engine: BattleEngine, ctx: BattleContext, user: Battler) -> None:
    side, owner = user.require_side(), gimmick_owner(user)
    side.gear_used.setdefault("dynamax", set()).add(owner)
    user.remove(Substitute, engine.events)
    user.remove(Torment, engine.events)
    user.dynamax_turns = DYNAMAX_TURNS
    user.undynamaxed_max_hp = user.vitals.max_hp
    if user.identity.species_id != SHEDINJA_ID: # shedinja doesn't get any extra hp
        ratio = dynamax_hp_ratio(user.dynamax_level)
        user.vitals.max_hp = int(user.vitals.max_hp * ratio)
        user.vitals.hp = int(user.vitals.hp * ratio)
    user.choice_locked_move = None
    user.add(DynamaxState(), engine.events)

    gigantamax = gmax_for(user) is not None
    form = _find_gmax_form(user) if gigantamax else None
    if form is not None and user.transformed_into is None:
        set_battle_form(engine, user, form.slug, announce=False)
        user.gmax_form_active = True
    engine.log.append(bt("gimmicks.user_gigantamaxed" if gigantamax else "gimmicks.user_dynamaxed", user=user.name))
