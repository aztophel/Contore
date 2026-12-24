from __future__ import annotations
from typing import TYPE_CHECKING

from ..ability import Ability
from ..registry import register_ability
from ..text import bt, stat_name
from pokemon.dex.stat_keys import CORE_STAGE_KEYS
from ..ability_util import boost_stat, is_hit_target, makes_contact, move_type_of
from ..move_spec import COPYING_BOOST

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext, BattleContext


def _reactive_boost(slug: str, stat: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _Reactive(Ability):
        async def on_stat_lowered(self, ctx: Context, owner: Battler, lowered: str, diff: int) -> None:
            msg = await owner.clamp_stage(ctx, stat, 2)
            ctx.log(msg if msg else bt("abilities.reactive_stat_boosts.owner_display_raised_label", owner=owner.name, display=display, label=stat_name(stat)))
    _Reactive.__name__ = display + "Ability"
    return _Reactive


Defiant = _reactive_boost("defiant", "atk", "Defiant")
Competitive = _reactive_boost("competitive", "spa", "Competitive")


@register_ability("liquid-ooze")
class LiquidOoze(Ability):
    async def on_modify_drain(self, ctx: MoveContext | None, owner: Battler, amount: int) -> int | None:
        targets = ctx.targets if ctx is not None else None
        if targets is not None and owner not in targets:
            return None
        move = ctx.move if ctx is not None else None
        if ctx.ruleset.number <= 4 and move is not None and move.spec.slug == "dream-eater":
            return None
        return -amount


@register_ability("stamina")
class Stamina(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and damage > 0:
            await boost_stat(ctx, owner, "def", 1)


@register_ability("water-compaction")
class WaterCompaction(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and damage > 0 and move_type_of(ctx) == "Water":
            await boost_stat(ctx, owner, "def", 2)


@register_ability("steam-engine")
class SteamEngine(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and damage > 0 and move_type_of(ctx) in ("Fire", "Water"):
            await boost_stat(ctx, owner, "spe", 6)


@register_ability("cotton-down")
class CottonDown(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if not (is_hit_target(ctx, owner) and damage > 0):
            return
        for other in ctx.field.all_battlers():
            if other is not owner and not other.fainted:
                await boost_stat(ctx, other, "spe", -1, from_foe=True)


@register_ability("tangling-hair")
class TanglingHair(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx):
            await boost_stat(ctx, ctx.user, "spe", -1, from_foe=True)


@register_ability("berserk")
class Berserk(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if is_hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage:
            await boost_stat(ctx, owner, "spa", 1)


@register_ability("anger-shell")
class AngerShell(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        half = owner.vitals.max_hp // 2
        if is_hit_target(ctx, owner) and damage > 0 and owner.vitals.hp > 0 and owner.vitals.hp <= half < owner.vitals.hp + damage:
            for stat, amount in (("atk", 1), ("spa", 1), ("spe", 1), ("def", -1), ("spd", -1)):
                await boost_stat(ctx, owner, stat, amount)


def _ko_boost(slug: str, stat: str | None):
    @register_ability(slug)
    class _KoBoost(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if owner is not ctx.user or not any(t.fainted for t in ctx.targets):
                return
            chosen = stat or max(CORE_STAGE_KEYS, key=lambda s: owner.stat_unmodified(s))
            await boost_stat(ctx, owner, chosen, 1)
    return _KoBoost


_ko_boost("beast-boost", None)
_ko_boost("chilling-neigh", "atk")
_ko_boost("grim-neigh", "spa")


def _knocked_out(ctx: MoveContext, owner: Battler) -> bool:
    return owner is ctx.user and not owner.fainted and any(t.fainted and t is not owner for t in ctx.targets)


def _as_one(slug: str, stat: str) -> None:
    @register_ability(slug)
    class _AsOne(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if _knocked_out(ctx, owner):
                await boost_stat(ctx, owner, stat, 1)


_as_one("as-one-glastrier", "atk")
_as_one("as-one-spectrier", "spa")


@register_ability("eelevate")
class Eelevate(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if _knocked_out(ctx, owner):
            await boost_stat(ctx, owner, max(CORE_STAGE_KEYS, key=owner.stat_unmodified), 1)


@register_ability("opportunist")
class Opportunist(Ability):
    async def _copy(self, ctx: Context, owner: Battler) -> None:
        pending, owner.opportunist_boosts = owner.opportunist_boosts, {}
        if not pending or owner.fainted:
            return
        token = COPYING_BOOST.set(True)
        try:
            for stat, amount in pending.items():
                await boost_stat(ctx, owner, stat, amount)
        finally:
            COPYING_BOOST.reset(token)

    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        await self._copy(ctx, owner)

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        await self._copy(ctx, owner)


@register_ability("soul-heart")
class SoulHeart(Ability):
    async def on_any_faint(self, ctx: BattleContext, owner: Battler, fainted: Battler) -> None:
        if not owner.fainted and fainted is not owner:
            await boost_stat(ctx, owner, "spa", 1)
