from __future__ import annotations

STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")
STAGE_KEYS = ("atk", "def", "spa", "spd", "spe", "acc", "eva")
CORE_STAGE_KEYS = STAGE_KEYS[:5]

STAT_LABEL = { "hp": "HP", "atk": "Attack", "def": "Defense", "spa": "Sp. Atk", "spd": "Sp. Def", "spe": "Speed" }
STAT_SHORT = { "hp": "HP", "atk": "Atk", "def": "Def", "spa": "SpA", "spd": "SpD", "spe": "Spe" }


def dv(ivs: dict, key: str) -> int:
    return min(15, ivs[key] >> 1)


def hp_dv(ivs: dict) -> int:
    return ((dv(ivs, "atk") & 1) << 3) | ((dv(ivs, "def") & 1) << 2) | ((dv(ivs, "spe") & 1) << 1) | (dv(ivs, "spa") & 1)


def stat_exp_bonus(evs: dict, key: str) -> int:
    return min(63, evs[key] // 4)


def old_stat(base: int, level: int, ivs: dict, evs: dict, key: str) -> int:
    special = key in ("spa", "spd")
    source = "spa" if special else key
    value_dv = hp_dv(ivs) if key == "hp" else dv(ivs, source)
    core = ((base + value_dv) * 2 + stat_exp_bonus(evs, source)) * level // 100
    return core + level + 10 if key == "hp" else core + 5
