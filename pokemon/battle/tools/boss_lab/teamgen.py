from __future__ import annotations

import random
from functools import lru_cache

from .sets import validate_sets
from pokemon.dex.species import get_default_repository as species_repo

LEVEL = 100

ARCHETYPES: dict[str, list[str]] = {
    "balance": ["lead", "pivot", "pwall", "swall", "sweeper", "breaker"],
    "offense": ["lead", "sweeper", "sweeper", "breaker", "revenge", "setup"],
    "bulky-offense": ["hazard", "wall", "setup", "breaker", "revenge", "pivot"],
    "setup": ["lead", "setup", "setup", "sweeper", "wall", "revenge"],
    "weather": ["weather", "sweeper", "breaker", "pivot", "wall", "setup"],
    "stall": ["hazard", "pwall", "swall", "wall", "cleric", "utility"],
    "hazard-control": ["hazard", "remove", "pivot", "sweeper", "wall", "breaker"]
}
BST_TOLERANCE = 0.035


@lru_cache(maxsize=1)
def _pool() -> tuple[list[tuple], dict[str, list[int]]]:
    good, bad = validate_sets()
    if bad:
        raise RuntimeError("invalid curated sets: " + "; ".join(bad))
    idx: dict[str, list[int]] = {}
    for i, e in enumerate(good):
        for r in e[5]:
            idx.setdefault(r, []).append(i)
    return good, idx


def _bst(name: str) -> int:
    return sum(species_repo().by_name(name).base_stats.values())


def to_spec(entry: tuple) -> dict:
    sp, ability, item, nature, moves, roles = entry
    return dict(species=sp, level=LEVEL, nature=nature, ability=ability, item=item, moves=list(moves),
                evs=_evs_for(nature, moves), roles=sorted(roles))


def _evs_for(nature: str, moves: list[str]) -> dict:
    return { "hp": 4, "attack": 252, "speed": 252 } if nature in ("Jolly", "Adamant", "Naive") else \
        { "hp": 252, "defense": 128, "special-defense": 128 } if nature in ("Bold", "Impish", "Calm", "Careful", "Relaxed", "Sassy") \
        else { "hp": 4, "special-attack": 252, "speed": 252 }


def build_team(rng: random.Random, archetype: str, banned: set[str]) -> list[tuple]:
    good, idx = _pool()
    for _ in range(60):
        used: set[str] = set(banned)
        picks: list[tuple] = []
        ok = True
        items_seen: set[str] = set()
        for role in ARCHETYPES[archetype]:
            cands = [good[i] for i in idx.get(role, []) if good[i][0] not in used and good[i][2] not in items_seen]
            if not cands:
                cands = [good[i] for i in idx.get(role, []) if good[i][0] not in used]
            if not cands:
                ok = False
                break
            e = rng.choice(cands)
            picks.append(e)
            used.add(e[0])
            items_seen.add(e[2])
        if ok:
            return picks
    raise RuntimeError(f"couldn't build a {archetype} team")


def team_bst(team: list[tuple]) -> int:
    return sum(_bst(e[0]) for e in team)


def make_pair(seed: int | str, *, avoid_mirror_stall: bool = True) -> dict:
    rng = random.Random(str(seed))
    names = list(ARCHETYPES)
    for _ in range(400):
        a_arch, p_arch = rng.choice(names), rng.choice(names)
        if a_arch == p_arch and rng.random() < 0.7:
            continue
        if avoid_mirror_stall and a_arch == "stall" and p_arch == "stall":
            continue
        ai_team = build_team(rng, a_arch, set())
        pl_team = build_team(rng, p_arch, {e[0] for e in ai_team})
        a, b = team_bst(ai_team), team_bst(pl_team)
        if abs(a - b) / max(a, b) <= BST_TOLERANCE:
            return {
                "seed": str(seed),
                "ai_archetype": a_arch, "player_archetype": p_arch,
                "ai_team": [to_spec(e) for e in ai_team],
                "player_team": [to_spec(e) for e in pl_team],
                "ai_bst": a, "player_bst": b
            }
    raise RuntimeError("couldn't build a balanced pair")


def make_round(round_id: int | str, count: int = 3, base: str = "boss-lab") -> list[dict]:
    return [make_pair(f"{base}:{round_id}:{i}") for i in range(count)]


def describe_team(team: list[dict]) -> str:
    lines = []
    for i, m in enumerate(team, 1):
        lines.append(f"  {i}. {m['species']:<12} {m['item']:<14} {m['ability']:<13} {m['nature']:<7} "
                     + ", ".join(m["moves"]))
    return "\n".join(lines)
