from __future__ import annotations

from importlib import import_module
from pkgutil import iter_modules

from ..items import _item_classes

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
        orig = getattr(cls, "on_update", None) if cls else None
        if orig is None or getattr(cls, "_gen3_residual", False):
            continue

        async def on_update(self, ctx, owner, _orig=orig):
            if ctx.ruleset.number == 3:
                return None
            return await _orig(self, ctx, owner)

        async def on_end_turn(self, ctx, owner, _orig=orig):
            if ctx.ruleset.number == 3:
                await _orig(self, ctx, owner)

        cls.on_update, cls.on_end_turn = on_update, on_end_turn
        cls.residual_order_gen4 = (10, 4)
        cls._gen3_residual = True


_gen3_residual_berries()
