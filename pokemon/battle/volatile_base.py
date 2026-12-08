from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..ecs.component import Effect
from .context import BattleContext, MoveContext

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
