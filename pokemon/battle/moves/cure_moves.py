from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability_util import attacker_breaks_mold
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Substitute
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


def _cure(mon: Battler) -> bool:
    if mon.fainted or not mon.vitals.status:
        return False
    mon.vitals.status = None
    mon.vitals.status_turns = 0
    return True


def _party(ctx: MoveContext) -> list:
    side = ctx.battle.field.side_of(ctx.user)
    return [b for b in list(side.active) + list(side.bench) if b is not None]


class _TeamCure(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    def skips(self, ctx: MoveContext, ally: Battler) -> bool:
        return False

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        ctx.log(bt("moves.cure_moves.bell_chimed") if ctx.move.slug == "heal-bell" else bt("moves.cure_moves.soothing_aroma_wafted_through"))
        cured = False
        for ally in _party(ctx):
            if ally is not ctx.user and not attacker_breaks_mold(ctx) and self.skips(ctx, ally):
                continue
            cured = _cure(ally) or cured
        if not cured and ctx.ruleset.number >= 6:
            ctx.log(bt("common.but_failed"))


@register_move("heal-bell")
class HealBellMove(_TeamCure):
    def skips(self, ctx: MoveContext, ally: Battler) -> bool:
        ab, gen = ally.effective_ability(), ctx.ruleset.number
        if gen >= 8:
            return ab in ("soundproof", "good-as-gold")
        if gen >= 6 or gen <= 4:
            return ab == "soundproof"
        return False


@register_move("aromatherapy")
class AromatherapyMove(_TeamCure):
    def skips(self, ctx: MoveContext, ally: Battler) -> bool:
        if ctx.ruleset.number < 6:
            return False
        return ally.effective_ability() in ("sap-sipper", "good-as-gold") or (ally.has(Substitute) and ctx.ruleset.number >= 6)


@register_move("refresh")
class RefreshMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.vitals.status in (None, "sleep", "freeze") or not _cure(user):
            ctx.log(bt("common.but_failed"))
            return
        ctx.log(bt("moves.cure_moves.user_became_healthy", user=user.name))
