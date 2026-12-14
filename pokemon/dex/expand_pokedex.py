"""
    python -m pokemon.dex.expand_pokedex
    python -m pokemon.dex.expand_pokedex --dry-run
    python -m pokemon.dex.expand_pokedex --refresh-all
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from config import DATA_DIR

from pokemon.battle.move_spec import MoveSpec
from pokemon.dex import pokedex_builder as pb
from pokemon.dex.gamedata import read_data_json, write_data_json
from pokemon.dex.learnsets_repo import reclassify_unobtainable_egg_moves

DEFAULT_BASE_URL = "https://pokeapi.co/api/v2"
DEFAULT_MAX_ID = 1025
USER_AGENT = "contore-pokedex-expander/1.0"

STATS = ("hp", "attack", "defense", "special-attack", "special-defense", "speed")
GENERATIONS = pb._GENERATION_NAME_TO_NUM

VERSION_GROUP_PRIORITY = (
    "scarlet-violet", "the-indigo-disk", "the-teal-mask", "sword-shield", "the-crown-tundra", "the-isle-of-armor",
    "ultra-sun-ultra-moon", "sun-moon", "omega-ruby-alpha-sapphire", "x-y", "black-2-white-2", "black-white",
    "heartgold-soulsilver", "platinum", "diamond-pearl", "firered-leafgreen", "emerald", "ruby-sapphire",
    "crystal", "gold-silver", "yellow", "red-blue", "colosseum", "xd", "lets-go-pikachu-lets-go-eevee",
    "brilliant-diamond-shining-pearl", "legends-arceus",
)

SKIPPED_FORM_MARKERS = ("-totem", "-cap", "-starter", "-partner", "-eternamax", "-gigantamax-", "-rock-star", "-belle", "-pop-star", "-phd", "-libre", "-cosplay", "-world")
ABILITY_GEN_FALLBACK = 9


class Fetcher:
    def __init__(self, base_url: str, cache_dir: Path, *, offline: bool = False, workers: int = 8):
        self.base_url = base_url.rstrip("/")
        self.cache_dir = cache_dir
        self.offline = offline
        self.workers = workers
        self.requests_made = 0
        self.cache_hits = 0
        cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, path: str) -> Path:
        return self.cache_dir / (re.sub(r"[^A-Za-z0-9._-]+", "_", path.strip("/")) + ".json")

    def get(self, path: str) -> Any | None:
        cache = self._cache_path(path)
        if cache.exists():
            self.cache_hits += 1
            return json.loads(cache.read_text(encoding="utf-8"))
        if self.offline:
            return None

        url = f"{self.base_url}/{path.strip('/')}"
        last_error: Exception | None = None
        for attempt in range(6):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.requests_made += 1
                tmp = cache.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cache)
                return data
            except urllib.error.HTTPError as ex:
                if ex.code == 404:
                    return None
                last_error = ex
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ConnectionError) as ex:
                last_error = ex
            time.sleep(min(30.0, 1.5 * 2 ** attempt))
        raise RuntimeError(f"Giving up on {url}: {last_error}")

    def map(self, paths: list[str], progress_label: str = "") -> dict[str, Any | None]:
        out: dict[str, Any | None] = {}
        done = 0
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for path, data in zip(paths, pool.map(self.get, paths)):
                out[path] = data
                done += 1
                if progress_label and (done % 100 == 0 or done == len(paths)):
                    print(f"[expand_pokedex]   {progress_label}: {done}/{len(paths)}", flush=True)
        return out


def _id_from_url(url: str) -> int:
    return int(url.rstrip("/").rsplit("/", 1)[-1])


def _en(entries: list[dict], key: str, lang_key: str = "language") -> str | None:
    return next((e[key] for e in entries if (e.get(lang_key) or {}).get("name") == "en"), None)


def _clean(text: str | None) -> str | None:
    return text.replace("\n", " ").replace("\x0c", " ").replace("­", "") if text else text


def _title(slug: str) -> str:
    return slug.replace("-", " ").title()


def _latest_flavor_text(entries: list[dict]) -> str | None:
    english = [e["flavor_text"] for e in entries if e["language"]["name"] == "en"]
    return _clean(english[-1]) if english else None


def _types(pokemon: dict) -> list[str]:
    return [t["type"]["name"].title() for t in sorted(pokemon["types"], key=lambda t: t["slot"])]


def _stats(pokemon: dict) -> dict[str, int]:
    by_name = {s["stat"]["name"]: s["base_stat"] for s in pokemon["stats"]}
    return {k: by_name.get(k, 0) for k in STATS}


def _abilities(pokemon: dict) -> list[dict]:
    ordered = sorted(pokemon["abilities"], key=lambda a: (a["is_hidden"], a["slot"]))
    seen: set[str] = set()
    out = []
    for a in ordered:
        name = a["ability"]["name"]
        if name not in seen:
            seen.add(name)
            out.append({"name": name, "is_hidden": bool(a["is_hidden"])})
    return out


def _form_record(slug: str, pokemon: dict, *, is_mega: bool, battle_only: bool, species_name: str) -> dict:
    suffix = slug.split("-", 1)[1] if "-" in slug else ""
    return {
        "slug": slug,
        "name": f"{species_name} {_title(suffix)}".strip() if suffix else species_name,
        "types": _types(pokemon),
        "base_stats": _stats(pokemon),
        "abilities": _abilities(pokemon),
        "is_mega": is_mega,
        "is_battle_only": battle_only
    }


class Expander:
    def __init__(self, fetcher: Fetcher, data_dir: Path, *, max_id: int, refresh_all: bool, fetch_moves: bool):
        self.f = fetcher
        self.data_dir = data_dir
        self.max_id = max_id
        self.refresh_all = refresh_all
        self.fetch_moves = fetch_moves
        self.notes: list[str] = []
        self.pokedex: list[dict] = json.loads((data_dir / "pokedex.json").read_text(encoding="utf-8"))
        self.by_id = {r["id"]: r for r in self.pokedex}
        self.touched: set[int] = set()
        self.new_ids: set[int] = set()
        self.species_json: dict[int, dict] = {}
        self.pokemon_json: dict[str, dict] = {}
        self.sprite_ids: dict[str, int] = {}
        self.forms_added = 0

    def note(self, text: str) -> None:
        self.notes.append(text)

    def fetch_species(self) -> None:
        ids = list(range(1, self.max_id + 1))
        paths = [f"pokemon-species/{i}" for i in ids]
        print(f"[expand_pokedex] Fetching {len(paths)} species...")
        absent: list[int] = []
        for i, data in zip(ids, self.f.map(paths, "species").values()):
            if data is None:
                absent.append(i)
                continue
            self.species_json[i] = data
        if absent:
            self.note(f"{len(absent)} species not found on PokeAPI (skipped): "
                      + ", ".join(f"#{i}" for i in absent[:40]) + (" ..." if len(absent) > 40 else ""))

        wanted = sorted({v["pokemon"]["name"] for s in self.species_json.values() for v in s["varieties"]})
        print(f"[expand_pokedex] Fetching {len(wanted)} Pokémon varieties...")
        got = self.f.map([f"pokemon/{n}" for n in wanted], "pokemon")
        self.pokemon_json = {path.split("/", 1)[1]: d for path, d in got.items() if d}

    def _form_flags(self, pokemon_name: str) -> tuple[bool, bool]:
        pokemon = self.pokemon_json[pokemon_name]
        form_ref = (pokemon.get("forms") or [{}])[0].get("name")
        data = self.f.get(f"pokemon-form/{form_ref}") if form_ref else None
        if not data:
            return "-mega" in pokemon_name, False
        return bool(data.get("is_mega")), bool(data.get("is_battle_only"))

    def _skip_form(self, slug: str) -> bool:
        return any(marker in slug for marker in SKIPPED_FORM_MARKERS)

    def build_species(self) -> None:
        for dex_id in sorted(self.species_json):
            sp = self.species_json[dex_id]
            is_new = dex_id not in self.by_id
            if not (is_new or self.refresh_all):
                self._merge_forms(self.by_id[dex_id], sp)
                continue
            default = next((v for v in sp["varieties"] if v["is_default"]), sp["varieties"][0])
            pokemon = self.pokemon_json.get(default["pokemon"]["name"])
            if pokemon is None:
                self.note(f"#{dex_id} {sp['name']}: default variety missing, skipped")
                continue
            old = self.by_id.get(dex_id, {})
            name = _en(sp["names"], "name") or _title(sp["name"])
            record = {
                "id": dex_id,
                "name": name,
                "types": _types(pokemon),
                "base_stats": _stats(pokemon),
                "abilities": _abilities(pokemon),
                "generation_introduced": GENERATIONS.get(sp["generation"]["name"], pb.species_gen_from_dex_number(dex_id)),
                "rarity": old.get("rarity", "common"),
                "catch_rate": sp.get("capture_rate", 45),
                "growth_rate": (sp.get("growth_rate") or {}).get("name", "medium"),
                "base_friendship": sp.get("base_happiness") if sp.get("base_happiness") is not None else 70,
                "hatch_counter": sp.get("hatch_counter") or 20,
                "gender_rate": sp.get("gender_rate", -1),
                "egg_groups": [g["name"] for g in sp.get("egg_groups", [])],
                "height_m": (pokemon.get("height") or 0) / 10,
                "weight_kg": (pokemon.get("weight") or 0) / 10,
                "effort_yield": {s["stat"]["name"]: s["effort"] for s in pokemon["stats"] if s["effort"] > 0},
                "base_experience": pokemon.get("base_experience") or 64,
                "genus": _en(sp.get("genera", []), "genus") or "",
                "flavor_text": _latest_flavor_text(sp.get("flavor_text_entries", [])) or old.get("flavor_text"),
                "forms": old.get("forms", []) if not is_new else [],
                "mega_forms": old.get("mega_forms", []) if not is_new else [],
                "prevo": old.get("prevo"),
                "evolves_to": old.get("evolves_to", []),
                "needs_pokeapi_enrichment": False,
                "_legendary": bool(sp.get("is_legendary")), "_mythical": bool(sp.get("is_mythical"))
            }
            self.by_id[dex_id] = record
            self.touched.add(dex_id)
            if is_new:
                self.new_ids.add(dex_id)
            self.sprite_ids.setdefault(default["pokemon"]["name"], pokemon["id"])
            self._merge_forms(record, sp, replace=self.refresh_all and not is_new)

    def _merge_forms(self, record: dict, sp: dict, *, replace: bool = False) -> None:
        species_name = record["name"]
        have = {f["slug"] for f in (*record["forms"], *record["mega_forms"])}
        added_forms: list[dict] = []
        added_megas: list[dict] = []
        for variety in sp["varieties"]:
            if variety["is_default"]:
                continue
            slug = variety["pokemon"]["name"]
            pokemon = self.pokemon_json.get(slug)
            if pokemon is None:
                self.note(f"{slug}: variety missing from PokeAPI, skipped")
                continue
            self.sprite_ids[slug] = pokemon["id"]
            if self._skip_form(slug):
                continue
            if slug in have and not replace:
                continue
            is_mega, battle_only = self._form_flags(slug)
            if "-gmax" in slug:
                battle_only = True
            rec = _form_record(slug, pokemon, is_mega=is_mega, battle_only=battle_only, species_name=species_name)
            (added_megas if is_mega else added_forms).append(rec)
        if replace:
            record["forms"], record["mega_forms"] = added_forms, added_megas
        else:
            record["forms"] = [*record["forms"], *added_forms]
            record["mega_forms"] = [*record["mega_forms"], *added_megas]
        self.forms_added += len(added_forms) + len(added_megas)
        if added_forms or added_megas:
            self.touched.add(record["id"])

    def build_evolutions(self) -> dict[str, list[dict]]:
        chain_ids = sorted({_id_from_url(s["evolution_chain"]["url"]) for s in self.species_json.values() if s.get("evolution_chain")})
        print(f"[expand_pokedex] Fetching {len(chain_ids)} evolution chains...")
        chains = self.f.map([f"evolution-chain/{c}" for c in chain_ids], "chains")
        names = {i: r["name"] for i, r in self.by_id.items()}

        def details_to_edge(d: dict, from_id: int, to_id: int) -> dict:
            edge = dict(pb._EVOLUTION_CONDITION_DEFAULTS)
            trigger = (d.get("trigger") or {}).get("name", "level-up")
            edge.update({
                "min_level": d.get("min_level"),
                "min_happiness": d.get("min_happiness"),
                "time_of_day": d.get("time_of_day") or None,
                "item": (d.get("item") or {}).get("name"),
                "held_item": (d.get("held_item") or {}).get("name"),
                "known_move": (d.get("known_move") or {}).get("name"),
                "known_move_type": (d.get("known_move_type") or {}).get("name"),
                "gender": d.get("gender"),
                "needs_rain": bool(d.get("needs_overworld_rain")),
                "relative_physical_stats": d.get("relative_physical_stats"),
                "party_species": _id_from_url((d.get("party_species") or {}).get("url", "0")) or None
                if d.get("party_species") else None,
                "party_type": (d.get("party_type") or {}).get("name"),
                "trade_species": _id_from_url(d["trade_species"]["url"]) if d.get("trade_species") else None,
                "location": (d.get("location") or {}).get("name"),
                "min_beauty": d.get("min_beauty"),
                "turn_upside_down": bool(d.get("turn_upside_down")),
                "to_id": to_id,
                "to_name": names.get(to_id, _title(str(to_id))),
                "trigger": trigger
            })
            if d.get("min_affection") and not edge["min_happiness"]:
                edge["min_happiness"] = 160
            for extra in ("min_move_count", "min_steps", "min_damage_taken", "region"):
                if d.get(extra):
                    edge[extra] = d[extra]
            unsupported = {
                "take-damage": "min_damage_taken", "recoil-damage": "min_damage_taken",
                "three-critical-hits": "min_move_count", "spin": "min_move_count",
                "tower-of-darkness": "min_move_count", "tower-of-waters": "min_move_count",
                "agile-style-move": "min_move_count", "strong-style-move": "min_move_count",
                "other": "min_move_count"
            }
            if trigger in unsupported and not edge[unsupported[trigger]]:
                edge[unsupported[trigger]] = 1
            override = pb._EVOLUTION_OVERRIDES.get((from_id, to_id, trigger))
            if override:
                edge.update(override)
            return edge

        raw: dict[str, list[dict]] = {}

        def walk(node: dict) -> None:
            from_id = _id_from_url(node["species"]["url"])
            for child in node.get("evolves_to", []):
                to_id = _id_from_url(child["species"]["url"])
                if from_id <= self.max_id and to_id <= self.max_id:
                    for d in child.get("evolution_details") or [{}]:
                        raw.setdefault(str(from_id), []).append(details_to_edge(d, from_id, to_id))
                walk(child)

        for data in chains.values():
            if data:
                walk(data["chain"])

        species_by_id = {i: r for i, r in self.by_id.items()}
        out: dict[str, list[dict]] = {}
        for from_id, edges in raw.items():
            finalized = pb._finalize_evolution_bucket(edges, species_by_id)
            for before, after in zip(edges, finalized):
                if before.get("trigger") != after.get("trigger") or before.get("min_level") != after.get("min_level"):
                    self.note(f"evolution {from_id} -> {after['to_id']} ({after['to_name']}) uses a mechanic the bot "
                              f"can't perform; it now evolves at level {after['min_level']}")
            out[from_id] = finalized
        return out

    def merge_evolutions(self, new_chains: dict[str, list[dict]]) -> dict[str, list[dict]]:
        path = self.data_dir / "evolution_chains.json"
        existing: dict[str, list[dict]] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        merged = dict(existing)
        for from_id, edges in new_chains.items():
            if self.refresh_all or from_id not in existing:
                merged[from_id] = edges
                continue
            have = {e["to_id"] for e in existing[from_id]}
            fresh = [e for e in edges if e["to_id"] not in have]
            if fresh:
                merged[from_id] = [*existing[from_id], *fresh]
        for from_id, edges in merged.items():
            record = self.by_id.get(int(from_id))
            if record is None:
                continue
            linked = {e["to_id"] for e in record["evolves_to"]}
            for edge in edges:
                if edge["to_id"] not in linked:
                    record["evolves_to"].append({"to_id": edge["to_id"], "to_name": edge["to_name"]})
                    linked.add(edge["to_id"])
                    self.touched.add(record["id"])
                target = self.by_id.get(edge["to_id"])
                if target is not None and target.get("prevo") is None:
                    target["prevo"] = int(from_id)
                    self.touched.add(target["id"])
        return dict(sorted(merged.items(), key=lambda kv: int(kv[0])))

    def build_learnsets(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for dex_id in sorted(self.new_ids | (set(self.species_json) if self.refresh_all else set())):
            sp = self.species_json.get(dex_id)
            default = next((v for v in sp["varieties"] if v["is_default"]), sp["varieties"][0]) if sp else None
            pokemon = self.pokemon_json.get(default["pokemon"]["name"]) if default else None
            if pokemon is None:
                continue

            by_group: dict[str, list[tuple[int, str]]] = {}
            egg: set[str] = set()
            pool: set[str] = set()
            for entry in pokemon.get("moves", []):
                move = entry["move"]["name"]
                pool.add(move)
                for d in entry["version_group_details"]:
                    method, group = d["move_learn_method"]["name"], d["version_group"]["name"]
                    if method == "level-up":
                        by_group.setdefault(group, []).append((d["level_learned_at"], move))
                    elif method == "egg":
                        egg.add(move)
            chosen = next((g for g in VERSION_GROUP_PRIORITY if g in by_group), None)
            level_moves = sorted(set(by_group.get(chosen, ())), key=lambda lm: (lm[0], lm[1]))
            level_slugs = {m for _, m in level_moves}
            out[str(dex_id)] = {
                "level_moves": [[lvl, m] for lvl, m in level_moves],
                "egg_moves": sorted(egg),
                "tm_moves": sorted(pool - level_slugs - egg),
                "tutor_moves": []
            }
            if not level_moves:
                self.note(f"#{dex_id} {self.by_id[dex_id]['name']}: no level-up moves found in any game")
        return out

    def finish_new_species(self) -> None:
        fresh = [self.by_id[i] for i in sorted(self.new_ids | (set(self.touched) if self.refresh_all else set()))
                 if i in self.by_id and i in self.new_ids]
        pb.assign_rarity_tiers(fresh)
        for rec in self.by_id.values():
            legendary, mythical = rec.pop("_legendary", None), rec.pop("_mythical", None)
            if rec["id"] in self.new_ids or self.refresh_all:
                if mythical:
                    rec["rarity"] = "mythical"
                elif legendary:
                    rec["rarity"] = "legendary"

    def sorted_pokedex(self) -> list[dict]:
        return [self.by_id[i] for i in sorted(self.by_id)]


def merge_moves(f: Fetcher, learnsets: dict[str, dict], notes: list[str], moves_path: Path, *, refresh: bool) -> tuple[dict[str, dict], list[str]]:
    existing = read_data_json(moves_path)
    referenced = {m for entry in learnsets.values()
                  for m in (*[m for _, m in entry["level_moves"]], *entry["egg_moves"], *entry["tm_moves"])}
    missing = sorted(referenced if refresh else referenced - set(existing))
    if not missing:
        return existing, []
    print(f"[expand_pokedex] Fetching {len(missing)} moves missing from moves.json...")
    fetched = f.map([f"move/{m}" for m in missing], "moves")
    specs: dict[str, dict] = {}
    flavor: dict[str, str] = {}
    for path, data in fetched.items():
        slug = path.split("/", 1)[1]
        if not data:
            notes.append(f"move {slug}: not found on PokeAPI")
            continue
        raw = pb.move_dict_from_pokeapi(data)
        raw["display_name"] = raw["display_name"] or _title(slug)
        spec = MoveSpec.from_pokeapi_response(raw).to_dict()
        specs[slug] = spec
        if raw.get("description"):
            flavor[slug] = raw["description"]

    added: list[str] = []
    out = dict(existing)
    for slug, spec in specs.items():
        if slug in existing and not refresh:
            continue
        entry = dict(spec)
        if flavor.get(slug):
            entry["text"] = {**existing.get(slug, {}).get("text", {}), "flavor": flavor[slug]}
        for keep in ("gimmick", "gens"):
            if existing.get(slug, {}).get(keep):
                entry[keep] = existing[slug][keep]
        out[slug] = entry
        added.append(slug)
    return out, added


def merge_abilities(f: Fetcher, records: list[dict], notes: list[str], abilities_path: Path) -> tuple[dict[str, dict], dict[str, int]]:
    slugs = {a["name"] for r in records for group in (r["abilities"], *(x["abilities"] for x in r["forms"]), *(x["abilities"] for x in r["mega_forms"])) for a in group}
    existing = read_data_json(abilities_path)
    new = sorted(slugs - set(existing))
    generations: dict[str, int] = {}
    descriptions: dict[str, str] = {}
    if new:
        print(f"[expand_pokedex] Fetching {len(new)} new abilities...")
        for path, data in f.map([f"ability/{a}" for a in new], "abilities").items():
            slug = path.split("/", 1)[1]
            if not data:
                notes.append(f"ability {slug}: not found on PokeAPI")
                continue
            generations[slug] = GENERATIONS.get((data.get("generation") or {}).get("name", ""), ABILITY_GEN_FALLBACK)
            text = next((e.get("short_effect") or e.get("effect") for e in data.get("effect_entries", [])
                         if e["language"]["name"] == "en"), None) \
                or _clean(_en(data.get("flavor_text_entries", []), "flavor_text"))
            if text:
                descriptions[slug] = _clean(text).strip()
    out = dict(existing)
    for slug in new:
        out.setdefault(slug, {})
        if descriptions.get(slug):
            out[slug]["description"] = descriptions[slug]
    return dict(sorted(out.items())), generations


def run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    fetcher = Fetcher(args.base_url, Path(args.cache_dir), offline=args.offline, workers=args.workers)
    ex = Expander(fetcher, data_dir, max_id=args.max_id, refresh_all=args.refresh_all, fetch_moves=not args.no_moves)
    before = len(ex.pokedex)

    ex.fetch_species()
    ex.build_species()
    chains = ex.merge_evolutions(ex.build_evolutions())
    ex.finish_new_species()
    learnsets_new = ex.build_learnsets()

    learnsets_path = data_dir / "learnsets.json"
    learnsets = json.loads(learnsets_path.read_text(encoding="utf-8")) if learnsets_path.exists() else {}
    learnsets.update(learnsets_new)
    pokedex = ex.sorted_pokedex()
    reclassify_unobtainable_egg_moves(learnsets, pokedex)

    moves, added_moves = ({}, [])
    if not args.no_moves:
        moves, added_moves = merge_moves(fetcher, learnsets_new, ex.notes, data_dir / "moves.json", refresh=args.refresh_all)
    changed_records = [ex.by_id[i] for i in sorted(ex.touched) if i in ex.by_id]
    abilities, ability_gens = merge_abilities(fetcher, changed_records or pokedex, ex.notes, data_dir / "abilities.json")

    availability_path = data_dir / "generation_availability.json"
    availability = json.loads(availability_path.read_text(encoding="utf-8")) if availability_path.exists() \
        else {"species": {}, "moves": {}, "abilities": {}}
    for rec in pokedex:
        availability["species"].setdefault(str(rec["id"]), rec["generation_introduced"])
    for slug, gen in ability_gens.items():
        availability["abilities"].setdefault(slug, gen)
    for slug in added_moves:
        availability["moves"].setdefault(slug.replace("-", ""), GENERATIONS.get(
            ((fetcher.get(f"move/{slug}") or {}).get("generation") or {}).get("name", ""), 9))

    sprite_ids = {slug: pid for slug, pid in ex.sprite_ids.items()
                  if any(f["slug"] == slug for r in pokedex for f in (*r["forms"], *r["mega_forms"]))}
    sprite_path = data_dir / "sprite_ids.json"
    previous_sprites = json.loads(sprite_path.read_text(encoding="utf-8")) if sprite_path.exists() else {}
    sprite_ids = {**previous_sprites, **sprite_ids}

    print()
    print(f"[expand_pokedex] species: {before} -> {len(pokedex)} ({len(ex.new_ids)} new), "
          f"{len(ex.touched - ex.new_ids)} existing species gained forms or evolutions")
    print(f"[expand_pokedex] forms added: {ex.forms_added}")
    print(f"[expand_pokedex] learnsets built: {len(learnsets_new)}; moves added: {len(added_moves)}; "
          f"abilities added: {len(ability_gens)}; requests: {fetcher.requests_made}, cache hits: {fetcher.cache_hits}")

    if args.dry_run:
        print("[expand_pokedex] --dry-run: nothing written.")
    else:
        write_data_json(data_dir / "pokedex.json", pokedex)
        write_data_json(data_dir / "evolution_chains.json", chains)
        write_data_json(learnsets_path, learnsets)
        if not args.no_moves:
            write_data_json(data_dir / "moves.json", moves)
        write_data_json(data_dir / "abilities.json", abilities)
        write_data_json(availability_path, availability)
        write_data_json(sprite_path, sprite_ids)
        print(f"[expand_pokedex] wrote pokedex, evolution_chains, learnsets, moves, abilities, "
              f"generation_availability and sprite_ids to {data_dir}")
        print("[expand_pokedex] Restart the bot to load the new data.")
    if ex.notes:
        print(f"\n[expand_pokedex] {len(ex.notes)} thing(s) worth a look:")
        for n in ex.notes[:200]:
            print(f"  - {n}")
        if len(ex.notes) > 200:
            print(f"  ... and {len(ex.notes) - 200} more")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--max-id", type=int, default=DEFAULT_MAX_ID, help="Highest national dex number to include (default 1025).")
    p.add_argument("--cache-dir", default=".pokeapi_cache", help="Where fetched PokeAPI responses are cached (default ./.pokeapi_cache).")
    p.add_argument("--data-dir", default=str(DATA_DIR), help="The data directory to read and merge into (default: the project's).")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help="PokeAPI root URL (change it only to use a mirror).")
    p.add_argument("--workers", type=int, default=8, help="Parallel requests (default 8; PokeAPI asks for politeness).")
    p.add_argument("--refresh-all", action="store_true",
                   help="Rebuild species, forms, evolutions and learnsets for every species, not just the missing ones.")
    p.add_argument("--no-moves", action="store_true", help="Don't fetch moves/abilities that are missing from moves.json.")
    p.add_argument("--offline", action="store_true", help="Use only what is already in the cache (no network).")
    p.add_argument("--dry-run", action="store_true", help="Do everything except write the data files.")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
