from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from collections.abc import Iterable, Mapping

from config import DATA_DIR

from .species import get_default_repository as get_species_repo

DEFAULT_DATA_PATH = DATA_DIR / "learnsets.json"
_NO_PARTNER_GROUPS = frozenset({ "undiscovered", "ditto" })


def _can_pass_down(record: Mapping) -> bool:
    return record["gender_rate"] != -1 and not set(record["egg_groups"]) <= _NO_PARTNER_GROUPS


def species_without_egg_move_access(records: Iterable[Mapping]) -> set[int]:
    by_id = { r["id"]: r for r in records }

    def root(sid: int) -> int:
        seen = set()
        while by_id[sid].get("prevo") in by_id and sid not in seen:
            seen.add(sid)
            sid = by_id[sid]["prevo"]
        return sid

    fertile_roots = { root(sid) for sid, r in by_id.items() if _can_pass_down(r) }
    return { sid for sid in by_id if root(sid) not in fertile_roots }


def reclassify_unobtainable_egg_moves(learnsets: dict[str, dict], records: Iterable[Mapping]) -> int:
    locked = species_without_egg_move_access(records)
    changed = 0
    for sid in locked:
        entry = learnsets.get(str(sid))
        if entry and entry.get("egg_moves"):
            entry["tm_moves"] = sorted(set(entry.get("tm_moves", ())) | set(entry["egg_moves"]))
            entry["egg_moves"] = []
            changed += 1
    return changed


@dataclass(frozen=True, slots=True)
class Learnset:
    species_id: int
    level_moves: tuple[tuple[int, str], ...] = ()
    egg_moves: tuple[str, ...] = ()
    tm_moves: tuple[str, ...] = ()
    tutor_moves: tuple[str, ...] = ()
    event_moves: tuple[str, ...] = ()

    def moves_at_or_below(self, level: int) -> list[str]:
        return [slug for lvl, slug in self.level_moves if lvl <= level]

    def moves_at_exactly(self, level: int) -> list[str]:
        return [slug for lvl, slug in self.level_moves if lvl == level]

    def all_learnable(self) -> set[str]:
        return {slug for _, slug in self.level_moves} | set(self.egg_moves) \
            | set(self.tm_moves) | set(self.tutor_moves) | set(self.event_moves)


def _learnset_from_dict(species_id: int, raw: dict) -> Learnset:
    return Learnset(
        species_id=species_id,
        level_moves=tuple((lvl, slug) for lvl, slug in raw.get("level_moves", ())),
        egg_moves=tuple(raw.get("egg_moves", ())),
        tm_moves=tuple(raw.get("tm_moves", ())),
        tutor_moves=tuple(raw.get("tutor_moves", ())),
        event_moves=tuple(raw.get("event_moves", ()))
    )


_EMPTY = Learnset(species_id=-1)
_MODERN_GENERATION = 7
GENERATION_DATA_PATH = DEFAULT_DATA_PATH.with_name("generation_learnsets.json")
XY_LEVEL_MOVES_PATH = DEFAULT_DATA_PATH.with_name("gen6_xy_level_moves.json")
_generation_tables: dict[int, dict[int, Learnset]] = {}


def _with_extra_level_moves(learnset: Learnset, extra: Iterable[tuple[int, str]]) -> Learnset:
    known = {slug for _, slug in learnset.level_moves}
    added = [(lvl, slug) for lvl, slug in extra if slug not in known]
    if not added:
        return learnset
    return replace(learnset, level_moves=tuple(sorted(learnset.level_moves + tuple(added), key=lambda entry: entry[0])))


def _merge_xy_level_moves(table: dict[int, Learnset]) -> None:
    if not XY_LEVEL_MOVES_PATH.exists():
        return
    with XY_LEVEL_MOVES_PATH.open(encoding="utf-8") as fh:
        raw = json.load(fh)
    for sid, moves in raw.items():
        entry = table.get(int(sid))
        if entry is not None:
            table[int(sid)] = _with_extra_level_moves(entry, ((lvl, slug) for lvl, slug in moves))


def _generation_table(generation: int) -> dict[int, Learnset]:
    if not _generation_tables and GENERATION_DATA_PATH.exists():
        with GENERATION_DATA_PATH.open(encoding="utf-8") as fh:
            raw = json.load(fh)
        for gen, species in raw.items():
            _generation_tables[int(gen)] = {int(sid): _learnset_from_dict(int(sid), entry) for sid, entry in species.items()}
        if 6 in _generation_tables:
            _merge_xy_level_moves(_generation_tables[6])
    return _generation_tables.get(generation, {})


def _reclassify_with_species_data(raw: dict[str, dict]) -> None:
    records = [{ "id": sp.id, "prevo": sp.prevo, "gender_rate": sp.gender_rate, "egg_groups": sp.egg_groups }
               for sp in get_species_repo().all()]
    reclassify_unobtainable_egg_moves(raw, records)


class LearnsetRepository:
    def __init__(self, learnsets: dict[int, Learnset]):
        self._by_id = learnsets

    @classmethod
    def load(cls, path: Path | str = DEFAULT_DATA_PATH) -> LearnsetRepository:
        path = Path(path)
        if not path.exists():
            return cls({})
        with path.open(encoding="utf-8") as fh:
            raw = json.load(fh)
        _reclassify_with_species_data(raw)
        return cls({int(sid): _learnset_from_dict(int(sid), entry) for sid, entry in raw.items()})

    def get(self, species_id: int, generation: int | None = None) -> Learnset:
        if generation is not None:
            species = get_species_repo().get(species_id)
            if species is not None:
                generation = max(generation, species.generation_introduced)
        if generation is not None and generation < _MODERN_GENERATION:
            table = _generation_table(generation)
            if table:
                return table.get(species_id, _EMPTY)
        return self._by_id.get(species_id, _EMPTY)

    def all(self) -> list[Learnset]:
        return list(self._by_id.values())

    def __len__(self) -> int:
        return len(self._by_id)


_default_repository: LearnsetRepository | None = None


def get_default_repository() -> LearnsetRepository:
    global _default_repository
    if _default_repository is None:
        _default_repository = LearnsetRepository.load()
    return _default_repository
