"""The three consolidated game-data files in ``data/``.

* ``moves.json``     -- slug -> battle stats (the shape of :meth:`MoveSpec.to_dict`), plus ``"text"`` (flavor text,
                        short description, targeting and flag notes) and ``"gens"`` (generation number -> only the
                        fields that differ from the latest generation's values).
* ``items.json``     -- item name -> ``"fling"`` / ``"natural_gift"`` battle data, plus ``"gens"`` overrides.
* ``abilities.json`` -- slug -> ``"description"`` and Showdown ``"flags"`` (``failroleplay``, ``cantsuppress``, ...).

Each file is written one top-level entry per line, so regenerating it produces a reviewable diff.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from config import DATA_DIR

MOVES_PATH = DATA_DIR / "moves.json"
ITEMS_PATH = DATA_DIR / "items.json"
ABILITIES_PATH = DATA_DIR / "abilities.json"

ITEM_MOVE_FIRST_GEN = 4  # Fling and Natural Gift were introduced in Gen 4


def read_data_json(path: Path | str, default: Any = None) -> Any:
    path = Path(path)
    if not path.exists():
        return {} if default is None else default
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def write_data_json(path: Path | str, data: Any) -> None:
    """One top-level entry per line for dicts; plain compact JSON for anything else."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        if not isinstance(data, dict):
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
            return
        fh.write("{\n")
        entries = list(data.items())
        for i, (key, value) in enumerate(entries):
            fh.write(json.dumps(key, ensure_ascii=False) + ":" + json.dumps(value, ensure_ascii=False, separators=(",", ":")))
            fh.write(",\n" if i < len(entries) - 1 else "\n")
        fh.write("}\n")


@lru_cache(maxsize=None)
def moves_data(path: Path | str = MOVES_PATH) -> dict[str, dict]:
    return read_data_json(path)


@lru_cache(maxsize=None)
def items_data(path: Path | str = ITEMS_PATH) -> dict[str, dict]:
    return read_data_json(path)


@lru_cache(maxsize=None)
def abilities_data(path: Path | str = ABILITIES_PATH) -> dict[str, dict]:
    return read_data_json(path)


def reload() -> None:
    moves_data.cache_clear()
    items_data.cache_clear()
    abilities_data.cache_clear()
    _ability_flags.cache_clear()


@lru_cache(maxsize=None)
def _ability_flags() -> dict[str, frozenset[str]]:
    return {slug: frozenset(e.get("flags", ())) for slug, e in abilities_data().items()}


def ability_flag(slug: str | None, flag: str) -> bool:
    return bool(slug) and flag in _ability_flags().get(slug, ())


def ability_description(slug: str) -> str | None:
    return (abilities_data().get(slug) or {}).get("description")


def item_move_data(item: str | None, kind: str, gen: int) -> dict | None:
    """``kind`` is ``"fling"`` or ``"natural_gift"``. Returns that item's data as it was in ``gen`` (clamped to Gen 4+)."""
    entry = items_data().get(item or "")
    if not entry:
        return None
    override = entry.get("gens", {}).get(str(max(ITEM_MOVE_FIRST_GEN, gen)), {})
    return override[kind] if kind in override else entry.get(kind)


def move_text(slug: str) -> dict:
    return (moves_data().get(slug) or {}).get("text", {})
