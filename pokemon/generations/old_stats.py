# TODO: merge into pokemon.dex.stat_keys or something idk
#       this thing's way too tiny to be its own file

from __future__ import annotations


def dv(ivs: dict, key: str) -> int:
    return min(15, int(ivs.get(key, 31)) >> 1)


def hp_dv(ivs: dict) -> int:
    return ((dv(ivs, "atk") & 1) << 3) | ((dv(ivs, "def") & 1) << 2) | ((dv(ivs, "spe") & 1) << 1) | (dv(ivs, "spa") & 1)


def stat_exp_bonus(evs: dict, key: str) -> int:
    return min(63, int(evs.get(key, 0)) // 4)


def old_stat(base: int, level: int, ivs: dict, evs: dict, key: str) -> int:
    special = key in ("spa", "spd")
    source = "spa" if special else key
    value_dv = hp_dv(ivs) if key == "hp" else dv(ivs, source)
    core = ((base + value_dv) * 2 + stat_exp_bonus(evs, source)) * level // 100
    return core + level + 10 if key == "hp" else core + 5
