from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice, randint

from ..ability_util import ally_blocks
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Disable, Encore, Taunt, ThroatChopped
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("taunt")
class TauntMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:taunt"):
            return
        if target.has(Taunt):
            ctx.log(bt("common.but_failed"))
            return
        gen = ctx.ruleset.number
        turns = 2 if gen <= 3 else randint(3, 5) if gen == 4 else 3
        if gen >= 5 and target.acted_this_turn:
            turns += 1
        target.add(Taunt(turns_remaining=turns), ctx.events)
        ctx.log(bt("moves.move_restriction.target_fell_taunt", target=target.name))


@register_move("disable")
class DisableMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:disable"):
            return
        if ctx.ruleset.number == 1:
            usable = [s.move_slug for s in target.moves.slots if s.pp > 0]
            if not usable or target.has(Disable):
                ctx.log(bt("common.but_failed"))
                return
            self._apply(ctx, target, choice(usable), randint(1, 8))
            return
        last_slug = target.last_move_slug
        if not last_slug or last_slug == "struggle" or target.last_move_powered:
            ctx.log(bt("common.but_failed"))
            return
        slot = next((s for s in target.moves.slots if s.move_slug == last_slug), None)
        if slot is None or slot.pp <= 0 or target.has(Disable):
            ctx.log(bt("common.but_failed"))
            return
        gen, acted = ctx.ruleset.number, target.acted_this_turn
        if gen == 2:
            turns = randint(2, 8)
        else:
            turns = (5 if acted else 4) if gen >= 5 else (randint(4, 7) if gen == 4 else randint(2, 5)) + (1 if acted else 0)
        self._apply(ctx, target, last_slug, turns)

    @staticmethod
    def _apply(ctx: MoveContext, target: Battler, slug: str, turns: int) -> None:
        target.add(Disable(move_slug=slug, turns_remaining=turns, counts_on_act=ctx.ruleset.number <= 2), ctx.events)
        ctx.log(bt("moves.move_restriction.target_spec_disabled", target=target.name, spec=ctx.engine.moves.spec(slug).display_name))


@register_move("encore")
class EncoreMove(Move):
    _FAIL_ENCORE = frozenset({
        "assist", "copycat", "encore", "me-first", "metronome", "mimic",
        "mirror-move", "nature-power", "sketch", "sleep-talk", "transform"
    })

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:encore"):
            return
        last_slug = target.last_move_slug
        if not last_slug or last_slug in self._FAIL_ENCORE or target.last_move_powered == "z":
            ctx.log(bt("common.but_failed"))
            return
        slot = next((s for s in target.moves.slots if s.move_slug == last_slug), None)
        if slot is None or slot.pp <= 0 or target.has(Encore):
            ctx.log(bt("common.but_failed"))
            return
        gen = ctx.ruleset.number
        turns = 3 if gen >= 5 else (randint(4, 8) if gen == 4 else randint(3, 6))
        if gen >= 5 and target.acted_this_turn:
            turns += 1
        target.add(Encore(move_slug=last_slug, turns_remaining=turns), ctx.events)
        ctx.log(bt("moves.move_restriction.target_got_encore", target=target.name))


@register_move("throat-chop")
class ThroatChopMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_secondary_effect(ctx, target)
        if target.fainted or target.has(ThroatChopped) or not ctx.hits_on_target:
            return
        if await ctx.events.first("on_suppress_secondary_effect", ctx):
            return
        target.add(ThroatChopped(), ctx.engine.events)
