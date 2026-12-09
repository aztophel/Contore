from __future__ import annotations

from ..ability import Ability
from ..registry import register_ability


def party_order(side) -> list:
    """Approximates Showdown's party order: the Pokémon in the field slots first, then the bench."""
    return [b for b in side.active if b is not None] + list(side.bench)


def break_illusion(log, owner) -> None:
    if owner.illusion is None:
        return
    owner.illusion = None
    log(f"**{owner.name}**'s illusion wore off!")


@register_ability("illusion")
class Illusion(Ability):
    """Zoroark disguises itself as the last healthy Pokémon behind it in the party until it takes a damaging hit."""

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
