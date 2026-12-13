from __future__ import annotations
from typing import TYPE_CHECKING

import random
from dataclasses import dataclass

from ..basic_move import BasicMove
from ..fixed import modify_raw
from ..move import Move
from ..registry import register_move
from ..volatile import LockedMove
from ..volatile_base import Foresight, MiracleEye, UproarActive, Volatile
from ..text import bt

if TYPE_CHECKING:
    from ..context import Context
    from ..battler import Battler
    from ..context import MoveContext


def _failed(ctx: Context) -> None:
    ctx.log(bt("common.but_failed"))


def _type_of(ctx: MoveContext) -> str:
    return ctx.move_type or ctx.move.spec.type_name


@dataclass
class Charge(Volatile):
    slug: str = "charge"

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is ctx.user and _type_of(ctx) == "Electric":
            return modify_raw(power, 8192)
        return None

    async def _end(self, ctx: MoveContext, owner: Battler) -> None:
        if ctx.user is owner and ctx.move.slug != "charge" and (ctx.ruleset.number <= 8 or _type_of(ctx) == "Electric"):
            owner.remove(Charge, ctx.events)

    async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
        await self._end(ctx, owner)

    async def on_move_aborted(self, ctx: MoveContext, owner: Battler) -> None:
        await self._end(ctx, owner)


@register_move("charge")
class ChargeMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if not user.has(Charge):
            user.add(Charge(), ctx.events)
        ctx.log(bt("moves.volatile_moves.user_began_charging_power", user=user.name))


@dataclass
class DefenseCurled(Volatile):
    slug: str = "defense-curl"


@register_move("defense-curl")
class DefenseCurlMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if not ctx.user.has(DefenseCurled):
            ctx.user.add(DefenseCurled(), ctx.events)


class _RollingMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        if not user.has(LockedMove) and user.vitals.status != "sleep":
            user.add(LockedMove(move_slug=self.spec.slug, kind="rollout"), ctx.events)
        return await super().on_try_use(ctx)

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user = ctx.user
        lock = user.get(LockedMove)
        power = 30
        if lock is not None and lock.move_slug == self.spec.slug:
            if lock.hit_count:
                power *= 2 ** lock.hit_count
            if user.vitals.status != "sleep":
                lock.hit_count += 1
                if lock.hit_count < 5:
                    lock.turns_left = 2
        if user.has(DefenseCurled):
            power *= 2
        return power


@register_move("rollout")
class RolloutMove(_RollingMove):
    pass


@register_move("ice-ball")
class IceBallMove(_RollingMove):
    pass


class _RampageMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_blocked:
            return
        user = ctx.user
        lock = user.get(LockedMove)
        if lock is None:
            user.add(LockedMove(move_slug=self.spec.slug, kind="rampage", turns_left=2, true_duration=random.randint(2, 3)), ctx.events)
        elif lock.true_duration >= 2:
            lock.turns_left = 2

@register_move("outrage")
class OutrageMove(_RampageMove):
    pass


@register_move("thrash")
class ThrashMove(_RampageMove):
    pass


@register_move("petal-dance")
class PetalDanceMove(_RampageMove):
    pass


class _IdentifyMove(Move):
    volatile_cls: type = Foresight

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(self.volatile_cls):
            _failed(ctx)
            return
        target.add(self.volatile_cls(), ctx.events)
        ctx.log(bt("moves.volatile_moves.target_identified", target=target.name))


@register_move("recycle")
class RecycleMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        if user.identity.held_item or not user.last_item:
            _failed(ctx)
            return
        item, user.last_item = user.last_item, None
        user.identity.held_item = item
        user.unburden_active = False
        ctx.engine.sync_ability_and_item(user)
        ctx.log(bt("moves.volatile_moves.user_found_one_item", user=user.name, item=item))


@register_move("foresight")
class ForesightMove(_IdentifyMove):
    volatile_cls = Foresight


@register_move("odor-sleuth")
class OdorSleuthMove(_IdentifyMove):
    volatile_cls = Foresight


@register_move("miracle-eye")
class MiracleEyeMove(_IdentifyMove):
    volatile_cls = MiracleEye


@register_move("uproar")
class UproarMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        for side in ctx.engine.sides:
            for mon in side.alive_active():
                if mon.vitals.status == "sleep":
                    mon.vitals.status = None
                    mon.vitals.status_turns = 0
                    ctx.log(bt("moves.volatile_moves.mon_woke_up_uproar", mon=mon.name))
        return await super().on_try_use(ctx)

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if ctx.hit_blocked or user.has(LockedMove):
            return
        gen = ctx.ruleset.number
        turns = random.randint(2, 5) if gen <= 3 else random.randint(3, 6) if gen == 4 else 3
        user.add(LockedMove(move_slug=self.spec.slug, kind="uproar", turns_left=turns), ctx.events)
        user.add(UproarActive(), ctx.events)
        ctx.log(bt("moves.volatile_moves.user_caused_uproar", user=user.name))
