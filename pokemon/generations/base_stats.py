from __future__ import annotations

import json
from functools import lru_cache

from config import DATA_DIR
from pokemon.dex.stat_keys import STAT_KEYS

_DATA_FILE = DATA_DIR / "generation_base_stats.json"


@lru_cache(maxsize=1)
def _table() -> dict[str, dict[str, list[int]]]:
    try:
        return json.loads(_DATA_FILE.read_text())
    except FileNotFoundError:
        return {}


def base_stats_override(generation: int, species_id: int) -> dict[str, int] | None:
    row = _table().get(str(generation), {}).get(str(species_id))
    return dict(zip(STAT_KEYS, row)) if row else None


def apply_to_battler(battler, generation: int, current_dex_stats: dict[str, int]) -> bool:
    ov = base_stats_override(generation, battler.identity.species_id)
    if ov is None or dict(battler.identity.base_stats) != dict(current_dex_stats):
        return False
    old_max = battler.vitals.max_hp
    battler.identity.base_stats = {**battler.identity.base_stats, **ov}
    if ov["hp"] != current_dex_stats.get("hp"):
        new_max = max(1, int(battler._raw_stat("hp")))
        if battler.vitals.hp > 0:
            battler.vitals.hp = max(1, new_max - (old_max - battler.vitals.hp))
        battler.vitals.max_hp = new_max
    return True
