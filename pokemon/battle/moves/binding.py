from __future__ import annotations
from typing import TYPE_CHECKING

import random

from ..ability_util import ally_blocks
from ..basic_move import BasicMove
from ..context import MoveContext
from ..move import Move
from ..registry import register_move
from ..text import bt
from ..volatile import Binding, Yawn, Gen1Trapped, Gen1Trapping, Substitute, Trapped
from .misc_status import _failed
from dataclasses import dataclass

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("yawn")
class YawnMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await ally_blocks(ctx, target, "volatile:yawn"):
            return
        if target.has(Yawn) or target.vitals.status is not None or await target.consult_first("on_status_immunity", ctx, "sleep"):
            ctx.log(bt("common.but_failed"))
            return
        rules = ctx.field.terrain_rules
        blocked = rules.blocks_volatile(target, "yawn", ctx.field, ctx.ruleset.number) if rules else None
        if blocked:
            ctx.log(blocked)
            return
        target.add(Yawn(), ctx.events)
        ctx.log(bt("moves.binding.target_grew_drowsy", target=target.name))


def _start_gen1_trap(ctx: MoveContext, target: Battler, damage: int) -> None:
    if ctx.user.has(Gen1Trapping):
        return
    hits = random.choices([2, 3, 4, 5], weights=[3, 3, 1, 1])[0]
    ctx.user.add(Gen1Trapping(move_slug=ctx.move.slug, target_id=target.id, hits_left=hits - 1, damage=damage), ctx.events)
    if target.has(Gen1Trapped):
        target.remove(Gen1Trapped, ctx.events)
    target.add(Gen1Trapped(source_id=ctx.user.id), ctx.events)
    ctx.log(bt("moves.binding.target_trapped_move", target=target.name, move=ctx.move.spec.display_name))


def _binding_move(slug: str) -> type[Move]:
    @register_move(slug)
    class _BindingMove(BasicMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            hp_before = target.vitals.hp
            substitute = target.get(Substitute)
            sub_before = substitute.hp if substitute is not None else 0
            await super().on_hit(ctx, target)
            if ctx.hits_on_target <= 0 or target.fainted or ctx.hit_blocked:
                return
            if ctx.ruleset.number == 1:
                dealt = (hp_before - target.vitals.hp) or (sub_before - (substitute.hp if substitute is not None else 0))
                _start_gen1_trap(ctx, target, max(0, dealt))
                return
            if target.has(Binding):
                return
            band = ctx.user.effective_item() == "Binding Band"
            divisor = (6 if band else 8) if ctx.ruleset.number >= 6 else (8 if band else 16)
            grip = ctx.user.effective_item() == "Grip Claw"
            turns = (8 if grip else random.randint(5, 6)) if ctx.ruleset.number >= 5 else (6 if grip else random.randint(3, 6))
            turns -= 1
            target.add(Binding(
                source_id=ctx.user.id, bound_divisor=divisor, turns_remaining=turns,
            ), ctx.events)
            ctx.log(bt("moves.binding.target_trapped_move", target=target.name, move=ctx.move.spec.display_name))
    _BindingMove.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _BindingMove


WrapMove = _binding_move("wrap")
BindMove = _binding_move("bind")
FireSpinMove = _binding_move("fire-spin")
ClampMove = _binding_move("clamp")
WhirlpoolMove = _binding_move("whirlpool")
SandTombMove = _binding_move("sand-tomb")
MagmaStormMove = _binding_move("magma-storm")
InfestationMove = _binding_move("infestation")
SnapTrapMove = _binding_move("snap-trap")
ThunderCageMove = _binding_move("thunder-cage")


def _can_trap(ctx: MoveContext, target: Battler) -> bool:
    return not (ctx.ruleset.number >= 6 and "Ghost" in target.effective_types())


@register_move("mean-look")
@register_move("block")
@register_move("spider-web")
class MeanLookMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(Trapped) or not _can_trap(ctx, target):
            _failed(ctx)
            return
        target.add(Trapped(source_id=ctx.user.id), ctx.engine.events)
        ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=target.name))


@dataclass
class OctolockTrap(Trapped):
    slug: str = "octolock"

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        source = next((b for b in ctx.field.all_battlers() if b.id == self.source_id), None)
        if source is None or source.fainted or source.side is None or source not in source.side.active:
            owner.remove(OctolockTrap, ctx.engine.events)
            return
        if owner.fainted:
            return
        for stat in ("def", "spd"):
            msg = await owner.clamp_stage(ctx, stat, -1, from_foe=True)
            if msg:
                ctx.log(msg)


@register_move("octolock")
class OctolockMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if target.has(OctolockTrap) or not _can_trap(ctx, target):
            _failed(ctx)
            return
        target.add(OctolockTrap(source_id=ctx.user.id), ctx.engine.events)
        ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=target.name))


def _trapping_attack(slug: str):
    @register_move(slug)
    class _TrapAttack(BasicMove):
        async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
            await super().on_hit(ctx, target)
            if (not ctx.hit_landed or ctx.hit_substitute or target.fainted or target.has(Trapped) or not _can_trap(ctx, target)):
                return
            target.add(Trapped(source_id=ctx.user.id), ctx.engine.events)
            ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=target.name))
    _TrapAttack.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _TrapAttack


for _slug in ("thousand-waves", "spirit-shackle", "anchor-shot"):
    _trapping_attack(_slug)
