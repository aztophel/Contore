from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .component import Effect, Entity


@dataclass
class _Registration:
    owner: Entity
    effect: Effect


class EventBus:
    def __init__(self) -> None:
        self._registrations: list[_Registration] = []

    def register(self, owner: Entity, effect: Effect) -> None:
        self._registrations.append(_Registration(owner, effect))

    def unregister(self, owner: Entity, effect: Effect) -> None:
        self._registrations = [
            r for r in self._registrations if not (r.owner is owner and r.effect is effect)
        ]

    @staticmethod
    def _item_inert(r: _Registration) -> bool:
        names = getattr(type(r.effect), "item_names", None)
        return bool(names) and hasattr(r.owner, "effective_item") and r.owner.effective_item() not in names

    def _ordered(self, hook_name: str, speed_key: Callable[[Entity], int] | None):
        candidates = [r for r in self._registrations if hasattr(r.effect, hook_name) and not self._item_inert(r)]
        if speed_key is None:
            return sorted(candidates, key=lambda r: -r.effect.priority)
        return sorted(candidates, key=lambda r: (-r.effect.priority, -speed_key(r.owner)))

    async def run(
        self, hook_name: str, ctx, *args: Any,
        speed_key: Callable[[Entity], int] | None = None,
        order_range: tuple[float, float] | None = None,
        owner_filter: Callable[[Any], bool] | None = None
    ) -> None:
        regs = self._ordered(hook_name, speed_key)
        if owner_filter is not None:
            regs = [r for r in regs if owner_filter(r.owner)]
        if order_range is not None:
            lo, hi = order_range
            old = getattr(getattr(ctx, "ruleset", None), "number", 9) <= 4
            def key(r):
                o = (getattr(r.effect, "residual_order_gen4", None) if old else None) or getattr(r.effect, "residual_order", (29, 0))
                return o[0] + o[1] / 100
            regs = sorted((r for r in regs if lo <= key(r) < hi), key=key)
        for reg in regs:
            await getattr(reg.effect, hook_name)(ctx, reg.owner, *args)

    async def reduce(self, hook_name: str, ctx, value: Any, *args: Any, speed_key: Callable[[Entity], int] | None = None) -> Any:
        for reg in self._ordered(hook_name, speed_key):
            result = await getattr(reg.effect, hook_name)(ctx, reg.owner, value, *args)
            if result is not None:
                value = result
        return value

    async def first(self, hook_name: str, ctx, *args: Any, speed_key: Callable[[Entity], int] | None = None) -> Any:
        for reg in self._ordered(hook_name, speed_key):
            result = await getattr(reg.effect, hook_name)(ctx, reg.owner, *args)
            if result is not None:
                return result
        return None
