from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import re
import sys
import subprocess
import urllib.request
from json import load
from pathlib import Path
from typing import Any

from aiohttp import ClientSession

from config import DATA_DIR

from pokemon.battle.move_spec import MoveFlag, MoveSpec
from pokemon.dex.gamedata import ABILITIES_PATH, ITEMS_PATH, MOVES_PATH, read_data_json, write_data_json
from pokemon.dex.items_repo import TRADE_EVOLUTION_ITEMS
from pokemon.dex.learnsets_repo import reclassify_unobtainable_egg_moves
from pokemon.dex.species import SPRITE_KEYS
from pokemon.dex.stat_keys import CORE_STAGE_KEYS, STAT_KEYS

DEX_DIR = Path(__file__).resolve().parent

NATIONAL_DEX_MAX = 1025

GEN_DEX_CUTOFFS: list[tuple[int, int]] = [
    (1, 151), (2, 251), (3, 386), (4, 493), (5, 649), (6, 721), (7, 809), (8, 905), (9, 1025)
]

_POST_GEN6_FORME_MARKERS = (
    "alola", "galar", "hisui", "paldea", "gmax", "totem", "starter",
    "-cap", "world", "partner", "eternamax", "-z-", "unova-cap"
)

_MEGA_MARKER = "mega"


def species_gen_from_dex_number(dex_id: int) -> int:
    for gen, cutoff in GEN_DEX_CUTOFFS:
        if dex_id <= cutoff:
            return gen
    return GEN_DEX_CUTOFFS[-1][0]


def _load_showdown_json(showdown_dir: Path, name: str, *, required: bool = True) -> dict:
    path = showdown_dir / f"{name}.json"
    if not path.exists():
        if not required:
            return {}
        raise FileNotFoundError(
            f"{path} not found. Run `node tools/showdown_extract.js {showdown_dir}` "
            "against Pokemon Showdown's source code first, please."
        )
    with path.open(encoding="utf-8") as fh:
        return load(fh)




POKEAPI_STATS = { "hp": "hp", "attack": "atk", "defense": "def", "special-attack": "spa", "special-defense": "spd", "speed": "spe" }
POKEAPI_STAGES = { k: v for k, v in POKEAPI_STATS.items() if v != "hp" } | { "accuracy": "acc", "evasion": "eva" }


POKEAPI_GROWTH_RATES = {
    "slow-then-very-fast": "erratic", "fast": "fast", "medium": "medium-fast",
    "medium-slow": "medium-slow", "slow": "slow", "fast-then-very-slow": "fluctuating"
}


def _map_base_stats(showdown_stats: dict[str, int]) -> dict[str, int]:
    return {k: v for k, v in showdown_stats.items() if k in STAT_KEYS}


def _map_abilities(showdown_abilities: dict[str, str]) -> list[dict]:
    out = []
    for slot, name in showdown_abilities.items():
        if not name:
            continue
        out.append({
            "name": _slugify(name),
            "is_hidden": slot == "H"
        })
    return out


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


POKEAPI_EGG_GROUPS = {
    "monster": "monster", "water1": "water-1", "water2": "water-2", "water3": "water-3", "bug": "bug", "flying": "flying",
    "ground": "field", "fairy": "fairy", "plant": "grass", "humanshape": "human-like", "mineral": "mineral",
    "indeterminate": "amorphous", "ditto": "ditto", "dragon": "dragon", "no-eggs": "undiscovered"
}


def _normalize_egg_groups(groups: list[str]) -> list[str]:
    return [_slugify(g) for g in groups]


def _is_post_gen6_forme(forme: str) -> bool:
    lowered = forme.lower()
    return any(marker in lowered for marker in _POST_GEN6_FORME_MARKERS)


def _gender_rate_from_ratio(entry: dict) -> int:
    fixed = entry.get("gender")
    if fixed == "N":
        return -1
    if fixed == "M":
        return 0
    if fixed == "F":
        return 8
    ratio = entry.get("genderRatio")
    if not ratio:
        return -1
    female_frac = ratio.get("F", 0.0)
    return round(female_frac * 8)


def build_pokedex_from_showdown(showdown_dir: Path) -> tuple[list[dict], dict[str, int]]:
    pokedex = _load_showdown_json(showdown_dir, "Pokedex")

    by_num: dict[int, list[tuple[str, dict]]] = {}
    for sid, entry in pokedex.items():
        num = entry.get("num", -1)
        if num is None or num < 1 or num > NATIONAL_DEX_MAX:
            continue
        by_num.setdefault(num, []).append((sid, entry))

    species_records: list[dict] = []

    for num, entries in sorted(by_num.items()):
        base_sid, base_entry = next(
            ((sid, e) for sid, e in entries if not e.get("forme")), entries[0]
        )

        forms: list[dict] = []
        mega_forms: list[dict] = []
        for sid, entry in entries:
            forme = entry.get("forme")
            if sid == base_sid:
                continue
            if not forme or _is_post_gen6_forme(forme):
                continue
            form_record = {
                "slug": sid,
                "name": entry.get("name", sid),
                "types": entry.get("types", base_entry.get("types", [])),
                "base_stats": _map_base_stats(entry.get("baseStats", base_entry.get("baseStats", {}))),
                "abilities": _map_abilities(entry.get("abilities", {})),
                "is_mega": _MEGA_MARKER in forme.lower(),
                "is_battle_only": bool(entry.get("battleOnly"))
            }
            (mega_forms if form_record["is_mega"] else forms).append(form_record)

        prevo_name = base_entry.get("prevo")
        prevo_id = pokedex.get(_slugify(prevo_name) if prevo_name else "", {}).get("num") if prevo_name else None

        evolves_to = []
        for evo_name in base_entry.get("evos", []):
            evo_entry = pokedex.get(_slugify(evo_name), {})
            if evo_entry.get("num"):
                evolves_to.append({"to_id": evo_entry["num"], "to_name": evo_name})

        species_records.append({
            "id": num,
            "name": base_entry.get("name", base_sid),
            "types": base_entry.get("types", []),
            "base_stats": _map_base_stats(base_entry.get("baseStats", {})),
            "abilities": _map_abilities(base_entry.get("abilities", {})),
            "generation_introduced": species_gen_from_dex_number(num),
            "rarity": "common",
            "catch_rate": 45,
            "growth_rate": "medium-fast",
            "base_friendship": 70,
            "hatch_counter": 20,
            "gender_rate": _gender_rate_from_ratio(base_entry),
            "egg_groups": _normalize_egg_groups(base_entry.get("eggGroups", [])),
            "height_m": (base_entry.get("heightm") or 0.0),
            "weight_kg": (base_entry.get("weightkg") or 0.0),
            "effort_yield": {},
            "base_experience": 64,
            "genus": "",
            "flavor_text": None,
            "forms": forms,
            "mega_forms": mega_forms,
            "prevo": prevo_id,
            "evolves_to": evolves_to,
            "needs_pokeapi_enrichment": True
        })

    assign_rarity_tiers(species_records)
    return species_records, {}


def assign_rarity_tiers(species_records: list[dict]) -> None:
    evolves_from: dict[int, int] = {}
    for rec in species_records:
        for evo in rec["evolves_to"]:
            evolves_from[evo["to_id"]] = rec["id"]
    has_prevo_or_evo = {
        rec["id"] for rec in species_records if rec["prevo"] or rec["evolves_to"]
    }

    for rec in species_records:
        bst = sum(rec["base_stats"].values())
        standalone = rec["id"] not in has_prevo_or_evo
        if standalone and bst >= 670:
            rec["rarity"] = "mythical" if bst >= 700 and rec["id"] not in (144, 145, 146, 243, 244, 245) else "legendary"
        elif standalone and bst >= 560:
            rec["rarity"] = "legendary"
        elif bst >= 575:
            rec["rarity"] = "epic"
        elif bst >= 500:
            rec["rarity"] = "rare"
        elif bst >= 400:
            rec["rarity"] = "uncommon"
        else:
            rec["rarity"] = "common"


_LEARNSET_CODE_RE = re.compile(r"^(\d)")


def move_slug_from_name(name: str) -> str:
    slug = _slugify(name.replace("'", "").replace("\u2019", ""))
    return "vice-grip" if slug == "vise-grip" else slug


def build_generation_availability(showdown_dir: Path, species_records: list[dict]) -> dict[str, Any]:
    learnsets = _load_showdown_json(showdown_dir, "Learnsets")
    pokedex = _load_showdown_json(showdown_dir, "Pokedex")
    abilities = _load_showdown_json(showdown_dir, "Abilities")
    gen2_learnsets = _load_showdown_json(showdown_dir, "Gen2Learnsets", required=False)
    move_slugs = { sid: move_slug_from_name(m["name"]) for sid, m in _load_showdown_json(showdown_dir, "Moves").items() }

    species_gen = {rec["id"]: rec["generation_introduced"] for rec in species_records}

    move_min_gen: dict[str, int] = {}
    for source in (learnsets, gen2_learnsets):
        for sid, entry in source.items():
            dex_num = pokedex.get(sid, {}).get("num")
            if dex_num is None or dex_num > NATIONAL_DEX_MAX:
                continue
            for move_id, codes in entry.get("learnset", {}).items():
                move_slug = move_slugs.get(move_id)
                if move_slug is None:
                    continue
                for code in codes:
                    m = _LEARNSET_CODE_RE.match(code)
                    if not m:
                        continue
                    gen = int(m.group(1))
                    if gen < 1 or gen > 9:
                        continue
                    if move_slug not in move_min_gen or gen < move_min_gen[move_slug]:
                        move_min_gen[move_slug] = gen

    ability_min_gen: dict[str, int] = {}
    for sid, entry in pokedex.items():
        dex_num = entry.get("num")
        if dex_num is None or dex_num > NATIONAL_DEX_MAX:
            continue
        sp_gen = species_gen.get(dex_num, 1)
        for slot, ability_name in entry.get("abilities", {}).items():
            if not ability_name:
                continue
            slug = _slugify(ability_name)
            gen = max(sp_gen, 5) if slot == "H" else sp_gen
            if slug not in ability_min_gen or gen < ability_min_gen[slug]:
                ability_min_gen[slug] = gen
    for slug in abilities:
        canonical = _slugify(abilities[slug].get("name", slug))
        ability_min_gen.setdefault(canonical, 6)

    return {
        "species": {str(rec["id"]): rec["generation_introduced"] for rec in species_records},
        "moves": move_min_gen,
        "abilities": ability_min_gen
    }


def _resolve_trade_item_slug(evo_item_name: str | None) -> str | None:
    if not evo_item_name:
        return None

    def _norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    target = _norm(evo_item_name)
    for display_name, data in TRADE_EVOLUTION_ITEMS.items():
        if _norm(display_name) == target:
            return data["slug"]
    return _slugify(evo_item_name)


def build_evolution_chains(showdown_dir: Path, species_records: list[dict]) -> dict[str, list[dict]]:
    pokedex = _load_showdown_json(showdown_dir, "Pokedex")
    chains: dict[str, list[dict]] = {}

    for rec in species_records:
        for evo in rec["evolves_to"]:
            to_entry = pokedex.get(_slugify(evo["to_name"]), {})
            evo_item_slug = _slugify(to_entry["evoItem"]) if to_entry.get("evoItem") else None
            evo_type = to_entry.get("evoType")
            condition = {
                "to_id": evo["to_id"],
                "to_name": evo["to_name"],
                "trigger": _showdown_evo_trigger(to_entry),
                "min_level": to_entry.get("evoLevel"),
                "min_happiness": 220 if to_entry.get("evoType") == "levelFriendship" else None,
                "time_of_day": _time_of_day_from_condition(to_entry.get("evoCondition")),
                "item": evo_item_slug if evo_type == "useItem" else None,
                "held_item": _resolve_trade_item_slug(to_entry["evoItem"]) if evo_type == "trade" and to_entry.get("evoItem") else None,
                "known_move": _slugify(to_entry["evoMove"]) if to_entry.get("evoMove") else None,
                "known_move_type": None,
                "gender": {"M": 2, "F": 1}.get(to_entry.get("evoGender")),
                "needs_rain": False,
                "relative_physical_stats": None,
                "party_species": None,
                "party_type": None,
                "trade_species": (
                    pokedex.get(_slugify(_trade_partner_species(to_entry.get("evoCondition"))), {}).get("num")
                    if evo_type == "trade" and to_entry.get("evoCondition") else None
                ),
                "location": None,
                "near_special_rock": False,
                "min_beauty": None,
                "min_steps": None,
                "min_damage_taken": None,
                "min_move_count": None,
                "needs_multiplayer": False,
                "turn_upside_down": False,
                "region": None
            }
            chains.setdefault(str(rec["id"]), []).append(condition)

    return chains


def _trade_partner_species(evo_condition: str | None) -> str:
    if not evo_condition:
        return ""
    m = re.search(r"with an? (.+)$", evo_condition, re.IGNORECASE)
    return m.group(1) if m else ""


def _showdown_evo_trigger(entry: dict) -> str:
    evo_type = entry.get("evoType")
    return {
        "levelFriendship": "level-up",
        "levelMove": "level-up",
        "levelExtra": "level-up",
        "trade": "trade",
        "useItem": "use-item",
        "other": "other"
    }.get(evo_type, "level-up")


def _time_of_day_from_condition(condition: str | None) -> str | None:
    if not condition:
        return None
    lowered = condition.lower()
    if "day" in lowered:
        return "day"
    if "night" in lowered:
        return "night"
    return None


def build_items_from_showdown(showdown_dir: Path) -> dict[str, dict]:
    raw = _load_showdown_json(showdown_dir, "Items")
    out: dict[str, dict] = {name: dict(entry) for name, entry in read_data_json(ITEMS_PATH).items()}
    for entry in raw.values():
        name = entry.get("name")
        if not name or entry.get("isNonstandard") in ("CAP", "Custom"):
            continue
        item = out.setdefault(name, {})
        fling = entry.get("fling")
        if fling and fling.get("basePower"):
            data: dict[str, Any] = {"bp": fling["basePower"]}
            if fling.get("status"):
                data["status"] = fling["status"]
            if fling.get("volatileStatus"):
                data["volatile"] = fling["volatileStatus"]
            if entry.get("isBerry"):
                data["berry"] = True
            elif fling.get("effect") is not None:
                data["effect"] = True
            item["fling"] = data
        gift = entry.get("naturalGift")
        if gift:
            item["natural_gift"] = {"bp": gift["basePower"], "type": gift["type"]}
    return {k: out[k] for k in sorted(out) if out[k]}


def build_abilities_from_showdown(showdown_dir: Path) -> dict[str, dict]:
    raw = _load_showdown_json(showdown_dir, "Abilities")
    existing = read_data_json(ABILITIES_PATH)
    out: dict[str, dict] = {}
    for key, entry in raw.items():
        if entry.get("isNonstandard") in ("CAP", "Custom") or key == "noability":
            continue
        slug = _slugify(entry.get("name", key))
        item = dict(existing.get(slug, {}))
        flags = [f for f, on in (entry.get("flags") or {}).items() if on and f in _ENGINE_ABILITY_FLAGS]
        if flags:
            item["flags"] = flags
        else:
            item.pop("flags", None)
        out[slug] = item
    return {k: out[k] for k in sorted(out)}


_ENGINE_ABILITY_FLAGS = frozenset({"cantsuppress", "failroleplay", "failskillswap", "noentrain", "noreceiver", "notrace"})


_LEVEL_CODE_RE = re.compile(r"^([1-9])L(\d+)$")
_OTHER_CODE_RE = re.compile(r"^([1-9])([EMT])")


def build_learnsets_from_showdown(showdown_dir: Path, species_records: list[dict]) -> dict[str, dict]:
    learnsets = _load_showdown_json(showdown_dir, "Learnsets")
    gen2_learnsets = _load_showdown_json(showdown_dir, "Gen2Learnsets", required=False)
    pokedex = _load_showdown_json(showdown_dir, "Pokedex")

    dex_num_by_slug = {sid: entry.get("num") for sid, entry in pokedex.items()}
    valid_ids = {rec["id"] for rec in species_records}

    level_best: dict[int, dict[str, tuple[tuple[int, int], int]]] = {}
    other_best: dict[int, dict[str, set[str]]] = {}

    for source in (learnsets, gen2_learnsets):
        for sid, entry in source.items():
            dex_id = dex_num_by_slug.get(sid)
            if dex_id not in valid_ids:
                continue
            for move_slug, codes in entry.get("learnset", {}).items():
                for code in codes:
                    m = _LEVEL_CODE_RE.match(code)
                    if m:
                        gen, level = int(m.group(1)), int(m.group(2))
                        if gen > 6:
                            continue
                        by_move = level_best.setdefault(dex_id, {})
                        rank = (gen, -level)
                        existing = by_move.get(move_slug)
                        if existing is None or rank > existing[0]:
                            by_move[move_slug] = (rank, level)
                        continue
                    m2 = _OTHER_CODE_RE.match(code)
                    if not m2:
                        continue
                    gen, method = int(m2.group(1)), m2.group(2)
                    if gen > 6 or method not in ("E", "M", "T"):
                        continue
                    other_best.setdefault(dex_id, {}).setdefault(method, set()).add(move_slug)

    out: dict[str, dict] = {}
    for dex_id in valid_ids:
        lvl_moves = sorted(
            (level, slug) for slug, (_, level) in level_best.get(dex_id, {}).items()
        )
        methods = other_best.get(dex_id, {})
        out[str(dex_id)] = {
            "level_moves": [[level, slug] for level, slug in lvl_moves],
            "egg_moves": sorted(methods.get("E", ())),
            "tm_moves": sorted(methods.get("M", ())),
            "tutor_moves": sorted(methods.get("T", ()))
        }
    reclassify_unobtainable_egg_moves(out, species_records)
    return out


_GENERATION_NAME_TO_NUM = {
    "generation-i": 1, "generation-ii": 2, "generation-iii": 3, "generation-iv": 4,
    "generation-v": 5, "generation-vi": 6, "generation-vii": 7, "generation-viii": 8,
    "generation-ix": 9
}


def _load_cache_json(cache_dir: Path, filename: str, *, required: bool = True) -> Any:
    path = cache_dir / filename
    if not path.exists():
        if not required:
            return None
        raise FileNotFoundError(
            f"{path} not found -- --pokeapi-cache must point at a directory "
            "containing the original bot's pokedex_cache.json, moves_cache.json, "
            "evolution_cache.json, and optionally move_descs.json / ability_cache.json."
        )
    with path.open(encoding="utf-8") as fh:
        return load(fh)


def _sprite_fields(entry: dict) -> dict[str, str]:
    return {k: entry[k] for k in SPRITE_KEYS if entry.get(k)}


def _map_form_record(entry: dict, *, is_mega: bool) -> dict:
    return {
        **_sprite_fields(entry),
        "slug": entry["slug"],
        "name": entry["name"],
        "types": entry.get("types", []),
        "base_stats": entry.get("base_stats", {}),
        "abilities": entry.get("abilities", []),
        "is_mega": is_mega,
        "is_battle_only": bool(entry.get("trigger_only"))
    }


def build_pokedex_from_pokeapi_cache(cache_dir: Path) -> list[dict]:
    raw = _load_cache_json(cache_dir, "pokedex_cache.json")
    evo_cache = _load_cache_json(cache_dir, "evolution_cache.json", required=False) or {}

    prevo_by_id: dict[int, int] = {}
    for from_id_str, edges in evo_cache.items():
        for edge in edges:
            prevo_by_id[edge["to_id"]] = int(from_id_str)

    species_records: list[dict] = []
    for entry in raw:
        dex_id = entry["id"]
        if dex_id < 1 or dex_id > NATIONAL_DEX_MAX:
            continue

        forms = [_map_form_record(f, is_mega=False) for f in entry.get("forms", [])]
        mega_forms = [_map_form_record(f, is_mega=True) for f in entry.get("mega_forms", [])]
        evolves_to = [{"to_id": e["to_id"], "to_name": e["to_name"]}
                      for e in evo_cache.get(str(dex_id), [])]

        species_records.append({
            "id": dex_id,
            "name": entry["name"],
            "types": entry.get("types", []),
            "base_stats": entry.get("base_stats", {}),
            "abilities": entry.get("abilities", []),
            "generation_introduced": _GENERATION_NAME_TO_NUM.get(
                entry.get("generation"), species_gen_from_dex_number(dex_id)),
            "rarity": "common",
            "catch_rate": entry.get("catch_rate", 45),
            "growth_rate": entry["growth_rate"],
            "base_friendship": entry.get("base_friendship", 70),
            "hatch_counter": entry.get("hatch_counter", 20),
            "gender_rate": entry.get("gender_rate", -1),
            "egg_groups": entry.get("egg_groups", []),
            "height_m": (entry.get("height") or 0) / 10,
            "weight_kg": (entry.get("weight") or 0) / 10,
            "effort_yield": entry.get("effort_yield", {}),
            "base_experience": entry.get("base_experience", 64),
            "genus": entry.get("genera", ""),
            "flavor_text": entry.get("flavor_text"),
            "forms": forms,
            "mega_forms": mega_forms,
            "prevo": prevo_by_id.get(dex_id),
            "evolves_to": evolves_to,
            "needs_pokeapi_enrichment": False,
            **_sprite_fields(entry)
        })

    assign_rarity_tiers(species_records)
    return species_records


_EVOLUTION_OVERRIDES: dict[tuple[int, int, str], dict[str, Any]] = {
    (349, 350, "level-up"): {"min_beauty": 170},
    (133, 470, "level-up"): {"near_special_rock": True},
    (133, 471, "level-up"): {"near_special_rock": True},
    (133, 700, "level-up"): {"min_happiness": 160, "known_move_type": "fairy"},
    (82,  462, "level-up"): {"location": "special-magnetic-field"},
    (299, 476, "level-up"): {"location": "special-magnetic-field"},
    (588, 589, "trade"):    {"trade_species": 616},
    (616, 617, "trade"):    {"trade_species": 588},
    (458, 226, "level-up"): {"party_species": 223},
    (83,  865, "level-up"): {"form": "galar"},
    (122, 866, "level-up"): {"form": "galar"},
    (222, 864, "level-up"): {"form": "galar"},
    (264, 862, "level-up"): {"form": "galar"},
    (194, 195, "level-up"): {"not_form": "paldea"},
    (194, 980, "level-up"): {"form": "paldea"},
    (211, 904, "level-up"): {"form": "hisui"},
    (215, 461, "level-up"): {"not_form": "hisui"},
    (215, 903, "level-up"): {"form": "hisui"},
    (215, 903, "use-item"): {"form": "hisui"},
    (625, 983, "three-defeated-bisharp"): {"trigger": "level-up", "min_level": 64},
    (808, 809, "meltan-candies"): {"trigger": "level-up", "min_level": 40},
    (999, 1000, "gimmighoul-coins"): {"trigger": "level-up", "min_level": 36}
}

_UNFULFILLABLE_FILTER_FIELDS = (
    "location", "min_beauty", "min_steps", "min_damage_taken", "min_move_count",
    "needs_multiplayer", "needs_rain", "turn_upside_down", "region", "near_special_rock"
)


def _bst_based_evo_level(to_id: int, species_by_id: dict[int, dict]) -> int:
    bst = sum(species_by_id.get(to_id, {}).get("base_stats", {}).values()) or 400
    return max(12, min(42, 16 + int((bst - 300) / 300 * 24)))


def _finalize_evolution_bucket(bucket: list[dict], species_by_id: dict[int, dict]) -> list[dict]:
    blocked = [e for e in bucket if any(e.get(f) for f in _UNFULFILLABLE_FILTER_FIELDS)]
    if not blocked:
        return bucket
    if len(blocked) < len(bucket):
        return [e for e in bucket if e not in blocked]

    e = dict(bucket[0])
    e["trigger"] = "level-up"
    if not e.get("min_level"):
        e["min_level"] = _bst_based_evo_level(e["to_id"], species_by_id)
    for f in _UNFULFILLABLE_FILTER_FIELDS:
        e[f] = False if f in ("needs_multiplayer", "needs_rain", "turn_upside_down", "near_special_rock") else None
    return [e]


_EVOLUTION_CONDITION_DEFAULTS: dict[str, Any] = {
    "min_level": None, "min_happiness": None, "time_of_day": None, "item": None,
    "held_item": None, "known_move": None, "known_move_type": None, "gender": None,
    "needs_rain": False, "relative_physical_stats": None, "party_species": None,
    "party_type": None, "trade_species": None, "location": None,
    "near_special_rock": False, "min_beauty": None, "min_steps": None,
    "min_damage_taken": None, "min_move_count": None, "needs_multiplayer": False,
    "turn_upside_down": False, "region": None
}


def build_evolution_chains_from_pokeapi_cache(
    cache_dir: Path, species_records: list[dict],
) -> dict[str, list[dict]]:
    raw = _load_cache_json(cache_dir, "evolution_cache.json")
    valid_ids = {rec["id"] for rec in species_records}
    species_by_id = {rec["id"]: rec for rec in species_records}

    chains: dict[str, list[dict]] = {}
    for from_id_str, edges in raw.items():
        from_id = int(from_id_str)
        if from_id not in valid_ids:
            continue
        bucket: list[dict] = []
        for edge in edges:
            if edge["to_id"] not in valid_ids:
                continue
            full = dict(_EVOLUTION_CONDITION_DEFAULTS)
            full.update(edge)
            override = _EVOLUTION_OVERRIDES.get((from_id, edge["to_id"], edge.get("trigger", "level-up")))
            if override:
                full.update(override)
            bucket.append(full)
        if bucket:
            chains[from_id_str] = _finalize_evolution_bucket(bucket, species_by_id)
    return chains


def build_moves_data_from_pokeapi_cache(cache_dir: Path) -> dict[str, dict]:
    raw = _load_cache_json(cache_dir, "moves_cache.json")
    out: dict[str, dict] = {}
    for slug, move_dict in raw.items():
        move_dict = dict(move_dict)
        move_dict.setdefault("name", slug)
        out[slug] = MoveSpec.from_pokeapi_response(move_dict).to_dict()
    return out


def build_move_flavor_text_from_pokeapi_cache(cache_dir: Path) -> dict[str, str]:
    raw = _load_cache_json(cache_dir, "moves_cache.json")
    return {slug: d["description"] for slug, d in raw.items() if d.get("description")}


def merge_moves(specs: dict[str, dict] | None = None, *, flavor: dict[str, str] | None = None,
                descs: dict[str, dict] | None = None, gen_overrides: dict[str, dict[str, dict]] | None = None) -> dict[str, dict]:
    existing = read_data_json(MOVES_PATH)
    desc_by_slug = {_slugify(name.replace("'", "")): d for name, d in (descs or {}).items()}
    out: dict[str, dict] = {}
    for slug in dict.fromkeys([*(specs or {}), *existing]):
        old = existing.get(slug, {})
        if specs and slug in specs:
            entry = dict(specs[slug])
        else:
            entry = { k: v for k, v in old.items() if k not in ("text", "gens", "gimmick") }

        if "slug" not in entry:
            continue
        text = dict(old.get("text", {}))
        if flavor and flavor.get(slug):
            text["flavor"] = flavor[slug]
        d = desc_by_slug.get(slug)
        if d:
            for src, dst in (("description", "short"), ("targets", "targets"), ("flags", "notes")):
                if d.get(src):
                    text[dst] = d[src]
        if text:
            entry["text"] = text
        if old.get("gimmick"):
            entry["gimmick"] = old["gimmick"]

        gens = old.get("gens") if gen_overrides is None else gen_overrides.get(slug)
        if gens:
            entry["gens"] = gens
        out[slug] = entry
    return out

_PS_TARGETS = {
    "normal": "selected-pokemon", "any": "selected-pokemon", "adjacentFoe": "selected-pokemon",
    "scripted": "selected-pokemon", "allAdjacentFoes": "all-opponents", "allAdjacent": "all-other-pokemon",
    "randomNormal": "random-opponent", "self": "user", "adjacentAlly": "ally", "adjacentAllyOrSelf": "ally",
    "allySide": "users-field", "allyTeam": "users-field", "foeSide": "opponents-field", "all": "entire-field",
    "allies": "user-and-allies"
}
_OWN_SIDE_PS_TARGETS = frozenset({ "self", "allySide", "allyTeam", "allies", "all", "foeSide", "adjacentAllyOrSelf" })
_PS_STATS = { k: k for k in CORE_STAGE_KEYS } | { "accuracy": "acc", "evasion": "eva" }
_PS_STATUS = { "par": "paralysis", "brn": "burn", "psn": "poison", "tox": "poison", "slp": "sleep", "frz": "freeze" }
_PS_FLAG_BITS = {
    "contact": MoveFlag.CONTACT, "sound": MoveFlag.SOUND, "bullet": MoveFlag.BULLET, "punch": MoveFlag.PUNCH,
    "bite": MoveFlag.BITE, "pulse": MoveFlag.PULSE, "powder": MoveFlag.POWDER, "dance": MoveFlag.DANCE,
    "recharge": MoveFlag.RECHARGE, "slicing": MoveFlag.SLICING, "wind": MoveFlag.WIND,
    "bypasssub": MoveFlag.SUBSTITUTE_BYPASS, "defrost": MoveFlag.DEFROST
}

_GEN_DATA_SKIP = frozenset({ "hidden-power", "beat-up", "struggle"})
_PS_NAME_ALIASES = { "vice-grip": "Vise Grip" }

_MANUAL_GEN_OVERRIDES: dict[str, dict[str, dict]] = {
    "struggle": { "1": { "type_name": "Normal", "accuracy": 100 }, "2": { "accuracy": 100 }, "3": { "accuracy": 100 }},
}


def _ps_flags(m: dict) -> int:
    bits = MoveFlag.NONE
    for f in m["flags"]:
        bits |= _PS_FLAG_BITS.get(f, MoveFlag.NONE)
    if m.get("thawsTarget"):
        bits |= MoveFlag.THAWS_TARGET
    if "protect" not in m["flags"] and m["target"] not in _OWN_SIDE_PS_TARGETS:
        bits |= MoveFlag.PROTECT_BYPASS
    return bits.value


def _ps_effects(m: dict) -> dict:
    status_move = m["category"] == "Status"
    out = { "ailment_chance": 0, "flinch_chance": 0, "stat_chance": 0, "stat_changes": [], "ailment": None }
    boosts = m.get("boosts") or m.get("selfBoosts") or m.get("selfBoost")
    if boosts:
        out["stat_changes"] = [{"stat": _PS_STATS[k], "change": v} for k, v in boosts.items()]
        out["stat_chance"] = 0 if status_move else 100
    if m.get("status"):
        out["ailment"] = _PS_STATUS.get(m["status"])
    for sec in m.get("secondaries") or ():
        chance = sec["chance"]
        if sec.get("status"):
            out["ailment"], out["ailment_chance"] = _PS_STATUS.get(sec["status"]), chance
        if sec.get("volatileStatus") == "flinch":
            out["flinch_chance"] = chance
        sec_boosts = sec.get("boosts") or (sec.get("self") or {}).get("boosts")
        if sec_boosts:
            out["stat_changes"] = [{"stat": _PS_STATS[k], "change": v} for k, v in sec_boosts.items()]
            out["stat_chance"] = chance
    return out


def _ps_fields(m: dict) -> dict:
    hits = m.get("multihit")
    lo, hi = (hits, hits) if isinstance(hits, int) else (hits or (1, 1))
    drain = round(100 * m["drain"][0] / m["drain"][1]) if m.get("drain") else 0
    if m.get("recoil"):
        drain = -round(100 * m["recoil"][0] / m["recoil"][1])
    return {
        "base_power": m["basePower"] if m["basePower"] > 1 else None,
        "accuracy": "always" if m["accuracy"] is True else m["accuracy"],
        "type_name": m["type"], "category": m["category"].lower(), "pp": m["pp"], "priority": m["priority"],
        "target": _PS_TARGETS.get(m["target"], "selected-pokemon"), "crit_rate_stage": 6 if m.get("willCrit") else m["critRatio"] - 1,
        "min_hits": lo, "max_hits": hi, "drain": drain,
        "healing": round(100 * m["heal"][0] / m["heal"][1]) if m.get("heal") else 0,
        "is_ohko": bool(m.get("ohko")), "flags": _ps_flags(m), **_ps_effects(m)
    }


def _base_value(entry: dict, key: str):
    if key == "accuracy":
        return "always" if entry.get("always_hits") else entry.get("accuracy")
    return entry.get(key)


def build_move_generations(gen_moves: dict[str, dict[str, dict]]) -> tuple[dict[str, dict], dict[str, dict], list[str]]:
    moves = read_data_json(MOVES_PATH)
    by_slug: dict[str, dict[int, dict]] = {}
    for gen_s, table in gen_moves.items():
        for name, m in table.items():
            by_slug.setdefault(_slugify(name.replace("'", "")), {})[int(gen_s)] = m
    for ours, ps_name in _PS_NAME_ALIASES.items():
        by_slug[ours] = {int(g): t[ps_name] for g, t in gen_moves.items() if ps_name in t}

    base_flags: dict[str, int] = {}
    base_fixes: dict[str, dict] = {}
    overrides: dict[str, dict] = {}
    notes: list[str] = []
    for slug, entry in moves.items():
        gens = by_slug.get(slug)
        if not gens:
            notes.append(f"{slug}: not in Showdown")
            continue
        ref_gen = max(gens)
        ref = _ps_fields(gens[ref_gen])
        base_flags[slug] = ref["flags"]
        if slug in _GEN_DATA_SKIP:
            flag_only = {str(g): {"flags": _ps_fields(m)["flags"]} for g, m in gens.items()
                         if g != ref_gen and _ps_fields(m)["flags"] != ref["flags"]}
            for g, manual in _MANUAL_GEN_OVERRIDES.get(slug, {}).items():
                flag_only.setdefault(g, {}).update(manual)
            if flag_only:
                overrides[slug] = dict(sorted(flag_only.items(), key=lambda kv: int(kv[0])))
            continue
        for k, ours in _corrections(entry, ref).items():
            notes.append(f"{slug}.{k}: corrected {_base_value(entry, k)!r} -> {ours!r} (Showdown)")
            base_fixes.setdefault(slug, {})[k] = ours
        trusted = {k for k, v in ref.items() if k == "flags" or _base_value(entry, k) == v or k in base_fixes.get(slug, {})}
        for k in sorted(set(ref) - trusted):
            notes.append(f"{slug}.{k}: Showdown {ref[k]!r} vs ours {_base_value(entry, k)!r} -- left alone")
        per_gen = {}
        for g, m in sorted(gens.items()):
            if g == ref_gen:
                continue
            fields = _ps_fields(m)
            diff = {k: v for k, v in fields.items() if k in trusted and v != ref[k]}
            if diff:
                per_gen[str(g)] = diff
        if per_gen:
            overrides[slug] = per_gen
    for slug, fixes in base_fixes.items():
        base_flags.setdefault(slug, 0)
    return {"flags": base_flags, "fixes": base_fixes}, overrides, notes


def build_move_gimmick_data(gen_moves: dict[str, dict[str, dict]]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for gen, key in (("7", "zMove"), ("8", "maxMove")):
        for name, m in gen_moves.get(gen, {}).items():
            data = m.get(key)
            if not data:
                continue
            slug = _slugify(name.replace("'", ""))
            if key == "maxMove":
                out.setdefault(slug, {})["max"] = data["basePower"]
            elif data.get("basePower"):
                out.setdefault(slug, {})["z"] = { "bp": data["basePower"] }
            elif data.get("effect"):
                out.setdefault(slug, {})["z"] = { "effect": data["effect"] }
            elif data.get("boost"):
                out.setdefault(slug, {})["z"] = { "boost": { _PS_STATS[k]: v for k, v in data["boost"].items() }}
    return out


def _corrections(entry: dict, ref: dict) -> dict:
    fixes = {}
    for k in ("min_hits", "max_hits", "pp"):
        if entry.get(k) != ref[k]:
            fixes[k] = ref[k]
    if entry.get("crit_rate_stage", 0) < 6 and entry.get("crit_rate_stage") != ref["crit_rate_stage"]:
        fixes["crit_rate_stage"] = ref["crit_rate_stage"]
    if not entry.get("drain") and ref["drain"] < 0:
        fixes["drain"] = ref["drain"]
    return fixes


def apply_showdown_move_generations(showdown_dir: Path) -> dict[str, dict]:
    tool = Path(__file__).parent / "tools" / "showdown_gen_moves.js"
    raw = subprocess.run(["node", str(tool), str(showdown_dir)], check=True, capture_output=True, text=True).stdout
    parsed = json.loads(raw)
    base, overrides, notes = build_move_generations(parsed)
    gimmicks = build_move_gimmick_data(parsed)
    for note in notes:
        print(f"[pokedex_builder]   note: {note}")
    moves = merge_moves(gen_overrides=overrides)
    for slug, flags in base["flags"].items():
        if slug in moves:
            moves[slug]["flags"] = flags
    for slug, fixes in base["fixes"].items():
        moves[slug].update(fixes)
    for slug, entry in moves.items():
        if slug in base["flags"]:
            entry.pop("gimmick", None)
        if slug in gimmicks:
            entry["gimmick"] = gimmicks[slug]
    return moves


_PS_STATIC_FLAGS = (
    "contact", "sound", "bullet", "punch", "bite", "pulse", "powder", "dance", "recharge", "slicing",
    "wind", "bypasssub", "protect", "charge", "heal", "reflectable", "snatch", "mirror", "gravity", "defrost"
)


def _normalize_static_showdown_move(m: dict) -> dict:
    secondaries = m.get("secondaries") or ([m["secondary"]] if m.get("secondary") else [])
    return {
        "type": m["type"], "category": m["category"], "basePower": m.get("basePower", 0), "accuracy": m.get("accuracy", True),
        "pp": m.get("pp", 5), "priority": m.get("priority", 0), "target": m.get("target", "normal"),
        "critRatio": m.get("critRatio") or 1, "willCrit": m.get("willCrit"), "multihit": m.get("multihit"), "drain": m.get("drain"),
        "recoil": m.get("recoil"), "heal": m.get("heal"), "status": m.get("status"), "boosts": m.get("boosts"),
        "selfBoost": (m.get("selfBoost") or {}).get("boosts"), "selfBoosts": (m.get("self") or {}).get("boosts"),
        "secondaries": [{
            "chance": sec.get("chance", 100), "status": sec.get("status"),
            "volatileStatus": sec.get("volatileStatus"), "boosts": sec.get("boosts"),
            "self": sec.get("self")
        } for sec in secondaries],
        "ohko": bool(m.get("ohko")), "flags": [f for f in _PS_STATIC_FLAGS if (m.get("flags") or {}).get(f)],
        "thawsTarget": bool(m.get("thawsTarget")), "zMove": m.get("zMove"), "maxMove": m.get("maxMove")
    }


_MOVE_KEY_ORDER = (
    "slug", "display_name", "type_name", "category", "base_power", "accuracy", "pp", "priority", "target", "flags",
    "min_hits", "max_hits", "crit_rate_stage", "always_hits", "is_ohko", "ailment", "ailment_chance", "stat_changes",
    "stat_chance", "flinch_chance", "drain", "healing"
)


def build_missing_moves_from_showdown(showdown_dir: Path, existing: dict[str, dict]) -> dict[str, dict]:
    raw = _load_showdown_json(showdown_dir, "Moves")
    out: dict[str, dict] = {}
    for m in raw.values():
        if m.get("num", 0) <= 0 or m.get("isZ") or m.get("isMax") or m.get("isNonstandard"):
            continue
        slug = _slugify(m["name"].replace("'", ""))
        if slug in existing or slug in _PS_NAME_ALIASES or m["name"] in _PS_NAME_ALIASES.values():
            continue
        norm = _normalize_static_showdown_move(m)
        fields = _ps_fields(norm)
        fields["always_hits"] = fields["accuracy"] == "always"
        fields["accuracy"] = None if fields["always_hits"] else fields["accuracy"]
        entry = {k: v for k in _MOVE_KEY_ORDER if (v := {"slug": slug, "display_name": m["name"], **fields}.get(k, ...)) is not ...}
        gimmick = build_move_gimmick_data({"7": {m["name"]: norm}, "8": {m["name"]: norm}}).get(slug)
        if gimmick:
            entry["gimmick"] = gimmick
        out[slug] = entry
    return out


_MOVE_NUM_GEN_STARTS = ((827, 9), (743, 8), (622, 7), (560, 6), (468, 5), (355, 4), (252, 3), (166, 2), (1, 1))


def move_generation_from_num(num: int) -> int:
    return next(gen for start, gen in _MOVE_NUM_GEN_STARTS if num >= start)


def run_add_missing_moves_pass(showdown_dir: Path) -> None:
    existing = read_data_json(MOVES_PATH)
    added = build_missing_moves_from_showdown(showdown_dir, existing)
    print(f"[pokedex_builder] {len(added)} Showdown moves missing from moves.json")
    _write_json(MOVES_PATH, { **existing, **added })

    nums = { move_slug_from_name(m["name"]): m["num"] for m in _load_showdown_json(showdown_dir, "Moves").values() }
    availability_path = DATA_DIR / "generation_availability.json"
    availability = read_data_json(availability_path, { "species": {}, "moves": {}, "abilities": {} })
    dated = 0
    for slug in added:
        if slug not in availability["moves"] and slug in nums:
            availability["moves"][slug] = move_generation_from_num(nums[slug])
            dated += 1
    if dated:
        _write_json(availability_path, availability)


def merge_ability_descriptions(descriptions: dict[str, str], slugs: list[str] | None = None) -> dict[str, dict]:
    existing = read_data_json(ABILITIES_PATH)
    out = {}
    for slug in sorted(set(slugs or ()) | set(existing)):
        entry = dict(existing.get(slug, {}))
        if descriptions.get(slug):
            entry["description"] = descriptions[slug]
        out[slug] = entry
    return out


def build_learnsets_from_pokeapi_cache(cache_dir: Path, species_records: list[dict]) -> dict[str, dict]:
    raw = _load_cache_json(cache_dir, "pokedex_cache.json")
    valid_ids = {rec["id"] for rec in species_records}

    out: dict[str, dict] = {}
    for entry in raw:
        dex_id = entry["id"]
        if dex_id not in valid_ids:
            continue
        level_moves = [[lvl, mv] for lvl, mv in entry.get("level_moves", [])]
        level_slugs = {mv for _, mv in level_moves}
        egg_moves = sorted(set(entry.get("egg_moves", [])))
        moves_pool = set(entry.get("moves_pool", [])) - level_slugs - set(egg_moves)
        out[str(dex_id)] = {
            "level_moves": sorted(level_moves),
            "egg_moves": egg_moves,
            "tm_moves": sorted(moves_pool),
            "tutor_moves": []
        }
    reclassify_unobtainable_egg_moves(out, species_records)
    return out


def build_abilities_slugs_from_pokeapi_cache(species_records: list[dict]) -> list[str]:
    slugs: set[str] = set()
    for rec in species_records:
        for group in (rec["abilities"], *(f["abilities"] for f in rec["forms"]), *(f["abilities"] for f in rec["mega_forms"])):
            for a in group:
                slugs.add(a["name"])
    return sorted(slugs)


def run_pokeapi_cache_pass(cache_dir: Path) -> None:
    print(f"[pokedex_builder] PokeAPI cache pass, reading from {cache_dir}")

    species_records = build_pokedex_from_pokeapi_cache(cache_dir)
    print(f"[pokedex_builder]   {len(species_records)} species (#1-{NATIONAL_DEX_MAX})")

    evolutions = build_evolution_chains_from_pokeapi_cache(cache_dir, species_records)
    moves = merge_moves(build_moves_data_from_pokeapi_cache(cache_dir),
                        flavor=build_move_flavor_text_from_pokeapi_cache(cache_dir),
                        descs=_load_cache_json(cache_dir, "move_descs.json", required=False))
    print(f"[pokedex_builder]   {len(moves)} moves")
    learnsets = build_learnsets_from_pokeapi_cache(cache_dir, species_records)
    print(f"[pokedex_builder]   learnsets built for {len(learnsets)} species "
          f"({sum(1 for v in learnsets.values() if not v['egg_moves'])} with no egg moves recorded)")
    abilities = merge_ability_descriptions(
        _load_cache_json(cache_dir, "ability_cache.json", required=False) or {},
        build_abilities_slugs_from_pokeapi_cache(species_records))

    _write_json(DATA_DIR / "pokedex.json", species_records)
    _write_json(DATA_DIR / "evolution_chains.json", evolutions)
    _write_json(MOVES_PATH, moves)
    _write_json(DATA_DIR / "learnsets.json", learnsets)
    _write_json(ABILITIES_PATH, abilities)
    print("[pokedex_builder] PokeAPI cache pass complete.")
    return species_records


def run_generation_availability_pass(showdown_dir: Path, species_records: list[dict]) -> None:
    print(f"[pokedex_builder] Showdown availability pass, reading from {showdown_dir}")
    availability = build_generation_availability(showdown_dir, species_records)
    print(f"[pokedex_builder]   {len(availability['moves'])} moves, "
          f"{len(availability['abilities'])} abilities dated")
    _write_json(DATA_DIR / "generation_availability.json", availability)
    print("[pokedex_builder] Showdown availability pass complete.")


def run_showdown_pass(showdown_dir: Path) -> None:
    print(f"[pokedex_builder] Showdown pass, reading from {showdown_dir}")
    species_records, _ = build_pokedex_from_showdown(showdown_dir)
    print(f"[pokedex_builder]   {len(species_records)} species (#1-{NATIONAL_DEX_MAX})")

    availability = build_generation_availability(showdown_dir, species_records)
    print(f"[pokedex_builder]   {len(availability['moves'])} moves, "
          f"{len(availability['abilities'])} abilities dated")

    evolutions = build_evolution_chains(showdown_dir, species_records)
    items = build_items_from_showdown(showdown_dir)
    learnsets = build_learnsets_from_showdown(showdown_dir, species_records)
    print(f"[pokedex_builder]   learnsets built for {len(learnsets)} species "
          f"({sum(1 for v in learnsets.values() if not v['level_moves'])} with no gen<=6 level-up moves found)")

    abilities = build_abilities_from_showdown(showdown_dir)

    _write_json(DATA_DIR / "pokedex.json", species_records)
    _write_json(DATA_DIR / "generation_availability.json", availability)
    _write_json(DATA_DIR / "evolution_chains.json", evolutions)
    _write_json(ITEMS_PATH, items)
    _write_json(ABILITIES_PATH, abilities)
    _write_json(DATA_DIR / "learnsets.json", learnsets)
    print("[pokedex_builder] Showdown pass complete.")


POKEAPI_POKEMON_CSV = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon.csv"


def build_sprite_ids(species_records: list[dict], csv_text: str) -> dict[str, int]:
    pokeapi_ids = { row["identifier"]: int(row["id"]) for row in csv.DictReader(io.StringIO(csv_text)) }
    slugs = (form["slug"] for rec in species_records for form in (*rec["forms"], *rec["mega_forms"]))
    return { slug: pokeapi_ids[slug] for slug in slugs if slug in pokeapi_ids }


def run_sprite_ids_pass() -> None:
    species_records = json.loads((DATA_DIR / "pokedex.json").read_text(encoding="utf-8"))
    csv_text = urllib.request.urlopen(POKEAPI_POKEMON_CSV, timeout=30).read().decode("utf-8")
    sprite_ids = build_sprite_ids(species_records, csv_text)
    _write_json(DATA_DIR / "sprite_ids.json", sprite_ids)
    print(f"[pokedex_builder]   {len(sprite_ids)} form sprite ids")


def _write_json(path: Path, data: Any) -> None:
    write_data_json(path, data)
    print(f"[pokedex_builder]   wrote {path.relative_to(DATA_DIR.parent)} ({path.stat().st_size:,} bytes)")


POKEAPI_BASE = "https://pokeapi.co/api/v2"


async def _fetch_json(session, url: str) -> dict | None:

    for attempt in range(3):
        try:
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    return await resp.json()
        except Exception:
            pass
        await asyncio.sleep(1.5 * (attempt + 1))
    return None


async def enrich_species_from_pokeapi(species_records: list[dict]) -> None:
    async with ClientSession() as session:
        for i, rec in enumerate(species_records, 1):
            species = await _fetch_json(session, f"{POKEAPI_BASE}/pokemon-species/{rec['id']}")
            pokemon = await _fetch_json(session, f"{POKEAPI_BASE}/pokemon/{rec['id']}")
            if species:
                rec["catch_rate"] = species.get("capture_rate", rec["catch_rate"])
                rec["growth_rate"] = POKEAPI_GROWTH_RATES[species["growth_rate"]["name"]]
                rec["base_friendship"] = species.get("base_happiness", rec["base_friendship"])
                rec["hatch_counter"] = species.get("hatch_counter", rec["hatch_counter"])
                rec["genus"] = next(
                    (g["genus"] for g in species.get("genera", []) if g["language"]["name"] == "en"),
                    rec["genus"]
                )
                rec["flavor_text"] = _pick_flavor_text(species.get("flavor_text_entries", [])) or rec["flavor_text"]
                is_legendary = bool(species.get("is_legendary"))
                is_mythical = bool(species.get("is_mythical"))
                if is_mythical:
                    rec["rarity"] = "mythical"
                elif is_legendary:
                    rec["rarity"] = "legendary"
            if pokemon:
                rec["base_experience"] = pokemon.get("base_experience") or rec["base_experience"]
                rec["effort_yield"] = {
                    POKEAPI_STATS[s["stat"]["name"]]: s["effort"] for s in pokemon.get("stats", []) if s["effort"] > 0
                }
            rec["needs_pokeapi_enrichment"] = False
            if i % 25 == 0:
                print(f"[pokedex_builder]   species enrichment {i}/{len(species_records)}")


def _pick_flavor_text(entries: list[dict]) -> str | None:
    for e in entries:
        if e["language"]["name"] == "en":
            return e["flavor_text"].replace("\n", " ").replace("\x0c", " ")
    return None


_POKEAPI_AILMENT_MAP = {
    "burn": "burn", "paralysis": "paralysis", "sleep": "sleep",
    "freeze": "freeze", "poison": "poison", "badly-poisoned": "bad_poison",
    "confusion": "confusion"
}


def move_dict_from_pokeapi(data: dict) -> dict:
    ailment_raw = ((data.get("meta") or {}).get("ailment") or {}).get("name", "none")
    return {
        "name": data["name"],
        "display_name": next((n["name"] for n in data.get("names", []) if n["language"]["name"] == "en"), None),
        "generation": (data.get("generation") or {}).get("name", "generation-i"),
        "description": _pick_move_flavor_text(data.get("flavor_text_entries", [])),
        "type": data["type"]["name"].title(),
        "power": data.get("power"),
        "accuracy": data.get("accuracy"),
        "pp": data.get("pp", 5),
        "category": data["damage_class"]["name"],
        "priority": data.get("priority", 0),
        "ailment": _POKEAPI_AILMENT_MAP.get(ailment_raw),
        "ailment_chance": (data.get("meta") or {}).get("ailment_chance", 0),
        "drain": (data.get("meta") or {}).get("drain", 0),
        "healing": (data.get("meta") or {}).get("healing", 0),
        "flinch_chance": (data.get("meta") or {}).get("flinch_chance", 0),
        "crit_rate": (data.get("meta") or {}).get("crit_rate", 0),
        "min_hits": (data.get("meta") or {}).get("min_hits") or 1,
        "max_hits": (data.get("meta") or {}).get("max_hits") or 1,
        "stat_changes": [
            { "stat": POKEAPI_STAGES[sc["stat"]["name"]], "change": sc["change"] } for sc in data.get("stat_changes", [])
        ],
        "stat_chance": (data.get("meta") or {}).get("stat_chance", 0),
        "always_hits": data["accuracy"] is None,
        "is_ohko": ((data.get("meta") or {}).get("category") or {}).get("name") == "ohko",
        "target": data["target"]["name"],
        **{ key: any(f["name"] == flag for f in data.get("flags", []))
           for key, flag in (
            ("recharge", "recharge"), ("makes_contact", "contact"), ("powder", "powder"),
            ("punch", "punch"), ("bite", "bite"), ("bullet", "bullet"), ("sound", "sound"),
            ("pulse", "pulse"), ("dance", "dance")
           )
        }
    }


async def _fetch_move_from_api(session, move_name: str) -> dict:
    data = await _fetch_json(session, f"{POKEAPI_BASE}/move/{move_name}")
    if not data:
        return {"name": move_name}
    return move_dict_from_pokeapi(data)


def _pick_move_flavor_text(entries: list[dict]) -> str | None:
    for e in entries:
        if e["language"]["name"] == "en":
            return e["flavor_text"].replace("\n", " ").replace("\x0c", " ")
    return None


async def fetch_all_moves(move_names: set[str]) -> tuple[dict[str, dict], dict[str, str]]:
    specs: dict[str, dict] = {}
    flavor: dict[str, str] = {}
    async with ClientSession() as session:
        for i, name in enumerate(sorted(move_names), 1):
            raw = await _fetch_move_from_api(session, name)
            specs[name] = MoveSpec.from_pokeapi_response(raw).to_dict()
            if raw.get("description"):
                flavor[name] = raw["description"]
            if i % 50 == 0:
                print(f"[pokedex_builder]   moves {i}/{len(move_names)}")
    return specs, flavor


async def fetch_all_ability_flavor_text(ability_slugs: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    async with ClientSession() as session:
        for i, slug in enumerate(ability_slugs, 1):
            data = await _fetch_json(session, f"{POKEAPI_BASE}/ability/{slug}")
            if data:
                text = next(
                    (e.get("short_effect") or e.get("effect") for e in data.get("effect_entries", [])
                     if e["language"]["name"] == "en"),
                    None
                )
                if not text:
                    text = next(
                        (e["flavor_text"].replace("\n", " ") for e in data.get("flavor_text_entries", [])
                         if e["language"]["name"] == "en"),
                        None
                    )
                if text:
                    out[slug] = text.strip()
            if i % 50 == 0:
                print(f"[pokedex_builder]   abilities {i}/{len(ability_slugs)}")
    return out


async def fetch_all_move_flavor_text(move_names: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    async with ClientSession() as session:
        for name in sorted(move_names):
            raw = await _fetch_move_from_api(session, name)
            if raw.get("description"):
                out[name] = raw["description"]
    return out


async def run_pokeapi_pass() -> None:
    pokedex_path = DATA_DIR / "pokedex.json"
    if not pokedex_path.exists():
        print("[pokedex_builder] No data/pokedex.json yet — run the Showdown pass first.")
        return

    with pokedex_path.open(encoding="utf-8") as fh:
        species_records = load(fh)

    print(f"[pokedex_builder] PokeAPI pass: enriching {len(species_records)} species...")
    await enrich_species_from_pokeapi(species_records)
    _write_json(pokedex_path, species_records)

    move_names: set[str] = set()
    for rec in species_records:
        for _, name in (rec.get("level_moves") or []):
            move_names.add(name)
    if not move_names:
        move_names = set(read_data_json(MOVES_PATH))

    if move_names:
        print(f"[pokedex_builder] Fetching {len(move_names)} moves from PokeAPI...")
        specs, flavor = await fetch_all_moves(move_names)
        _write_json(MOVES_PATH, merge_moves(specs, flavor=flavor))

    ability_slugs = sorted(read_data_json(ABILITIES_PATH))
    if ability_slugs:
        print(f"[pokedex_builder] Fetching flavor text for {len(ability_slugs)} abilities...")
        ability_flavor = await fetch_all_ability_flavor_text(ability_slugs)
        _write_json(ABILITIES_PATH, merge_ability_descriptions(ability_flavor))

    print("[pokedex_builder] PokeAPI pass complete.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pokeapi-cache", type=Path, default=None,
                         help="Directory containing the original bot's pokedex_cache.json / "
                              "moves_cache.json / evolution_cache.json (and optionally move_descs.json / "
                              "ability_cache.json). Legacy Gen 1-6 build inputs.")
    parser.add_argument("--showdown-json", type=Path, default=None,
                         help="Directory of JSON produced by tools/showdown_extract.js. Only "
                              "needed for generation_availability.json (cross-gen data) if "
                              "--pokeapi-cache is also given; a full standalone pass otherwise.")
    parser.add_argument("--showdown-gens", type=Path, default=None, metavar="SHOWDOWN_CHECKOUT",
                        help="A *built* Pokemon Showdown checkout (run `node build` in it). Rebuilds every move's "
                             "flags and its per-generation differences (gens 1-9) in data/moves.json from Showdown's "
                             "generation mods. Needs node.")
    parser.add_argument("--add-missing-moves", action="store_true",
                        help="With --showdown-json: add every standard Showdown move that data/moves.json lacks "
                             "(later-generation moves) to moves.json. Existing entries are left untouched.")
    parser.add_argument("--sprite-ids", action="store_true",
                         help="Fetch PokeAPI's pokemon.csv and write data/sprite_ids.json (form slug -> sprite id). "
                              "Run after the pokedex.json pass.")
    parser.add_argument("--pokeapi", action="store_true",
                         help="Run the online PokeAPI enrichment pass (needs network + aiohttp) "
                              "to refresh the caches --pokeapi-cache reads, for a future run.")
    args = parser.parse_args(argv)

    if not (args.showdown_json or args.pokeapi or args.pokeapi_cache or args.sprite_ids or args.showdown_gens):
        parser.error("Nothing to do — pass --pokeapi-cache <dir>, --showdown-json <dir>, --sprite-ids and/or --pokeapi")

    if args.add_missing_moves:
        if not args.showdown_json:
            parser.error("--add-missing-moves needs --showdown-json <dir>")
        run_add_missing_moves_pass(args.showdown_json)
        if not (args.pokeapi_cache or args.pokeapi or args.sprite_ids or args.showdown_gens):
            return 0
        args.showdown_json = None if not args.pokeapi_cache else args.showdown_json

    cache_species_records = None
    if args.pokeapi_cache:
        cache_species_records = run_pokeapi_cache_pass(args.pokeapi_cache)
    if args.showdown_json and cache_species_records is not None:
        run_generation_availability_pass(args.showdown_json, cache_species_records)
    elif args.showdown_json:
        run_showdown_pass(args.showdown_json)
    if args.sprite_ids:
        run_sprite_ids_pass()
    if args.showdown_gens:
        print("[pokedex_builder] Rebuilding move flags and per-generation data from Showdown...")
        _write_json(MOVES_PATH, apply_showdown_move_generations(args.showdown_gens))
    if args.pokeapi:
        asyncio.run(run_pokeapi_pass())
    return 0


if __name__ == "__main__":
    sys.exit(main())
