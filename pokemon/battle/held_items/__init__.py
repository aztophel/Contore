from __future__ import annotations
from functools import wraps
from inspect import iscoroutinefunction

from importlib import import_module
from pkgutil import iter_modules
from typing import TYPE_CHECKING, Any

from ..items import HeldItem, _item_classes
from ..move_spec import RIPEN_BERRY

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ..battler import Battler
    from ..context import BattleContext

for _mod_info in iter_modules(__path__):
    import_module(f"{__name__}.{_mod_info.name}")


_UNNERVING = frozenset({ "unnerve", "as-one-glastrier", "as-one-spectrier" })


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


def _unnerved(owner) -> bool:
    field = owner.side.field if owner.side is not None else None
    return field is not None and any(foe.effective_ability() in _UNNERVING for foe in field.opponents_of(owner))


def _berry_hook(name, fn):
    @wraps(fn)
    async def hook(self, ctx, owner, *args):
        if _unnerved(owner):
            return None
        if owner.effective_ability() != "ripen":
            return await fn(self, ctx, owner, *args)
        token = RIPEN_BERRY.set(True)
        try:
            result = await fn(self, ctx, owner, *args)
        finally:
            RIPEN_BERRY.reset(token)
        return result // 2 if name == "on_modify_damage_taken" and result is not None else result
    return hook


def _guard_berries() -> None:
    for item_name, cls in list(_item_classes.items()):
        if not item_name.endswith("Berry"):
            continue
        for name in dir(cls):
            fn = getattr(cls, name)
            if name.startswith("on_") and iscoroutinefunction(fn) and fn is not getattr(HeldItem, name, None):
                setattr(cls, name, _berry_hook(name, fn))


_guard_berries()
