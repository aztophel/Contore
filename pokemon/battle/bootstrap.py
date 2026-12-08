from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import abilities as _abilities  # noqa: F401
from . import held_items as _held_items  # noqa: F401
from . import moves as _moves  # noqa: F401
from .items import ItemRegistry, registered_item_slugs
from .registry import AbilityRegistry, MoveRegistry


@dataclass
class BattleRegistries:
    moves: MoveRegistry
    abilities: AbilityRegistry
    items: ItemRegistry


def _read_json(path: Path) -> object | None:
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def load_registries(data_dir: Path) -> BattleRegistries:
    moves = MoveRegistry()
    moves_path = data_dir / "moves_data.json"
    if moves_path.exists():
        moves.load(moves_path)

    abilities = AbilityRegistry()
    ability_slugs = _read_json(data_dir / "abilities.json")
    if isinstance(ability_slugs, list):
        abilities.load(ability_slugs)

    items = ItemRegistry()
    item_names = _read_json(data_dir / "items_meta.json")
    known_item_slugs: set[str] = set(item_names.keys()) if isinstance(item_names, dict) else set()
    known_item_slugs |= registered_item_slugs()
    if known_item_slugs:
        items.load(sorted(known_item_slugs))

    return BattleRegistries(moves=moves, abilities=abilities, items=items)
