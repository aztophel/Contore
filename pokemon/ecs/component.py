from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Iterator, TypeVar

if TYPE_CHECKING:
    from .events import EventBus

C = TypeVar("C", bound="Component")


class Component:
    __slots__ = ()


class Effect(Component):
    priority: int = 0
    residual_order: tuple[int, int]
    residual_order_gen4: tuple[int, int]

    def blocks_heal(self, cause: str | None, generation: int | None) -> bool:
        return False


class Entity:
    __slots__ = ("id", "_components")

    def __init__(self, entity_id: str):
        self.id = entity_id
        self._components: dict[type, Component] = {}

    def add(self, component: Component, bus: EventBus | None = None) -> None:
        self._components[type(component)] = component
        if bus is not None and isinstance(component, Effect):
            bus.register(self, component)

    def get(self, comp_type: type[C]) -> C | None:
        return self._components.get(comp_type)

    def require(self, comp_type: type[C]) -> C:
        comp = self._components.get(comp_type)
        if comp is None:
            raise KeyError(f"{self!r} is missing required component {comp_type.__name__}")
        return comp

    def has(self, comp_type: type) -> bool:
        return comp_type in self._components

    def remove(self, comp_type: type, bus: EventBus | None = None) -> Component | None:
        comp = self._components.pop(comp_type, None)
        if comp is not None and bus is not None and isinstance(comp, Effect):
            bus.unregister(self, comp)
        return comp

    def ensure(self, comp_type: type[C], factory: Callable[[], C]) -> C:
        comp = self._components.get(comp_type)
        if comp is None:
            comp = factory()
            self._components[comp_type] = comp
        return comp

    def effects(self) -> Iterator[Effect]:
        return (c for c in self._components.values() if isinstance(c, Effect))

    def __repr__(self) -> str:
        names = [type(c).__name__ for c in self._components.values()]
        return f"<{type(self).__name__} {self.id} components={names}>"
