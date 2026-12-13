from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from ..ecs.component import Effect

if TYPE_CHECKING:
    from collections.abc import Callable

    from .battler import Battler
    from .context import BattleContext, Context, MoveContext


class HeldItem(Effect):
    is_held_item = True
    slug: str = ""
    consumable: bool = False
    item_names: frozenset[str]

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        pass

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        pass

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        pass

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        pass

    async def on_modify_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        pass

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        pass

    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        pass

    async def on_modify_damage_phase2(self, ctx: MoveContext, owner: Battler, damage: float) -> float | None:
        pass

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        pass

    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        pass

    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        pass

    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat: str) -> bool | None:
        pass

    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        pass

    async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
        pass

    async def on_after_move_secondary(self, ctx: MoveContext, owner: Battler) -> None:
        pass

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        pass

    async def on_set_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        pass

    async def on_attract(self, ctx: MoveContext, owner: Battler, source: Battler) -> None:
        pass

    async def on_stat_drop_landed(self, ctx: MoveContext, owner: Battler, stat: str, diff: int) -> None:
        pass

    async def on_eject_pack_check(self, ctx: MoveContext, owner: Battler) -> None:
        pass


class ItemRegistry:
    def __init__(self) -> None:
        self._instances: dict[str, HeldItem] = {}
        self._noop = HeldItem()

    def load(self, known_slugs: list[str]) -> None:
        for slug in known_slugs:
            cls = _item_classes.get(slug)
            self._instances[slug] = cls() if cls else self._noop

    def get(self, slug: str | None) -> HeldItem:
        if not slug:
            return self._noop
        return self._instances.get(slug, self._noop)

    def __len__(self) -> int:
        return len(self._instances)


_item_classes: dict[str, type[HeldItem]] = {}
_H = TypeVar("_H", bound=HeldItem)


def registered_item_slugs() -> frozenset[str]:
    return frozenset(_item_classes.keys())


def register_item(slug: str) -> Callable[[type[_H]], type[_H]]:
    def deco(cls: type[_H]) -> type[_H]:
        _item_classes[slug] = cls
        cls.item_names = cls.__dict__.get("item_names", frozenset()) | {slug}
        return cls
    return deco


DRIVE_NAMES: frozenset[str] = frozenset({
    "Douse Drive", "Shock Drive", "Burn Drive", "Chill Drive"
})
PLATE_NAMES: frozenset[str] = frozenset({
    "Flame Plate", "Splash Plate", "Zap Plate", "Meadow Plate", "Icicle Plate",
    "Fist Plate", "Toxic Plate", "Earth Plate", "Sky Plate", "Mind Plate",
    "Insect Plate", "Stone Plate", "Spooky Plate", "Draco Plate", "Dread Plate",
    "Iron Plate", "Pixie Plate"
})
def is_unstealable(item_name: str | None, mega_stone_names: frozenset[str] = frozenset()) -> bool:
    if not item_name:
        return False
    return item_name in DRIVE_NAMES or item_name in PLATE_NAMES or item_name in mega_stone_names
