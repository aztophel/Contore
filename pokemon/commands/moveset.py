from __future__ import annotations

from dataclasses import dataclass

from config import DATA_DIR
from pokemon.battle.move_spec import MoveCategory
from pokemon.battle.registry import MoveRegistry
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.moves_repo import display_name

DATA_DIR = DATA_DIR

_FALLBACK_PP = 35

_registry: MoveRegistry | None = None
_registry_load_attempted = False


def get_move_registry() -> MoveRegistry:
    global _registry, _registry_load_attempted
    if _registry is None:
        _registry = MoveRegistry()
    if not _registry_load_attempted:
        _registry_load_attempted = True
        data_path = DATA_DIR / "moves_data.json"
        if data_path.exists():
            _registry.load(data_path)
    return _registry


def move_pp(move_slug: str) -> int:
    registry = get_move_registry()
    try:
        return registry.spec(move_slug).pp
    except KeyError:
        return _FALLBACK_PP


def move_display_name(move_slug: str) -> str:
    registry = get_move_registry()
    try:
        return registry.spec(move_slug).display_name
    except KeyError:
        return display_name(move_slug)


def move_summary(move_slug: str) -> dict:
    registry = get_move_registry()
    try:
        spec = registry.spec(move_slug)
        return {
            "display_name": spec.display_name, "type_name": spec.type_name,
            "category": spec.category.value, "base_power": spec.base_power, "pp": spec.pp,
        }
    except KeyError:
        return {
            "display_name": move_display_name(move_slug), "type_name": None,
            "category": "status", "base_power": None, "pp": _FALLBACK_PP,
        }


def is_damaging_move(move_slug: str) -> bool:
    registry = get_move_registry()
    try:
        return registry.spec(move_slug).category != MoveCategory.STATUS
    except KeyError:
        return True


@dataclass(frozen=True, slots=True)
class MoveSlot:
    name: str
    pp: int
    max_pp: int


def ensure_attacking_move(selected: list[str], available: list[str]) -> list[str]:
    if any(is_damaging_move(m) for m in selected):
        return selected
    damaging_learnable = [n for n in dict.fromkeys(available) if is_damaging_move(n)]
    if not damaging_learnable:
        return selected
    replacement = damaging_learnable[-1]
    if replacement in selected:
        return selected
    if len(selected) >= 4:
        return selected[1:] + [replacement]
    return selected + [replacement]


def roll_initial_moveset(species_id: int, level: int) -> list[MoveSlot]:
    learnable = get_learnsets().get(species_id).moves_at_or_below(level)
    if not learnable:
        learnable = ["tackle"]
    selected = list(dict.fromkeys(learnable))[-4:]
    selected = ensure_attacking_move(selected, learnable)
    return [MoveSlot(name=slug, pp=move_pp(slug), max_pp=move_pp(slug)) for slug in selected]
