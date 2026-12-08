from __future__ import annotations

NATURE_MODS: dict[str, tuple[str, str] | None] = {
    "Hardy": None, "Docile": None, "Serious": None, "Bashful": None, "Quirky": None,
    "Lonely": ("attack", "defense"), "Brave": ("attack", "speed"),
    "Adamant": ("attack", "special-attack"), "Naughty": ("attack", "special-defense"),
    "Bold": ("defense", "attack"), "Relaxed": ("defense", "speed"),
    "Impish": ("defense", "special-attack"), "Lax": ("defense", "special-defense"),
    "Timid": ("speed", "attack"), "Hasty": ("speed", "defense"),
    "Jolly": ("speed", "special-attack"), "Naive": ("speed", "special-defense"),
    "Modest": ("special-attack", "attack"), "Mild": ("special-attack", "defense"),
    "Quiet": ("special-attack", "speed"), "Rash": ("special-attack", "special-defense"),
    "Calm": ("special-defense", "attack"), "Gentle": ("special-defense", "defense"),
    "Sassy": ("special-defense", "speed"), "Careful": ("special-defense", "special-attack")
}
