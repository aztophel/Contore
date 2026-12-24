from __future__ import annotations

from ..battler import Battler
from ..confusion import apply_confusion
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..stats import apply_stat_change
from ..status import inflict_status
from ..text import bt
from ..types import type_effectiveness
from .misc_status import _failed


def _status_ailment_move(slug: str, status: str) -> type[Move]:
    @register_move(slug)
    class _StatusAilmentMove(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            landed = await inflict_status(ctx, target, status, from_foe=target is not ctx.user)
            if not landed and not ctx.result.messages:
                ctx.log(bt("common.but_failed"))
    _StatusAilmentMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _StatusAilmentMove


PoisonPowderMove = _status_ailment_move("poison-powder", "poison")
StunSporeMove = _status_ailment_move("stun-spore", "paralysis")
SleepPowderMove = _status_ailment_move("sleep-powder", "sleep")
SporeMove = _status_ailment_move("spore", "sleep")
class GlareMove(_status_ailment_move("glare", "paralysis")):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if ctx.ruleset.number == 3 and "Ghost" in target.effective_types():
            ctx.log(bt("common.doesnt_affect_target_2", target=target.name))
            return
        await super().on_hit(ctx, target)


register_move("glare")(GlareMove)
WillOWispMove = _status_ailment_move("will-o-wisp", "burn")
SingMove = _status_ailment_move("sing", "sleep")
HypnosisMove = _status_ailment_move("hypnosis", "sleep")
LovelyKissMove = _status_ailment_move("lovely-kiss", "sleep")
GrassWhistleMove = _status_ailment_move("grass-whistle", "sleep")
PoisonGasMove = _status_ailment_move("poison-gas", "poison")


@register_move("dark-void")
class DarkVoidMove(Move):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        if ctx.ruleset.number >= 7 and ctx.user.identity.species_name != "Darkrai":
            return bt("common.but_failed")
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        landed = await inflict_status(ctx, target, "sleep", from_foe=target is not ctx.user)
        if not landed and not ctx.result.messages:
            ctx.log(bt("common.but_failed"))


@register_move("toxic")
class ToxicMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        landed = await inflict_status(ctx, target, "bad_poison", from_foe=target is not ctx.user)
        if not landed and not ctx.result.messages:
            ctx.log(bt("common.but_failed"))


def _confusion_move(slug: str, *, target_boost: tuple[str, int] | None = None) -> type[Move]:
    @register_move(slug)
    class _ConfusionMove(Move):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            if target_boost:
                await apply_stat_change(ctx, target, *target_boost)
            await apply_confusion(ctx, target, announce_failure=not target_boost)
    _ConfusionMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ConfusionMove


ConfuseRayMove = _confusion_move("confuse-ray")
SupersonicMove = _confusion_move("supersonic")
SweetKissMove = _confusion_move("sweet-kiss")
SwaggerMove = _confusion_move("swagger", target_boost=("atk", 2))
FlatterMove = _confusion_move("flatter", target_boost=("spa", 1))
TeeterDanceMove = _confusion_move("teeter-dance")


@register_move("thunder-wave")
class ThunderWaveMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if type_effectiveness(self.spec.type_name, target.effective_types(), ruleset=ctx.ruleset) == 0.0:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            ctx.result.failed = True
            return
        immune = await target.consult_first("on_type_immunity", ctx, self.spec.type_name)
        if immune:
            ctx.log(bt("common.doesnt_affect_target", target=target.name))
            ctx.result.failed = True
            return
        landed = await inflict_status(ctx, target, "paralysis")
        if not landed and not ctx.result.messages:
            ctx.log(bt("common.but_failed"))


@register_move("psycho-shift")
class PsychoShiftMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        status = user.vitals.status
        if not status or target.vitals.status:
            _failed(ctx)
            return
        if not await inflict_status(ctx, target, status, from_foe=False):
            _failed(ctx)
            return
        user.vitals.status, user.vitals.status_turns, user.vitals.toxic_counter = None, 0, 0
        ctx.log(bt("moves.gap_fill.status_shifted", user=user.name))
