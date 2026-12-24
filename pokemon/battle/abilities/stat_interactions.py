from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..registry import register_ability
from ..text import bt, stat_name

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


def _per_stat_immunity(slug: str, stat: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _PerStatImmunity(Ability):
        async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat_key: str) -> bool | None:
            if stat_key != stat or attacker_breaks_mold(ctx):
                return None
            ctx.log(bt("abilities.stat_interactions.owner_display_protected_title", owner=owner.name, display=display, title=stat_name(stat_key)))
            return True
    _PerStatImmunity.__name__ = display.replace(" ", "") + "Ability"
    return _PerStatImmunity


HyperCutter = _per_stat_immunity("hyper-cutter", "atk", "Hyper Cutter")
BigPecks = _per_stat_immunity("big-pecks", "def", "Big Pecks")
KeenEye = _per_stat_immunity("keen-eye", "acc", "Keen Eye")


async def _keen_eye_ignores_evasion(self: Ability, ctx: MoveContext, owner: Battler) -> bool | None:
    return True if owner is ctx.user and ctx.ruleset.number >= 6 else None


setattr(KeenEye, "on_ignore_evasion", _keen_eye_ignores_evasion)


@register_ability("illuminate")
class Illuminate(Ability):
    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat_key: str) -> bool | None:
        if stat_key != "acc" or ctx.ruleset.number < 9 or attacker_breaks_mold(ctx):
            return None
        ctx.log(bt("abilities.stat_interactions.owner_illuminate_protected_accuracy", owner=owner.name))
        return True

    async def on_ignore_evasion(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.user and ctx.ruleset.number >= 9 else None


@register_ability("minds-eye")
class MindsEye(Ability):
    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat_key: str) -> bool | None:
        if stat_key != "acc" or attacker_breaks_mold(ctx):
            return None
        ctx.log(bt("abilities.stat_interactions.owner_mind_eye_protected", owner=owner.name))
        return True

    async def on_ignore_evasion(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.user else None

    async def on_ignore_type_immunity(self, ctx: MoveContext, owner: Battler, move_type: str) -> bool | None:
        return True if owner is ctx.user and move_type in ("Normal", "Fighting") else None


@register_ability("unaware")
class Unaware(Ability):
    async def on_ignore_evasion(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.user else None

    async def on_ignore_defensive_boosts(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner is ctx.user else None

    async def on_ignore_accuracy_boost(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner in ctx.targets and not attacker_breaks_mold(ctx) else None

    async def on_ignore_offensive_boosts(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if owner in ctx.targets and not attacker_breaks_mold(ctx) else None


def _full_immunity(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _FullImmunity(Ability):
        async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat_key: str) -> bool | None:
            if attacker_breaks_mold(ctx):
                return None
            ctx.log(bt("abilities.stat_interactions.owner_display_prevents_stat", owner=owner.name, display=display))
            return True
    _FullImmunity.__name__ = display.replace(" ", "") + "Ability"
    return _FullImmunity


ClearBody = _full_immunity("clear-body", "Clear Body")
WhiteSmoke = _full_immunity("white-smoke", "White Smoke")
FullMetalBody = _full_immunity("full-metal-body", "Full Metal Body")


@register_ability("contrary")
class Contrary(Ability):
    async def on_modify_stat_change(self, ctx: Context, owner: Battler, stat: str, delta: int) -> int | None:
        return -delta


@register_ability("simple")
class Simple(Ability):
    async def on_modify_stat_change(self, ctx: Context, owner: Battler, stat: str, delta: int) -> int | None:
        if ctx.ruleset.number == 4:
            return None
        return delta * 2


@register_ability("mirror-armor")
class MirrorArmor(Ability):
    async def on_stat_drop_immunity(self, ctx, owner: Battler, key: str) -> bool | None:
        source = getattr(ctx, "user", None)
        if source is None or source is owner or source.fainted or attacker_breaks_mold(ctx) or getattr(ctx, "mirror_armor_active", False):
            return None
        ctx.mirror_armor_active = True
        try:
            ctx.log(bt("abilities.gap_fill.mirror_armor", owner=owner.name))
            msg = await source.clamp_stage(ctx, key, owner.incoming_drop or -1, from_foe=True)
            if msg:
                ctx.log(msg)
        finally:
            ctx.mirror_armor_active = False
        return True
