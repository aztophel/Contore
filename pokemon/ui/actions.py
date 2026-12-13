from __future__ import annotations

from dataclasses import dataclass

from ..battle.battler import Battler
from ..battle.move_spec import MoveCategory


@dataclass(frozen=True)
class LegalMove:
    slug: str
    display_name: str
    type_name: str
    category: MoveCategory
    pp_current: int
    pp_max: int
    disabled: bool = False
    disabled_reason: str | None = None
    needs_target_prompt: bool = False


@dataclass(frozen=True)
class MoveAction:
    user: Battler
    move_slug: str
    targets: tuple[Battler, ...] = ()
    mega: bool = False
    gimmick: str | None = None


@dataclass(frozen=True)
class SwitchAction:
    user: Battler
    replacement: Battler


@dataclass(frozen=True)
class ItemAction:
    user: Battler
    item_name: str
    target: Battler | None = None
    trainer_id: int | None = None
    move_slug: str | None = None


@dataclass(frozen=True)
class ForfeitAction:
    user: Battler


@dataclass(frozen=True)
class RunAction:
    user: Battler


@dataclass(frozen=True)
class PassAction:
    user: Battler


BattleAction = MoveAction | SwitchAction | ItemAction | ForfeitAction | RunAction | PassAction
