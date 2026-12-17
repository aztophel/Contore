# TODO: move these into proper files

from __future__ import annotations
from typing import TYPE_CHECKING

from dataclasses import dataclass

from ..abilities.field_effects import Terrain
from ..basic_move import BasicMove
from ..context import MoveContext
from ..held_items.gap_fill import eat_stolen_berry
from ..move import Move
from ..move_spec import MoveCategory
from ..registry import register_move
from ..stats import apply_stat_change
from ..text import bt
from ..volatile import Trapped
from .self_boost import lose_hp
from .recharge import _recharge_move
from .self_faint import damp_blocker
from .fixed_damage import _check_type_immunity, apply_fixed_damage
from .volatile_moves import _RampageMove

if TYPE_CHECKING:
    from ..battler import Battler


def _failed(ctx: MoveContext) -> None:
    ctx.log(bt("common.but_failed"))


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


for _slug in ("blast-burn", "frenzy-plant", "hydro-cannon", "eternabeam", "prismatic-laser", "meteor-assault"):
    _recharge_move(_slug)


@register_move("raging-fury")
class RagingFuryMove(_RampageMove):
    pass


@register_move("ruination")
class RuinationMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, max(1, target.vitals.hp // 2))


def _blow_up_half_hp(slug: str):
    @register_move(slug)
    class _HalfHpRecoil(BasicMove):
        async def on_try_use(self, ctx: MoveContext) -> str | None:
            holder = damp_blocker(ctx)
            if holder is not None:
                return bt("moves.self_faint.holder_damp_prevents_user", holder=holder.name, user=ctx.user.name, name=self.spec.display_name)
            return None

        async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
            await super().on_after_move(ctx, connected)
            user = ctx.user
            if user.fainted or user.effective_ability() == "magic-guard":
                return
            lose_hp(ctx, user, (user.vitals.max_hp + 1) // 2, "moves.later_gen.hurt_by_recoil")
            if user.fainted:
                ctx.log(bt("common.target_fainted", target=user.name))
    _HalfHpRecoil.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _HalfHpRecoil


for _slug in ("mind-blown", "chloroblast"):
    _blow_up_half_hp(_slug)


def _first_mover_double(slug: str):
    @register_move(slug)
    class _MovesFirst(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            return (self.spec.base_power or 85) * 2 if not target.acted_this_turn else None
    _MovesFirst.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _MovesFirst


for _slug in ("bolt-beak", "fishious-rend"):
    _first_mover_double(_slug)


@register_move("burning-jealousy")
class BurningJealousyMove(BasicMove):
    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        if target.stat_raised_turn == ctx.engine.turn_number:
            await super().on_secondary_effect(ctx, target)


@register_move("belch")
class BelchMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.ate_berry else bt("common.but_failed")


@register_move("stuff-cheeks")
class StuffCheeksMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        item = ctx.user.identity.held_item
        return None if item and item.endswith("Berry") and ctx.user.effective_ability() != "klutz" else bt("common.but_failed")

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        from ..ability_util import lose_held_item
        lose_held_item(ctx.user, ctx)
        await apply_stat_change(ctx, ctx.user, "def", 2)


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


@register_move("bug-bite")
@register_move("pluck")
class BugBiteMove(BasicMove):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        berry = target.identity.held_item or ""
        await super().on_hit(ctx, target)
        if (not ctx.hit_landed or ctx.hit_substitute or target.fainted or ctx.user.fainted or not berry.endswith("Berry")
                or target.identity.held_item != berry or target.effective_ability() == "sticky-hold"):
            return
        target.identity.held_item = None
        ctx.engine.sync_ability_and_item(target)
        await eat_stolen_berry(ctx, ctx.user, berry)
