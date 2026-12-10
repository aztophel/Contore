# TODO: this does not need to be its own file
from __future__ import annotations

from collections.abc import Iterable, Mapping

_NO_PARTNER_GROUPS = frozenset({ "no-eggs", "ditto" })


def _can_pass_down(record: Mapping) -> bool:
    return record["gender_rate"] != -1 and not set(record["egg_groups"]) <= _NO_PARTNER_GROUPS


def species_without_egg_move_access(records: Iterable[Mapping]) -> set[int]:
    by_id = {r["id"]: r for r in records}

    def root(sid: int) -> int:
        seen = set()
        while by_id[sid].get("prevo") in by_id and sid not in seen:
            seen.add(sid)
            sid = by_id[sid]["prevo"]
        return sid

    fertile_roots = {root(sid) for sid, r in by_id.items() if _can_pass_down(r)}
    return {sid for sid in by_id if root(sid) not in fertile_roots}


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
