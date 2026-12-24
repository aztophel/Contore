from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..ecs.events import EventBus
from ..generations.ruleset import GenerationRuleset
from .move import Move
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .engine import BattleEngine
    from .field import Field, Side


@dataclass
class BattleContext:
    engine: BattleEngine
    field: Field

    @property
    def turn(self) -> int:
        return self.engine.turn_number

    @property
    def ruleset(self) -> GenerationRuleset:
        return self.engine.ruleset

    def log(self, message: str) -> None:
        self.engine.log.append(message)


@dataclass
class MoveResult:
    messages: list[str] = field(default_factory=list)
    total_damage: int = 0
    hits: int = 0
    critical: bool = False
    effectiveness: float = 1.0
    failed: bool = False
    missed: bool = False
    fainted: list[Battler] = field(default_factory=list)

    def log(self, message: str) -> None:
        self.messages.append(message)


@dataclass
class MoveContext:
    battle: BattleContext
    move: Move
    user: Battler
    targets: list[Battler] = field(default_factory=list)

    source_effect: str | None = None
    is_bounced: bool = False
    is_snatched: bool = False
    spread_modifier: float = 1.0
    pledge_source: str | None = None
    hit_skipped: bool = False
    force_stab: bool = False
    smart_split: bool = False
    pursuit_doubled: bool = False
    me_first_boost: bool = False
    user_self_ko: bool = False
    current_target: Battler | None = None
    hit_blocked: bool = False
    move_type: str | None = None
    hits_landed: int = 1
    hits_on_target: int = 1
    sub_absorbed: int = 0
    fixed_damage: bool = False
    hit_substitute: bool = False
    future_hit: bool = False
    secondary_on_user: bool = False
    called_move_used: bool = False
    fling_defer: bool = False
    present_power: int = 40
    current_hit_index: int = 0
    drag_target: Battler | None = None
    magnitude_power: int | None = None
    beat_up_allies: list[Battler] | None = None
    after_secondary_targets: list[Battler] | None = None
    natural_gift: dict = field(default_factory=dict)
    fling: tuple[str, dict[str, Any]] = field(init=False, repr=False, compare=False)
    gen1_first_hit: tuple[bool, int] | None = None
    stellar_boost: str | None = None

    result: MoveResult = field(default_factory=MoveResult)
    pierced_protect: set = field(default_factory=set)
    damage_absorbed: bool = False

    def log(self, message: str) -> None:
        if message == bt("common.but_failed"):
            self.result.failed = True
        self.result.log(message)

    @property
    def engine(self) -> BattleEngine:
        return self.battle.engine

    @property
    def events(self) -> EventBus:
        return self.battle.engine.events

    @property
    def ruleset(self) -> GenerationRuleset:
        return self.battle.engine.ruleset

    @property
    def user_side(self) -> Side:
        return self.battle.field.side_of(self.user)

    @property
    def hit_landed(self) -> bool:
        return not self.hit_blocked and self.hits_on_target > 0

    def user_and_allies(self) -> list[Battler]:
        return [self.user, *self.field.allies_of(self.user)]

    def target_side(self, battler: Battler) -> Side:
        return self.battle.field.side_of(battler)

    @property
    def field(self) -> Field:
        return self.battle.field

Context = BattleContext | MoveContext