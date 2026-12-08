from __future__ import annotations

import random
from typing import TYPE_CHECKING

from .move_spec import MoveTarget

if TYPE_CHECKING:
    from .battler import Battler
    from .context import MoveContext
    from .field import Side


def needs_target_prompt(target: MoveTarget, side: Side) -> bool:
    if target not in (MoveTarget.SELECTED_POKEMON, MoveTarget.USER_OR_ALLY):
        return False
    return len([b for b in side.active if b is not None]) > 1


def target_choices(target: MoveTarget, user: Battler, user_side: Side, opp_side: Side) -> list[Battler]:
    def alive(side: Side) -> list[Battler]:
        return [b for b in side.active if b is not None and not b.fainted]
    allies = [b for b in alive(user_side) if b is not user]
    if target is MoveTarget.USER_OR_ALLY:
        return allies
    return alive(opp_side) + allies


def resolve_targets(target: MoveTarget, ctx: MoveContext) -> list[Battler]:
    field = ctx.battle.field
    user = ctx.user
    user_side = field.side_of(user)
    opp_side = field.other_side(user_side)

    def alive(battlers: list[Battler | None]) -> list[Battler]:
        return [b for b in battlers if b is not None and not b.fainted]

    if target is MoveTarget.SELECTED_POKEMON:
        if ctx.targets:
            live = [t for t in ctx.targets if not t.fainted]
            if live:
                return live
            if all(field.side_of(t) is opp_side for t in ctx.targets):
                foes = alive(opp_side.active)
                return [random.choice(foes)] if foes else []
            return []
        return alive(opp_side.active)[:1]

    if target is MoveTarget.RANDOM_OPPONENT:
        opponents = alive(opp_side.active)
        return [random.choice(opponents)] if opponents else []

    if target is MoveTarget.ALL_OPPONENTS:
        return alive(opp_side.active)

    if target is MoveTarget.ALL_OTHER_POKEMON:
        return alive(opp_side.active) + [b for b in alive(user_side.active) if b is not user]

    if target is MoveTarget.USER:
        return [user]

    if target is MoveTarget.USER_OR_ALLY:
        if ctx.targets:
            return [t for t in ctx.targets if not t.fainted]
        allies = [b for b in alive(user_side.active) if b is not user]
        return allies[:1] or [user]

    if target is MoveTarget.USER_AND_ALLIES:
        return alive(user_side.active)

    if target is MoveTarget.ALL_POKEMON:
        return alive(user_side.active) + alive(opp_side.active)

    if target is MoveTarget.OPPONENTS_FIELD:
        return alive(opp_side.active)[:1]

    return []
