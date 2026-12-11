from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import DATA_DIR  # noqa: E402
from pokemon.battle.battler import Battler, Boosts, Identity, Moveset, MoveSlot, Vitals  # noqa: E402
from pokemon.battle.bootstrap import BattleRegistries, load_registries  # noqa: E402
from pokemon.battle.engine import BattleEngine  # noqa: E402
from pokemon.battle.field import Field  # noqa: E402
from pokemon.dex.species import get_default_repository as species_repo  # noqa: E402
from pokemon.dex.stat_keys import CANONICAL_STAT, STAT_KEYS  # noqa: E402
from pokemon.generations.ruleset import ALL_GENERATIONS, GEN_6  # noqa: E402

DEFAULT_GENERATION = 6


@lru_cache(maxsize=1)
def registries() -> BattleRegistries:
    return load_registries(Path(DATA_DIR))


def ruleset(gen: int = DEFAULT_GENERATION):
    return ALL_GENERATIONS.get(gen, GEN_6)


def _long_stats(d: dict | None, default: int) -> dict[str, int]:
    d = {CANONICAL_STAT.get(k, k): v for k, v in (d or {}).items()}
    return {k: int(d.get(k, default)) for k in STAT_KEYS}


def max_hp_for(base_hp: int, level: int, iv: int, ev: int) -> int:
    return int((2 * base_hp + iv + ev // 4) * level / 100) + level + 10


def make_battler(battler_id: str, spec: dict, owner_id=None) -> Battler:
    sp = species_repo().by_name(spec["species"])
    if sp is None:
        raise KeyError(f"unknown species {spec['species']!r}")
    ivs = _long_stats(spec.get("ivs"), 31)
    evs = _long_stats(spec.get("evs"), 0)
    level = int(spec.get("level", 50))
    max_hp = 1 if sp.id == 292 else max_hp_for(sp.base_stats.get("hp", 1), level, ivs["hp"], evs["hp"])
    ability = spec.get("ability") or next((a.name for a in sp.abilities if not a.is_hidden), "")
    identity = Identity(
        species_id=sp.id, species_name=sp.name, types=list(sp.types), base_stats=dict(sp.base_stats),
        ability_slug=ability, held_item=spec.get("item") or "", gender="genderless",
        nickname=spec.get("nickname"), level=level, nature=spec.get("nature", "Hardy"),
        ivs=ivs, evs=evs, weight_kg=sp.weight_kg, friendship=255, can_evolve=bool(sp.evolves_to),
        shiny=False, form_slug=None, emoji="")
    reg = registries()
    slots = []
    for slug in spec["moves"]:
        pp = reg.moves.spec(slug).pp
        slots.append(MoveSlot(move_slug=slug, pp=pp, max_pp=pp))
    b = Battler(battler_id, identity, Vitals(hp=max_hp, max_hp=max_hp), Boosts(), Moveset(slots))
    b.owner_id = owner_id
    return b


def build_engine(team_a: list[dict], team_b: list[dict], *, name_a: str = "Player", name_b: str = "Boss", gen: int = DEFAULT_GENERATION):
    field = Field("challengers", "boss", side_a_trainer=name_a, side_b_trainer=name_b)
    for side, team, tag in ((field.side_a, team_a, "a"), (field.side_b, team_b, "b")):
        for i, spec in enumerate(team):
            b = make_battler(f"{tag}:{i}", spec, owner_id=name_a if tag == "a" else name_b)
            if i == 0:
                side.place(0, b)
            else:
                side.bench.append(b)
            side.roster.append(b)
    reg = registries()
    engine = BattleEngine(field, abilities=reg.abilities, moves=reg.moves, items=reg.items, ruleset=ruleset(gen))
    return engine, field.side_a, field.side_b


def species_repo_():
    return species_repo()
