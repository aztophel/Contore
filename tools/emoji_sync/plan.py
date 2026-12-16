from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .spec import EmojiSpec, Missing, Source

APP_EMOJI_LIMIT = 2000
APP = "application"


@dataclass
class Target:
    key: str | int
    static_free: int
    animated_free: int = 0
    label: str = ""

    def can_take(self, animated: bool) -> bool:
        if self.key == APP:
            return self.static_free > 0
        return (self.animated_free if animated else self.static_free) > 0

    def take(self, animated: bool) -> None:
        if self.key == APP or not animated:
            self.static_free -= 1
        else:
            self.animated_free -= 1

    def exhaust(self, animated: bool) -> None:
        if self.key == APP or not animated:
            self.static_free = 0
        else:
            self.animated_free = 0


class Allocator:
    def __init__(self, targets: list[Target], clock: Callable[[], float] = time.monotonic):
        self.targets = targets
        self._clock = clock
        self._blocked_until: dict[str | int, float] = {}

    def block(self, target: Target, seconds: float) -> None:
        self._blocked_until[target.key] = self._clock() + seconds

    def _cooling(self, target: Target) -> bool:
        return self._blocked_until.get(target.key, 0.0) > self._clock()

    def next_target(self, animated: bool) -> Target | None:
        return next((t for t in self.targets if t.can_take(animated) and not self._cooling(t)), None)

    def retry_in(self, animated: bool) -> float | None:
        waits = [self._blocked_until[t.key] - self._clock() for t in self.targets if t.can_take(animated) and self._cooling(t)]
        return min(waits) if waits else None


@dataclass
class Plan:
    present: list[EmojiSpec] = field(default_factory=list)
    uploads: list[tuple[EmojiSpec, Source, Target]] = field(default_factory=list)
    overflow: list[tuple[EmojiSpec, Source]] = field(default_factory=list)
    unavailable: list[tuple[EmojiSpec, Missing]] = field(default_factory=list)
    optional: list[tuple[EmojiSpec, Missing]] = field(default_factory=list)

    def servers_needed(self, slots_per_server: int = 50) -> int:
        return -(-len(self.overflow) // slots_per_server)


def make_plan(specs: list[EmojiSpec], resolve, present_names: set[str], targets: list[Target], *, limit: int | None = None) -> Plan:
    plan = Plan()
    alloc = Allocator([Target(t.key, t.static_free, t.animated_free, t.label) for t in targets])
    for spec in specs:
        if spec.name in present_names:
            plan.present.append(spec)
            continue
        res = resolve(spec)
        if isinstance(res, Missing):
            (plan.optional if res.optional else plan.unavailable).append((spec, res))
            continue
        target = alloc.next_target(spec.animated) if limit is None or len(plan.uploads) < limit else None
        if target is None:
            plan.overflow.append((spec, res))
            continue
        target.take(spec.animated)
        plan.uploads.append((spec, res, target))
    return plan
