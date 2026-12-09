from __future__ import annotations

from functools import cache
from json import loads

from config import DATA_DIR
from pokemon.dex.species import Species, get_default_repository

SPRITE_BASE = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon"
SPRITE_IDS_PATH = DATA_DIR / "sprite_ids.json"


@cache
def _sprite_ids() -> dict[str, int]:
    try:
        return loads(SPRITE_IDS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def sprite_path(species: Species, form_slug: str | None = None, *, shiny: bool = False,
                back: bool = False, female: bool = False) -> str:
    key = ("b_shiny" if shiny else "b") if back else ("shiny" if shiny else "sprite")
    female_key = "f" if key == "sprite" else f"{key}_f"
    for source in (species.form(form_slug), species):
        if source is None:
            continue
        if female and (path := source.sprites.get(female_key)):
            return path
        if path := source.sprites.get(key):
            return path
    sprite_id = _sprite_ids().get(form_slug, species.id) if form_slug else species.id
    return f"{'back/' if back else ''}{'shiny/' if shiny else ''}{sprite_id}.png"


def sprite_url(species_id: int, shiny: bool = False, back: bool = False, *,
               form_slug: str | None = None, female: bool = False) -> str:
    species = get_default_repository().get(species_id)
    return f"{SPRITE_BASE}/{sprite_path(species, form_slug, shiny=shiny, back=back, female=female)}"


def official_artwork_url(species_id: int, shiny: bool = False, form_slug: str | None = None) -> str:
    art_id = _sprite_ids().get(form_slug, species_id) if form_slug else species_id
    return f"{SPRITE_BASE}/other/official-artwork/{'shiny/' if shiny else ''}{art_id}.png"


def animated_sprite_url(species_id: int, shiny: bool = False) -> str:
    return f"{SPRITE_BASE}/versions/generation-v/black-white/animated/{'shiny/' if shiny else ''}{species_id}.gif"
