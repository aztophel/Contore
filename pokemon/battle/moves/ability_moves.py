from __future__ import annotations
from typing import TYPE_CHECKING

from ...dex.gamedata import ability_flag
from ..ability_util import set_ability
from ..move import Move
from ..registry import register_move
from ..volatile import DestinyBond, FocusEnergy
from ..volatile_base import GastroAcid
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


def _pretty(slug: str) -> str:
    return slug.replace("-", " ").title()


async def _end_ability(ctx: Context, owner: Battler) -> None:
    inst = ctx.engine.abilities.get(owner.identity.ability_slug)
    leave = getattr(inst, "_leave", None)
    if leave is not None:
        await leave(ctx, owner)


async def _start_ability(ctx: Context, owner: Battler) -> None:
    inst = ctx.engine.abilities.get(owner.identity.ability_slug)
    start = getattr(inst, "on_switch_in", None)
    if start is not None:
        await start(ctx, owner)


async def _give_ability(ctx: Context, target: Battler, new_slug: str, *, announce: bool = True) -> bool:
    old_slug = target.identity.ability_slug
    if _shielded(target) or ability_flag(old_slug, "cantsuppress") or ability_flag(new_slug, "cantsuppress"):
        return False
    await _end_ability(ctx, target)
    set_ability(ctx, target, new_slug)
    if announce:
        ctx.log(bt("moves.ability_moves.ability_became", target=target.name, ability=_pretty(new_slug)))
    await _start_ability(ctx, target)
    return True


def _shielded(mon: Battler) -> bool:
    return mon.effective_item() == "Ability Shield"


def _failed(ctx: MoveContext) -> None:
    ctx.log(bt("common.but_failed"))


@register_move("entrainment")
class Entrainment(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        mine, theirs = user.identity.ability_slug, target.identity.ability_slug
        if (target is user or mine == theirs or ability_flag(theirs, "cantsuppress") or theirs == "truant" or ability_flag(mine, "noentrain")
                or not await _give_ability(ctx, target, mine)):
            _failed(ctx)


@register_move("role-play")
class RolePlay(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        mine, theirs = user.identity.ability_slug, target.identity.ability_slug
        if (mine == theirs or ability_flag(theirs, "failroleplay") or ability_flag(mine, "cantsuppress")
                or not await _give_ability(ctx, user, theirs)):
            _failed(ctx)


@register_move("simple-beam")
class SimpleBeam(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        theirs = target.identity.ability_slug
        if ability_flag(theirs, "cantsuppress") or theirs in ("simple", "truant") or not await _give_ability(ctx, target, "simple"):
            _failed(ctx)


@register_move("worry-seed")
class WorrySeed(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        theirs = target.identity.ability_slug
        if theirs in ("truant", "insomnia") or ability_flag(theirs, "cantsuppress") or not await _give_ability(ctx, target, "insomnia"):
            _failed(ctx)
            return
        if target.vitals.status == "sleep":
            target.vitals.status = None
            target.vitals.status_turns = 0
            ctx.log(bt("moves.ability_moves.target_woke_up", target=target.name))


@register_move("skill-swap")
class SkillSwap(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        mine, theirs = user.identity.ability_slug, target.identity.ability_slug
        if (target is user or _shielded(user) or _shielded(target)
                or ability_flag(mine, "failskillswap") or ability_flag(theirs, "failskillswap")
                or (ctx.ruleset.number <= 5 and mine == theirs)):
            _failed(ctx)
            return
        await _end_ability(ctx, user)
        await _end_ability(ctx, target)
        set_ability(ctx, user, theirs)
        set_ability(ctx, target, mine)
        ctx.log(bt("moves.ability_moves.user_swapped_abilities_target", user=user.name, target=target.name))
        await _start_ability(ctx, user)
        await _start_ability(ctx, target)


async def suppress_ability(ctx: MoveContext, target: Battler) -> bool:
    slug = target.identity.ability_slug
    if _shielded(target) or ability_flag(slug, "cantsuppress") or target.has(GastroAcid):
        return False
    await _end_ability(ctx, target)
    inst = ctx.engine.abilities.get(slug)
    target.remove(type(inst), ctx.events)
    target.add(GastroAcid(), ctx.events)
    ctx.log(bt("moves.ability_moves.target_ability_suppressed", target=target.name))
    return True


@register_move("gastro-acid")
class GastroAcidMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if not await suppress_ability(ctx, target):
            _failed(ctx)


@register_move("soak")
class Soak(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.effective_types() == ["Water"]:
            _failed(ctx)
            return
        target.type_override = ["Water"]
        ctx.log(bt("moves.ability_moves.target_transformed_into_water", target=target.name))


@register_move("destiny-bond")
class DestinyBondMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(DestinyBond):
            user.remove(DestinyBond, ctx.events)
            if ctx.ruleset.number >= 7:
                _failed(ctx)
                return
        user.add(DestinyBond(), ctx.events)
        ctx.log(bt("moves.ability_moves.user_trying_take_foe", user=user.name))


@register_move("focus-energy")
class FocusEnergyMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.has(FocusEnergy):
            _failed(ctx)
            return
        user.add(FocusEnergy(), ctx.events)
        ctx.log(bt("common.user_getting_pumped", user=user.name))


@register_move("doodle")
class DoodleMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        theirs = target.identity.ability_slug
        user = ctx.user
        if user.identity.ability_slug == theirs or not await _give_ability(ctx, user, theirs):
            _failed(ctx)
            return
        ally = next((b for b in user.side.active if b is not None and b is not user and not b.fainted), None) if user.side else None
        if ally is not None:
            await _give_ability(ctx, ally, theirs)
