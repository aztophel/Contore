from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from .ability import Ability
from .basic_move import BasicMove
from .move import Move
from .move_spec import MoveCategory, MoveFlag, MoveSpec, MoveTarget, StatChange

_move_classes: dict[str, type[Move]] = {}
_ability_classes: dict[str, type[Ability]] = {}


def register_move(slug: str):
    def deco(cls: type[Move]):
        _move_classes[slug] = cls
        return cls
    return deco


def register_ability(slug: str):
    def deco(cls: type[Ability]):
        _ability_classes[slug] = cls
        return cls
    return deco


def _apply_stat_overrides(spec: MoveSpec, ov: dict) -> MoveSpec:
    changes: dict = {}
    if "base_power" in ov:
        changes["base_power"] = ov["base_power"]
    if "accuracy" in ov:
        always = ov["accuracy"] == "always"
        changes["accuracy"] = None if always else ov["accuracy"]
        changes["always_hits"] = always
    if "type_name" in ov:
        changes["type_name"] = ov["type_name"]
    if "category" in ov:
        changes["category"] = MoveCategory(ov["category"])
    if "priority" in ov:
        changes["priority"] = ov["priority"]
    if "pp" in ov:
        changes["pp"] = ov["pp"]
    if "target" in ov:
        changes["target"] = MoveTarget(ov["target"])
    for k in ("ailment", "ailment_chance", "flinch_chance", "stat_chance"):
        if k in ov:
            changes[k] = ov[k]
    if "flags_xor" in ov:
        changes["flags"] = spec.flags ^ MoveFlag(ov["flags_xor"])
    if "stat_changes" in ov:
        changes["stat_changes"] = tuple(StatChange(sc["stat"], sc["change"]) for sc in ov["stat_changes"])
    return dataclasses.replace(spec, **changes)


class _GenerationMoves:
    def __init__(self, base: MoveRegistry, generation: int, overrides: dict[str, dict]) -> None:
        self._base, self.generation, self._ov = base, generation, overrides
        self._specs: dict[str, MoveSpec] = {}
        self._instances: dict[str, Move] = {}

    def spec(self, slug: str) -> MoveSpec:
        spec = self._specs.get(slug)
        if spec is None:
            ov = self._ov.get(slug)
            spec = self._specs[slug] = _apply_stat_overrides(self._base.spec(slug), ov) if ov else self._base.spec(slug)
        return spec

    def get(self, slug: str) -> Move:
        inst = self._instances.get(slug)
        if inst is None:
            base = self._base.get(slug)
            inst = self._instances[slug] = type(base)(self.spec(slug)) if slug in self._ov else base
        return inst

    def __getattr__(self, name: str):
        return getattr(self._base, name)


class MoveRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, MoveSpec] = {}
        self._instances: dict[str, Move] = {}
        self._gen_overrides: dict[int, dict[str, dict]] = {}
        self._gen_views: dict[int, MoveRegistry | _GenerationMoves] = {}

    def load(self, data_path: Path) -> None:
        with open(data_path, encoding="utf-8") as f:
            raw: dict[str, dict] = json.load(f)
        for slug, entry in raw.items():
            spec = MoveSpec.from_dict(entry)
            self._specs[slug] = spec
            cls = _move_classes.get(slug, BasicMove)
            self._instances[slug] = cls(spec)
        ov_path = Path(data_path).with_name("move_gen_overrides.json")
        if ov_path.exists():
            with open(ov_path, encoding="utf-8") as f:
                self._gen_overrides = {int(g): m for g, m in json.load(f).items() if g.isdigit()}

    def for_generation(self, generation: int) -> MoveRegistry | _GenerationMoves:
        view = self._gen_views.get(generation)
        if view is None:
            ov = self._gen_overrides.get(generation)
            view = _GenerationMoves(self, generation, ov) if ov else self
            self._gen_views[generation] = view
        return view

    def get(self, slug: str) -> Move:
        try:
            return self._instances[slug]
        except KeyError:
            raise KeyError(
                f"Move '{slug}' isn't in the loaded registry -- was load() "
                f"called, and does data/moves_data.json contain it?"
            ) from None

    def spec(self, slug: str) -> MoveSpec:
        return self._specs[slug]

    def __contains__(self, slug: str) -> bool:
        return slug in self._instances

    def __len__(self) -> int:
        return len(self._instances)


class AbilityRegistry:
    def __init__(self) -> None:
        self._instances: dict[str, Ability] = {}
        self._noop = Ability()

    def load(self, known_slugs: list[str]) -> None:
        for slug in known_slugs:
            cls = _ability_classes.get(slug)
            self._instances[slug] = cls() if cls else self._noop

    def get(self, slug: str) -> Ability:
        return self._instances.get(slug, self._noop)

    def __len__(self) -> int:
        return len(self._instances)
