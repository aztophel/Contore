from __future__ import annotations

from functools import cache
from json import loads

from config import DATA_DIR

from pokemon.dex.species import Species, form_suffix, get_default_repository

SPRITE_BASE = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon"
SPRITE_IDS_PATH = DATA_DIR / "sprite_ids.json"
SPRITE_FILES_PATH = DATA_DIR / "sprite_files.json"


@cache
def _sprite_ids() -> dict[str, int]:
    try:
        return loads(SPRITE_IDS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


@cache
def _sprite_files() -> dict[str, frozenset[str]]:
    try:
        raw = loads(SPRITE_FILES_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    return {kind: frozenset(stems) for kind, stems in raw.items()}


def _form_stem(kind: str, species_id: int, form_slug: str | None) -> str | None:
    if not form_slug:
        return None
    available = _sprite_files().get(kind, frozenset())
    if (form_id := _sprite_ids().get(form_slug)) is not None and str(form_id) in available:
        return str(form_id)
    species = get_default_repository().get(species_id)
    if species is not None and (suffix := form_suffix(species, form_slug)):
        if (stem := f"{species_id}-{suffix}") in available:
            return stem
    return None


def sprite_path(
    species: Species, form_slug: str | None = None, *, shiny: bool = False,
    back: bool = False, female: bool = False
) -> str:
    key = ("b_shiny" if shiny else "b") if back else ("shiny" if shiny else "sprite")
    female_key = "f" if key == "sprite" else f"{key}_f"
    for source in (species.form(form_slug), species):
        if source is None:
            continue
        if female and (path := source.sprites.get(female_key)):
            return path
        if path := source.sprites.get(key):
            return path
    kind = ("back_shiny" if shiny else "back") if back else ("shiny" if shiny else "sprite")
    stem = _form_stem(kind, species.id, form_slug) or species.id
    return f"{'back/' if back else ''}{'shiny/' if shiny else ''}{stem}.png"


def sprite_url(
    species_id: int, shiny: bool = False, back: bool = False, *,
    form_slug: str | None = None, female: bool = False
) -> str:
    species = get_default_repository().get(species_id)
    return f"{SPRITE_BASE}/{sprite_path(species, form_slug, shiny=shiny, back=back, female=female)}"


def official_artwork_url(species_id: int, shiny: bool = False, form_slug: str | None = None) -> str:
    for artwork_shiny in (True, False) if shiny else (False,):
        if stem := _form_stem("artwork_shiny" if artwork_shiny else "artwork", species_id, form_slug):
            return f"{SPRITE_BASE}/other/official-artwork/{'shiny/' if artwork_shiny else ''}{stem}.png"
    return f"{SPRITE_BASE}/other/official-artwork/{'shiny/' if shiny else ''}{species_id}.png"


def animated_sprite_url(species_id: int, shiny: bool = False) -> str:
    return f"{SPRITE_BASE}/versions/generation-v/black-white/animated/{'shiny/' if shiny else ''}{species_id}.gif"
