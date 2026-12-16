from __future__ import annotations
from typing import TYPE_CHECKING

import random
from dataclasses import dataclass

from ..basic_move import BasicMove
from ..fixed import modify_raw
from ..move import Move
from ..registry import register_move
from ..volatile import LockedMove, Trapped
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


@dataclass
class LaserFocus(Volatile):
    slug: str = "laser-focus"
    turns_left: int = 2

    async def on_modify_crit_stage(self, ctx: MoveContext, owner, stage: int) -> int | None:
        return stage + 5 if ctx.user is owner else None

    async def on_end_turn(self, ctx, owner) -> None:
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(LaserFocus, ctx.engine.events)


@dataclass
class TarShot(Volatile):
    slug: str = "tar-shot"

    async def on_modify_type_effectiveness(self, ctx: MoveContext, owner, effectiveness: float) -> float | None:
        if owner is ctx.current_target and ctx.move_type == "Fire" and effectiveness > 0:
            return effectiveness * 2
        return None


@dataclass
class SaltCured(Volatile):
    slug: str = "salt-cure"

    async def on_end_turn(self, ctx, owner) -> None:
        if owner.fainted or owner.effective_ability() == "magic-guard":
            return
        types = owner.effective_types()
        amount = max(1, owner.vitals.max_hp // (4 if ("Water" in types or "Steel" in types) else 8))
        owner.vitals.hp = max(0, owner.vitals.hp - amount)
        ctx.log(bt("moves.volatile_moves.owner_hurt_salt_cure", owner=owner.name, amount=amount))


@dataclass
class SyrupCoated(Volatile):
    slug: str = "syrup-bomb"
    turns_left: int = 3
    source_id: object = None

    async def on_end_turn(self, ctx, owner) -> None:
        if owner.fainted:
            return
        source = next((b for b in ctx.field.all_battlers() if b.id == self.source_id), None)
        if source is None or source.fainted:
            owner.remove(SyrupCoated, ctx.engine.events)
            return
        msg = await owner.clamp_stage(ctx, "spe", -1, from_foe=True)
        if msg:
            ctx.log(msg)
        self.turns_left -= 1
        if self.turns_left <= 0:
            owner.remove(SyrupCoated, ctx.engine.events)


@dataclass
class GlaiveRushDrawback(Volatile):
    slug: str = "glaive-rush"

    async def on_modify_damage_taken(self, ctx: MoveContext, owner, damage: int) -> int | None:
        return damage * 2 if owner is ctx.current_target else None

    async def on_set_accuracy(self, ctx: MoveContext, owner, value: float) -> float | None:
        return float("inf") if owner is ctx.current_target else None

    async def on_prepare_hit(self, ctx: MoveContext, owner) -> None:
        owner.remove(GlaiveRushDrawback, ctx.engine.events)


@dataclass
class NoRetreatTrap(Trapped):
    slug: str = "no-retreat"


@register_move("laser-focus")
class LaserFocusMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        if user.has(LaserFocus):
            ctx.log(bt("common.but_failed"))
            return
        user.add(LaserFocus(), ctx.engine.events)
        ctx.log(bt("moves.volatile_moves.user_concentrated", user=user.name))


@register_move("no-retreat")
class NoRetreatMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return bt("common.but_failed") if ctx.user.has(NoRetreatTrap) else None

    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if not user.has(NoRetreatTrap) and "Ghost" not in user.effective_types():
            user.add(NoRetreatTrap(source_id=user.id), ctx.engine.events)
            ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=user.name))


@register_move("jaw-lock")
class JawLockMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        user = ctx.user
        if not ctx.hit_landed or user.fainted or target.fainted or user.has(Trapped) or target.has(Trapped):
            return
        if "Ghost" in user.effective_types() or "Ghost" in target.effective_types():
            return
        user.add(Trapped(source_id=target.id), ctx.engine.events)
        target.add(Trapped(source_id=user.id), ctx.engine.events)
        ctx.log(bt("moves.volatile_moves.neither_can_switch", user=user.name, target=target.name))


@register_move("tar-shot")
class TarShotMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if not target.has(TarShot):
            target.add(TarShot(), ctx.engine.events)
            ctx.log(bt("moves.volatile_moves.target_weaker_to_fire", target=target.name))


@register_move("magic-powder")
class MagicPowderMove(Move):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        if target.effective_types() == ["Psychic"] or target.terastallized:
            ctx.log(bt("common.but_failed"))
            return
        target.type_override = ["Psychic"]
        ctx.log(bt("moves.volatile_moves.target_type_changed_psychic", target=target.name))


@register_move("salt-cure")
class SaltCureMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_landed and not target.fainted and not target.has(SaltCured):
            target.add(SaltCured(), ctx.engine.events)
            ctx.log(bt("moves.volatile_moves.target_salt_cured", target=target.name))


@register_move("syrup-bomb")
class SyrupBombMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_landed and not target.fainted and not target.has(SyrupCoated):
            target.add(SyrupCoated(source_id=ctx.user.id), ctx.engine.events)
            ctx.log(bt("moves.volatile_moves.target_sticky_syrup", target=target.name))


@register_move("glaive-rush")
class GlaiveRushMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        user = ctx.user
        if connected and not user.fainted and not user.has(GlaiveRushDrawback):
            user.add(GlaiveRushDrawback(), ctx.engine.events)
