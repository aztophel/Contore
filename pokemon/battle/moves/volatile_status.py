from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability_util import ally_blocks
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..volatile import Attract, Nightmare, PerishSong, LeechSeed, Substitute
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("attract")
class AttractMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:attract"):
            return
        user_gender = ctx.user.identity.gender
        target_gender = target.identity.gender
        opposite = {"male": "female", "female": "male"}.get(target_gender)
        if target.has(Attract) or opposite is None or user_gender != opposite:
            ctx.log(bt("common.but_failed"))
            return
        target.add(Attract(source_id=ctx.user.id), ctx.events)
        ctx.log(bt("moves.volatile_status.target_fell_love", target=target.name))
        await target.consult("on_attract", ctx, ctx.user)


@register_move("nightmare")
class NightmareMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.vitals.status != "sleep" or target.has(Nightmare):
            ctx.log(bt("common.but_failed"))
            return
        target.add(Nightmare(), ctx.events)
        ctx.log(bt("moves.volatile_status.target_began_having_nightmare", target=target.name))


@register_move("perish-song")
class PerishSongMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(PerishSong):
            return
        target.add(PerishSong(), ctx.events)
        ctx.log(bt("moves.volatile_status.target_perish_count_at", target=target.name))


@register_move("substitute")
class SubstituteMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if user.has(Substitute):
            return bt("common.but_failed")
        cost = user.vitals.max_hp // 4
        if user.vitals.hp <= cost:
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        cost = target.vitals.max_hp // 4
        target.vitals.hp -= cost
        target.add(Substitute(hp=cost), ctx.battle.engine.events)
        ctx.log(bt("moves.volatile_status.target_put_substitute", target=target.name))


@register_move("leech-seed")
class LeechSeedMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(LeechSeed):
            ctx.log(bt("common.but_failed"))
            return
        if "Grass" in target.effective_types():
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return
        immune = await target.consult_first("on_type_immunity", ctx, self.spec.type_name)
        if immune:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            return
        target.add(LeechSeed(source_id=ctx.user.id), ctx.battle.engine.events)
        ctx.log(bt("moves.volatile_status.target_seeded", target=target.name))
