# TODO: put this in with the other entry abilities
from __future__ import annotations

from ..ability import Ability
from ..registry import register_ability
from ..text import bt


def party_order(side) -> list:
    return [b for b in side.active if b is not None] + list(side.bench)


def break_illusion(log, owner) -> None:
    if owner.illusion is None:
        return
    owner.illusion = None
    log(bt("common.owner_illusion_wore_off", owner=owner.name))


@register_ability("illusion")
class Illusion(Ability):
    async def on_before_switch_in(self, ctx, owner) -> None:
        owner.illusion = None
        side = owner.side
        if side is None:
            return
        party = party_order(side)
        if owner not in party:
            return
        for candidate in reversed(party[party.index(owner) + 1:]):
            if not candidate.fainted:
                owner.illusion = candidate
                break

    async def on_after_damaged(self, ctx, owner, damage: int) -> None:
        if owner.illusion is not None and owner in ctx.targets and (damage > 0 or owner.fainted):
            break_illusion(ctx.log, owner)

    async def on_faint(self, ctx, owner) -> None:
        owner.illusion = None
