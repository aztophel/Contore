from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..move_spec import MoveCategory
from ..registry import register_move
from ..volatile import FocusPunchCharge, MustRecharge
from ..text import bt
from ..abilities.field_effects import Terrain

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("fake-out")
class FakeOutMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return bt("common.but_failed") if ctx.user.move_actions > 1 else None


@register_move("sucker-punch")
class SuckerPunchMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        targets = await self.get_targets(ctx)
        if not targets:
            return None
        target = targets[0]
        engine = ctx.battle.engine
        queued = engine.will_move(target)
        if queued is None or target.has(MustRecharge):
            return bt("common.but_failed")
        if engine.moves.spec(queued.move_slug).category is MoveCategory.STATUS and queued.move_slug != "me-first":
            return bt("common.but_failed")
        return None


@register_move("dream-eater")
class DreamEaterMove(BasicMove):
    async def on_try_immunity(self, ctx: MoveContext, target: Battler) -> bool:
        return target.vitals.status == "sleep" or target.effective_ability() == "comatose"


@register_move("snore")
class SnoreMove(BasicMove):
    def can_use_while_asleep(self) -> bool:
        return True

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        u = ctx.user
        return None if (u.vitals.status == "sleep" or u.effective_ability() == "comatose") else bt("common.but_failed")


@register_move("last-resort")
class LastResortMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        slots = ctx.user.moves.slots
        if len(slots) < 2:
            return bt("common.but_failed")
        has_self = False
        for s in slots:
            if s.move_slug == "last-resort":
                has_self = True
            elif not s.used:
                return bt("common.but_failed")
        return None if has_self else bt("common.but_failed")


@register_move("focus-punch")
class FocusPunchMove(BasicMove):
    async def on_before_turn(self, ctx: MoveContext) -> None:
        ctx.user.add(FocusPunchCharge(), ctx.battle.engine.events)
        ctx.log(bt("moves.conditional_fail.user_tightening_focus", user=ctx.user.name))

    async def before_move_callback(self, ctx: MoveContext) -> bool:
        charge = ctx.user.get(FocusPunchCharge)
        if charge is not None and charge.lost_focus:
            ctx.log(bt("moves.conditional_fail.user_lost_focus_couldnt", user=ctx.user.name))
            return True
        return False


@register_move("first-impression")
class FirstImpressionMove(FakeOutMove):
    pass


@register_move("thunderclap")
class ThunderclapMove(SuckerPunchMove):
    pass


@register_move("upper-hand")
class UpperHandMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        targets = await self.get_targets(ctx)
        if not targets:
            return None
        engine = ctx.engine
        queued = engine.will_move(targets[0])
        if queued is None:
            return bt("common.but_failed")
        spec = engine.moves.spec(queued.move_slug)
        if spec.category is MoveCategory.STATUS or spec.priority <= 0:
            return bt("common.but_failed")
        return None


@register_move("poltergeist")
class PoltergeistMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        targets = await self.get_targets(ctx)
        if targets and not targets[0].identity.held_item:
            return bt("common.but_failed")
        return None


@register_move("belch")
class BelchMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.ate_berry else bt("common.but_failed")


@register_move("shell-trap")
class ShellTrapMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        user = ctx.user
        hit = user.last_damage_turn == ctx.engine.turn_number and user.last_damage_category is MoveCategory.PHYSICAL
        return None if hit else bt("moves.gap_fill.shell_trap_not_set", user=user.name)


@register_move("steel-roller")
class SteelRollerMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.field.get(Terrain) is not None else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        await super().on_hit(ctx, target)
        if ctx.hit_landed and ctx.field.remove(Terrain, ctx.engine.events) is not None:
            ctx.log(bt("moves.misc_status.terrain_disappeared"))
