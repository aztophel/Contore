from __future__ import annotations

from functools import lru_cache
from json import loads

from config import DATA_DIR

_DATA_FILE = DATA_DIR / "generation_types.json"


@lru_cache(maxsize=1)
def _table() -> dict[str, dict[str, list[str]]]:
    try:
        return loads(_DATA_FILE.read_text())
    except FileNotFoundError:
        return {}


def types_override(generation: int, species_id: int) -> list[str] | None:
    row = _table().get(str(generation), {}).get(str(species_id))
    return list(row) if row else None


def apply_to_battler(battler, generation: int, current_dex_types) -> bool:
    ov = types_override(generation, battler.identity.species_id)
    if ov is None or list(battler.identity.types) != list(current_dex_types):
        return False
    battler.identity.types = ov
    return True
