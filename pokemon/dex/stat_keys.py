from __future__ import annotations

STAT_KEYS = ("hp", "attack", "defense", "special-attack", "special-defense", "speed")
STAGE_KEYS = ("atk", "def", "spa", "spd", "spe", "acc", "eva")
CORE_STAGE_KEYS = STAGE_KEYS[:5]

STAT_LABEL = { "hp": "HP", "attack": "Attack", "defense": "Defense", "special-attack": "Sp. Atk", "special-defense": "Sp. Def", "speed": "Speed" }
STAT_SHORT = { "hp": "HP", "attack": "Atk", "defense": "Def", "special-attack": "Sp.Atk", "special-defense": "Sp.Def", "speed": "Spe" }

SHORT_TO_LONG = { "hp": "hp", "atk": "attack", "def": "defense", "spa": "special-attack", "spd": "special-defense", "spe": "speed" }
LONG_TO_SHORT = { long: short for short, long in SHORT_TO_LONG.items() }
CANONICAL_STAT = SHORT_TO_LONG | { long: long for long in STAT_KEYS }
STAGE_ALIASES = { k: k for k in STAGE_KEYS } | { long: short for long, short in LONG_TO_SHORT.items() if short != "hp" } | { "accuracy": "acc", "evasion": "eva", "evasiveness": "eva" }
