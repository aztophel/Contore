from __future__ import annotations

from importlib import import_module
from pkgutil import iter_modules
from typing import TYPE_CHECKING, Any

from ..items import _item_classes

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ..battler import Battler
    from ..context import BattleContext
    from ..items import HeldItem

for _mod_info in iter_modules(__path__):
    import_module(f"{__name__}.{_mod_info.name}")


def _gen3_residual_berries() -> None:
    names = (
        "Aguav Berry", "Apicot Berry", "Berry Juice", "Figy Berry",
        "Ganlon Berry", "Iapapa Berry", "Lansat Berry", "Liechi Berry",
        "Mago Berry", "Oran Berry", "Petaya Berry", "Salac Berry",
        "Sitrus Berry", "Starf Berry", "Wiki Berry"
    )
    for name in names:
        cls = _item_classes.get(name)
        if cls is None:
            continue
        orig = getattr(cls, "on_update", None)
        if orig is None or getattr(cls, "_gen3_residual", False):
            continue

        async def on_update(
            self: HeldItem, ctx: BattleContext, owner: Battler,
            _orig: Callable[..., Awaitable[Any]] = orig
        ) -> None:
            if ctx.ruleset.number == 3:
                return None
            await _orig(self, ctx, owner)

        async def on_end_turn(
            self: HeldItem, ctx: BattleContext, owner: Battler,
            _orig: Callable[..., Awaitable[Any]] = orig
        ) -> None:
            if ctx.ruleset.number == 3:
                await _orig(self, ctx, owner)

        setattr(cls, "on_update", on_update)
        setattr(cls, "on_end_turn", on_end_turn)
        cls.residual_order_gen4 = (10, 4)
        setattr(cls, "_gen3_residual", True)


_gen3_residual_berries()
