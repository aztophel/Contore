from __future__ import annotations

from random import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..ecs.component import Effect
from .context import BattleContext, MoveContext
from .gimmick_data import DYNAMAX_DOUBLE_DAMAGE, DYNAMAX_IMMUNE_TO
from .move_spec import DRAIN_HEAL, LEECH_SEED_HEAL, WISH_HEAL, Z_POWER_HEAL
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler


class Volatile(Effect):
    slug: str = ""

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None: ...
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None: ...
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None: ...
    async def on_before_move(self, ctx: MoveContext, owner: Battler) -> bool | None: ...

    def grants_semi_invulnerability(self) -> bool:
        return False


@dataclass
class SmackedDown(Volatile):
    slug: str = "smacked-down"


@dataclass
class GastroAcid(Volatile):
    pass


@dataclass
class Foresight(Volatile):
    slug: str = "foresight"


@dataclass
class MiracleEye(Volatile):
    slug: str = "miracle-eye"


def negates_type_immunity(target, move_type: str) -> bool:
    if move_type in ("Normal", "Fighting") and target.has(Foresight):
        return True
    return move_type == "Psychic" and target.has(MiracleEye)


def ignores_raised_evasion(target) -> bool:
    return target.has(Foresight) or target.has(MiracleEye)


@dataclass
class EndureActive(Volatile):
    slug: str = "endure"


@dataclass
class UproarActive(Volatile):
    slug: str = "uproar"


@dataclass
class DynamaxState(Volatile):
    slug: str = "dynamax"

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if ctx.user is owner:
            return None
        if ctx.move.slug in DYNAMAX_IMMUNE_TO or ctx.move.spec.is_ohko:
            ctx.log(bt("volatile.owner_dynamaxed_unaffected", owner=owner.name))
            return True
        return None

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is ctx.current_target and ctx.move.slug in DYNAMAX_DOUBLE_DAMAGE:
            return damage * 2
        return None


HEAL_BLOCK_TURNS = 5
HEAL_BLOCK_GEN4_CAUSES = frozenset({ DRAIN_HEAL, LEECH_SEED_HEAL, WISH_HEAL })


@dataclass
class HealBlocked(Volatile):
    turns: int = HEAL_BLOCK_TURNS
    slug: str = "heal-block"
    residual_order = (20, 0)
    residual_order_gen4 = (10, 17)

    def blocks_heal(self, cause: str | None, generation: int | None) -> bool:
        if cause == Z_POWER_HEAL:
            return False
        if generation is not None and generation <= 4:
            return cause in HEAL_BLOCK_GEN4_CAUSES
        return True

    async def on_end_turn(self, ctx, owner: Battler) -> None:
        self.turns -= 1
        if self.turns <= 0:
            owner.remove(HealBlocked, ctx.engine.events)
            ctx.log(bt("moves.gap_fill.heal_block_ended", target=owner.name))


@dataclass
class Confusion(Volatile):
    turns_remaining: int = 0
    slug: str = "confusion"

    async def on_before_move(self, ctx: MoveContext, owner: Battler) -> bool | None:
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(Confusion, ctx.battle.engine.events)
            ctx.log(bt("volatile.owner_snapped_out_confusion", owner=owner.name))
            return None
        chance = ctx.ruleset.mechanics.confusion_self_hit_chance
        return True if random() < chance else None
