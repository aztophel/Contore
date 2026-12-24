from __future__ import annotations

from abc import ABC
from typing import TYPE_CHECKING, ClassVar

from .targeting import resolve_targets

if TYPE_CHECKING:
    from .battler import Battler
    from .context import MoveContext

from .move_spec import MoveCategory, MoveFlag, MoveSpec
from .text import bt


class Move(ABC):
    stalls: ClassVar[bool] = False
    powered: ClassVar[str | None] = None
    smart_target: ClassVar[bool] = False

    def __init__(self, spec: MoveSpec):
        self.spec = spec

    @property
    def slug(self) -> str:
        return self.spec.slug

    @property
    def category(self) -> MoveCategory:
        return self.spec.category

    def has_flag(self, flag: MoveFlag) -> bool:
        return bool(self.spec.flags & flag)

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None

    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return resolve_targets(self.spec.target, ctx)

    async def on_before_turn(self, ctx: MoveContext) -> None:
        pass

    async def before_move_callback(self, ctx: MoveContext) -> bool:
        return False

    async def on_try_immunity(self, ctx: MoveContext, target: Battler) -> bool:
        return True

    def ignores_defensive_boosts(self) -> bool:
        return False

    def ignores_evasion(self) -> bool:
        return False

    def can_use_while_asleep(self) -> bool:
        return False

    async def on_move_start(self, ctx: MoveContext) -> None:
        pass

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        pass

    async def on_modify_priority(self, ctx: MoveContext, priority: int) -> int | None:
        return None

    async def on_modify_accuracy(self, ctx: MoveContext, target: Battler, accuracy: float) -> float | None:
        return None

    async def on_modify_type(self, ctx: MoveContext, target: Battler, type_name: str) -> str | None:
        return None

    def never_crits(self, ctx: MoveContext) -> bool:
        return False

    async def on_modify_category(self, ctx: MoveContext, target: Battler, category: MoveCategory) -> MoveCategory | None:
        return None

    async def on_modify_stats(self, ctx: MoveContext, target: Battler, atk: int, dfe: int) -> tuple[int, int] | None:
        return None

    async def on_modify_type_effectiveness(self, ctx: MoveContext, target: Battler, effectiveness: float) -> float | None:
        return None

    async def on_hit_count(self, ctx: MoveContext) -> int | None:
        return None

    async def smart_target_survivors(self, ctx: MoveContext, survivors: list[Battler]) -> list[Battler]:
        return survivors

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return None

    async def on_modify_power(self, ctx: MoveContext, target: Battler, power: int) -> int | None:
        return None

    async def on_modify_damage(self, ctx: MoveContext, target: Battler, damage: int) -> int | None:
        return None

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        pass

    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        pass

    async def on_move_fail_message(self, ctx: MoveContext) -> str:
        return bt("common.but_failed")

    async def on_target_faint(self, ctx: MoveContext, target: Battler) -> None:
        pass


class SelfMove(Move):
    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]
