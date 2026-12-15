from __future__ import annotations

NATURE_MODS: dict[str, tuple[str, str] | None] = {  # (raised stat, lowered stat); in the order the games list them
    "Hardy": None,
    "Lonely": ("attack", "defense"),
    "Brave": ("attack", "speed"),
    "Adamant": ("attack", "special-attack"),
    "Naughty": ("attack", "special-defense"),
    "Bold": ("defense", "attack"),
    "Docile": None,
    "Relaxed": ("defense", "speed"),
    "Impish": ("defense", "special-attack"),
    "Lax": ("defense", "special-defense"),
    "Timid": ("speed", "attack"),
    "Hasty": ("speed", "defense"),
    "Serious": None,
    "Jolly": ("speed", "special-attack"),
    "Naive": ("speed", "special-defense"),
    "Modest": ("special-attack", "attack"),
    "Mild": ("special-attack", "defense"),
    "Quiet": ("special-attack", "speed"),
    "Bashful": None,
    "Rash": ("special-attack", "special-defense"),
    "Calm": ("special-defense", "attack"),
    "Gentle": ("special-defense", "defense"),
    "Sassy": ("special-defense", "speed"),
    "Careful": ("special-defense", "special-attack"),
    "Quirky": None
}
NATURES: tuple[str, ...] = tuple(NATURE_MODS)
