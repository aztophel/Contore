from __future__ import annotations

from re import sub
from dataclasses import dataclass, field
from json import load
from pathlib import Path
from typing import Iterable, Iterator

from config import DATA_DIR
from pokemon.generations.ruleset import GenerationRuleset

DEFAULT_DATA_PATH = DATA_DIR / "pokedex.json"


SPRITE_KEYS = ("sprite", "shiny", "b", "b_shiny", "f", "shiny_f", "b_f", "b_shiny_f")

RARITY_TIERS = ("common", "uncommon", "rare", "epic", "legendary", "mythical")


def _same(a: str | None, b: str | None) -> bool:
    norm = lambda x: (x or "").lower().replace(" ", "-")
    return bool(a) and norm(a) == norm(b)


def _slot_of(ability: str | None, slots: tuple[AbilitySlot, ...]) -> tuple[bool, int] | None:
    hidden_seen = regular_seen = 0
    for slot in slots:
        if _same(ability, slot.name):
            return slot.is_hidden, (hidden_seen if slot.is_hidden else regular_seen)
        if slot.is_hidden:
            hidden_seen += 1
        else:
            regular_seen += 1
    return None


def ability_for_form(species: Species, form_slug: str | None, base_ability: str | None) -> str | None:
    if form_slug is None:
        return base_ability
    form = species.form(form_slug)
    if form is None or not form.abilities:
        return base_ability
    if any(_same(base_ability, s.name) for s in form.abilities):
        return base_ability
    wanted = _slot_of(base_ability, species.abilities)
    regular = [s for s in form.abilities if not s.is_hidden]
    hidden = [s for s in form.abilities if s.is_hidden]
    if wanted is not None:
        is_hidden, index = wanted
        pool = hidden if is_hidden else regular
        if pool:
            return pool[min(index, len(pool) - 1)].name
    return (regular or hidden)[0].name


def resolve_form_change(
    species: Species, old_form: str | None, new_form: str | None, current_ability: str | None, saved_base_ability: str | None
) -> tuple[str | None, str | None]:
    if new_form is None:
        return (saved_base_ability or current_ability), None
    base = saved_base_ability if old_form is not None and saved_base_ability else current_ability
    return ability_for_form(species, new_form, base), base


@dataclass(frozen=True, slots=True)
class SpeciesForm:
    slug: str
    name: str
    types: tuple[str, ...]
    base_stats: dict[str, int]
    abilities: tuple[AbilitySlot, ...]
    is_mega: bool = False
    is_battle_only: bool = False
    sprites: dict[str, str] = field(default_factory=dict, compare=False)

    @property
    def bst(self) -> int:
        return sum(self.base_stats.values())


@dataclass(frozen=True, slots=True)
class AbilitySlot:
    name: str
    is_hidden: bool = False


@dataclass(frozen=True, slots=True)
class EvolutionLink:
    to_id: int
    to_name: str


@dataclass(frozen=True, slots=True)
class Species:
    id: int
    name: str
    types: tuple[str, ...]
    base_stats: dict[str, int]
    abilities: tuple[AbilitySlot, ...]

    generation_introduced: int
    rarity: str = "common"

    catch_rate: int = 45
    growth_rate: str = "medium"
    base_friendship: int = 70
    hatch_counter: int = 20
    gender_rate: int = -1
    egg_groups: tuple[str, ...] = ()

    height_m: float = 0.0
    weight_kg: float = 0.0
    effort_yield: dict[str, int] = field(default_factory=dict)
    base_experience: int = 64
    genus: str = ""
    flavor_text: str | None = None

    forms: tuple[SpeciesForm, ...] = ()
    mega_forms: tuple[SpeciesForm, ...] = ()

    prevo: int | None = None
    evolves_to: tuple[EvolutionLink, ...] = ()

    needs_pokeapi_enrichment: bool = False
    sprites: dict[str, str] = field(default_factory=dict, compare=False)

    @property
    def bst(self) -> int:
        return sum(self.base_stats.values())

    def is_genderless(self) -> bool:
        return self.gender_rate == -1

    def form(self, slug: str | None) -> SpeciesForm | None:
        if not slug:
            return None
        for f in (*self.forms, *self.mega_forms):
            if f.slug == slug:
                return f
        return None

    def display_types(self, form_slug: str | None = None) -> tuple[str, ...]:
        f = self.form(form_slug)
        return f.types if f else self.types

    def display_base_stats(self, form_slug: str | None = None) -> dict[str, int]:
        f = self.form(form_slug)
        return f.base_stats if f else self.base_stats


def _abilities_from_dict(raw: list[dict]) -> tuple[AbilitySlot, ...]:
    return tuple(AbilitySlot(name=a["name"], is_hidden=bool(a.get("is_hidden"))) for a in raw)


def _sprites_from_dict(raw: dict) -> dict[str, str]:
    return {k: raw[k] for k in SPRITE_KEYS if raw.get(k)}


def _form_from_dict(raw: dict) -> SpeciesForm:
    return SpeciesForm(
        slug=raw["slug"],
        name=raw["name"],
        types=tuple(raw["types"]),
        base_stats=dict(raw["base_stats"]),
        abilities=_abilities_from_dict(raw.get("abilities", [])),
        is_mega=bool(raw.get("is_mega")),
        is_battle_only=bool(raw.get("is_battle_only")),
        sprites=_sprites_from_dict(raw),
    )


def _species_from_dict(raw: dict) -> Species:
    return Species(
        id=raw["id"],
        name=raw["name"],
        types=tuple(raw["types"]),
        base_stats=dict(raw["base_stats"]),
        abilities=_abilities_from_dict(raw.get("abilities", [])),
        generation_introduced=raw.get("generation_introduced", 1),
        rarity=raw.get("rarity", "common"),
        catch_rate=raw.get("catch_rate", 45),
        growth_rate=raw.get("growth_rate", "medium"),
        base_friendship=raw.get("base_friendship", 70),
        hatch_counter=raw.get("hatch_counter", 20),
        gender_rate=raw.get("gender_rate", -1),
        egg_groups=tuple(raw.get("egg_groups", ())),
        height_m=raw.get("height_m", 0.0),
        weight_kg=raw.get("weight_kg", 0.0),
        effort_yield=dict(raw.get("effort_yield", {})),
        base_experience=raw.get("base_experience", 64),
        genus=raw.get("genus", ""),
        flavor_text=raw.get("flavor_text"),
        forms=tuple(_form_from_dict(f) for f in raw.get("forms", ())),
        mega_forms=tuple(_form_from_dict(f) for f in raw.get("mega_forms", ())),
        prevo=raw.get("prevo"),
        evolves_to=tuple(EvolutionLink(**e) for e in raw.get("evolves_to", ())),
        needs_pokeapi_enrichment=bool(raw.get("needs_pokeapi_enrichment")),
        sprites=_sprites_from_dict(raw),
    )


class SpeciesRepository:
    def __init__(self, species: Iterable[Species]):
        self._by_id: dict[int, Species] = {}
        self._by_name: dict[str, Species] = {}
        self._ruleset_cache: dict[tuple[int, int], frozenset[int]] = {}
        for sp in species:
            self._by_id[sp.id] = sp
            self._by_name[sp.name.lower()] = sp

    @classmethod
    def load(cls, path: Path | str = DEFAULT_DATA_PATH) -> SpeciesRepository:
        path = Path(path)
        with path.open(encoding="utf-8") as fh:
            raw_list = load(fh)
        return cls(_species_from_dict(r) for r in raw_list)

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self) -> Iterator[Species]:
        return iter(self._by_id.values())

    def all(self) -> tuple[Species, ...]:
        return tuple(self._by_id.values())

    def for_generation(self, dex_id: int, generation: int | None) -> Species | None:
        species = self.get(dex_id)
        if species is None or generation is None:
            return species
        cache = self.__dict__.setdefault("_generation_cache", {})
        hit = cache.get((species.id, generation))
        if hit is None:
            from pokemon.generations.species_data import overlay
            hit = cache[(species.id, generation)] = overlay(species, generation)
        return hit

    def get(self, dex_id: int) -> Species | None:
        return self._by_id.get(dex_id)

    def get_or_raise(self, dex_id: int) -> Species:
        sp = self._by_id.get(dex_id)
        if sp is None:
            raise KeyError(f"No species with national dex number {dex_id}")
        return sp

    def by_name(self, name: str) -> Species | None:
        return self._by_name.get(name.strip().lower())

    def search(self, query: str, limit: int = 25) -> list[Species]:
        query = query.strip().lower()
        if not query:
            return list(self.all())[:limit]

        results: list[Species] = []
        seen: set[int] = set()

        if query.isdigit():
            for sp in self._by_id.values():
                if str(sp.id).startswith(query) and sp.id not in seen:
                    results.append(sp)
                    seen.add(sp.id)

        exact = self._by_name.get(query)
        if exact and exact.id not in seen:
            results.append(exact)
            seen.add(exact.id)

        for sp in self._by_id.values():
            if len(results) >= limit:
                break
            if sp.id in seen:
                continue
            if query in sp.name.lower():
                results.append(sp)
                seen.add(sp.id)

        return results[:limit]

    def allowed_ids_for_ruleset(self, ruleset: GenerationRuleset) -> frozenset[int]:
        key = (ruleset.number, ruleset.max_dex_number)
        cached = self._ruleset_cache.get(key)
        if cached is not None:
            return cached
        allowed = frozenset(
            sp.id
            for sp in self._by_id.values()
            if sp.id <= ruleset.max_dex_number and sp.generation_introduced <= ruleset.number
        )
        self._ruleset_cache[key] = allowed
        return allowed

    def for_ruleset(self, ruleset: GenerationRuleset) -> list[Species]:
        allowed = self.allowed_ids_for_ruleset(ruleset)
        return [sp for sp in self._by_id.values() if sp.id in allowed]

    def is_allowed(self, dex_id: int, ruleset: GenerationRuleset) -> bool:
        return ruleset.species_allowed(dex_id) and dex_id in self._by_id


_default_repository: SpeciesRepository | None = None


def get_default_repository() -> SpeciesRepository:
    global _default_repository
    if _default_repository is None:
        _default_repository = SpeciesRepository.load()
    return _default_repository


EGG_GROUP_NAMES: dict[str, str] = {
    "monster": "Monster", "water1": "Water 1", "water2": "Water 2", "water3": "Water 3", "bug": "Bug", "flying": "Flying",
    "ground": "Field", "fairy": "Fairy", "plant": "Grass", "humanshape": "Human-Like", "mineral": "Mineral",
    "indeterminate": "Amorphous", "ditto": "Ditto", "dragon": "Dragon", "no-eggs": "Undiscovered"
}
FIELD_EGG_GROUP_RENAMED_IN = 4


def egg_group_name(key: str, generation: int | None = None) -> str:
    if key == "ground" and generation is not None and generation < FIELD_EGG_GROUP_RENAMED_IN:
        return "Ground"
    return EGG_GROUP_NAMES.get(key, key.replace("-", " ").title())


def egg_group_names(generation: int | None = None) -> list[str]:
    return [egg_group_name(k, generation) for k in EGG_GROUP_NAMES]

def species_slug(species: Species) -> str:
    return sub(r"[^a-z0-9]+", "-", species.name.lower()).strip("-")


def form_suffix(species: Species, form_slug: str | None) -> str | None:
    prefix = species_slug(species) + "-"
    if form_slug and form_slug.startswith(prefix):
        return form_slug[len(prefix):]
    return None


def carry_form_slug(from_species: Species | None, form_slug: str | None, to_species: Species | None) -> str | None:
    if not form_slug or from_species is None or to_species is None:
        return None
    suffix = form_suffix(from_species, form_slug)
    if suffix is None:
        return None
    candidate = f"{species_slug(to_species)}-{suffix}"
    return candidate if to_species.form(candidate) else None
