from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import datetime
from json import JSONDecodeError, loads
from typing import Any

from discord import AllowedMentions, Embed, Interaction, SelectOption
from discord.ui import Select, View

from core import i18n

from pokemon.commands import repository, spawning
from pokemon.commands.display import species_emoji
from pokemon.commands.dex_search import resolve_species
from pokemon.commands.move_lookup import _resolve_move_slug
from pokemon.commands.moveset import MoveSlot, move_pp
from pokemon.commands.transfer import auto_add_to_team
from pokemon.dex.items_repo import ALL_CATALOG_TABLES
from pokemon.dex.natures import NATURES
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.stat_keys import STAT_KEYS

log = logging.getLogger(__name__)

OUTCOMES = ("win", "loss", "any")
RECIPIENTS = ("each", "first")
SCOPES = ("boss", "trainer")
REWARD_TYPES = ("money", "item", "boss_pokemon", "pokemon", "message")
POKEMON_MODES = ("choose", "random", "all")
OPS = { "==", "!=", "<", "<=", ">", ">=", "in", "not_in", "contains", "not_contains" }

FACTS: dict[str, tuple[str, str]] = {
    "outcome":          ("str",  "\"win\" or \"loss\" for the challengers"),
    "turns":            ("int",  "how many turns the battle lasted"),
    "format":           ("str",  "\"singles\", \"doubles\" or \"doubles 2v2\""),
    "challenger_count": ("int",  "how many trainers challenged the boss together"),
    "team_size":        ("int",  "how many Pokémon the challengers brought"),
    "fainted":          ("int",  "how many of the challengers' Pokémon fainted"),
    "survivors":        ("int",  "how many of the challengers' Pokémon were still standing"),
    "items_used":       ("int",  "how many bag items the challengers used"),
    "min_level":        ("int",  "lowest level on the challengers' team"),
    "max_level":        ("int",  "highest level on the challengers' team"),
    "avg_level":        ("num",  "average level of the challengers' team"),
    "team_species":     ("list", "species names on the challengers' team"),
    "team_types":       ("list", "every type on the challengers' team"),
    "boss_fainted":     ("int",  "how many of the boss's Pokémon were knocked out"),
    "boss_team_size":   ("int",  "how many Pokémon the boss has"),
    "boss_defeats":     ("int",  "how many times anyone beat this boss before this battle"),
    "boss_attempts":    ("int",  "how many times anyone fought this boss before this battle"),
    "trainer_defeats":  ("int",  "how many times this trainer beat this boss before this battle"),
    "trainer_attempts": ("int",  "how many times this trainer fought this boss before this battle"),
    "weekday":          ("str",  "\"monday\" .. \"sunday\" (the bot's local time)"),
    "hour":             ("int",  "hour of day, 0-23 (the bot's local time)")
}


def fact_description(name: str, lang: str) -> str:
    return i18n.tr(lang, f"pokemon.boss_rewards.fact.{name}")


def validate_condition(cond: Any, path: str = "when", lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
    if not isinstance(cond, dict):
        return [i18n.tr(lang, "pokemon.boss_rewards.err_object", path=path)]

    errors: list[str] = []
    keys = set(cond)
    if "all" in keys or "any" in keys:
        key = "all" if "all" in keys else "any"
        if keys - {key}:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_combined", path=path, key=key))
        items = cond[key]
        if not isinstance(items, list) or not items:
            return errors + [i18n.tr(lang, "pokemon.boss_rewards.err_list", path=path, key=key)]
        for i, sub in enumerate(items):
            errors += validate_condition(sub, f"{path}.{key}[{i}]", lang)
    elif "not" in keys:
        if keys - {"not"}:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_not_combined", path=path))
        errors += validate_condition(cond["not"], f"{path}.not", lang)
    elif "chance" in keys:
        chance = cond["chance"]
        if not isinstance(chance, (int, float)) or isinstance(chance, bool) or not 0 <= chance <= 1:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_chance", path=path))
    elif "fact" in keys:
        fact = cond["fact"]
        if not isinstance(fact, str) or fact not in FACTS:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_fact", path=path, fact=fact, known=', '.join(FACTS)))
        if cond.get("op") not in OPS:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_op", path=path, options=', '.join(sorted(OPS))))
        if "value" not in cond:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_no_value", path=path))
        elif fact in FACTS:
            kind, op = FACTS[fact][0], cond.get("op")
            if op in ("in", "not_in") and not isinstance(cond["value"], list):
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_needs_list", path=path, op=op))
            elif kind in ("int", "num") and op in ("<", "<=", ">", ">=", "==", "!=") and (
                    not isinstance(cond["value"], (int, float)) or isinstance(cond["value"], bool)):
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_is_number", path=path, fact=fact))
            elif kind == "list" and op not in ("contains", "not_contains"):
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_is_list", path=path, fact=fact))
    else:
        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_expected", path=path))

    return errors


def _check_amount(spec: dict, path: str, key: str, *, default: int | None = None, lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
    if "min" in spec or "max" in spec:
        lo, hi = spec.get("min"), spec.get("max")
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (lo, hi)):
            return [i18n.tr(lang, "pokemon.boss_rewards.err_minmax", path=path)]
        return [i18n.tr(lang, "pokemon.boss_rewards.err_min_gt_max", path=path)] if lo > hi else []
    if key not in spec:
        return [] if default is not None else [i18n.tr(lang, "pokemon.boss_rewards.err_give", path=path, key=key)]
    value = spec[key]
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return [i18n.tr(lang, "pokemon.boss_rewards.err_whole0", path=path, key=key)]
    return []


def resolve_item_name(name: str) -> str | None:
    lowered = name.strip().lower()
    if lowered.startswith("tm: "):
        slug = _resolve_move_slug(name.strip()[4:])
        return f"TM: {slug}" if slug else None
    for table in ALL_CATALOG_TABLES:
        for known in table:
            if known.lower() == lowered:
                return known
    return None


def validate_reward(reward: Any, path: str, lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
    if not isinstance(reward, dict):
        return [i18n.tr(lang, "pokemon.boss_rewards.err_object", path=path)]

    kind = str(reward.get("type", "")).lower()
    if kind not in REWARD_TYPES:
        return [i18n.tr(lang, "pokemon.boss_rewards.err_type", path=path, options=', '.join(REWARD_TYPES))]

    errors: list[str] = []
    if kind == "money":
        errors += _check_amount(reward, path, "amount", lang=lang)
    elif kind == "item":
        item = reward.get("item")
        if not isinstance(item, str) or resolve_item_name(item) is None:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_item", path=path, item=item))
        errors += _check_amount(reward, path, "qty", default=1, lang=lang)
    elif kind == "boss_pokemon":
        if str(reward.get("mode", "choose")).lower() not in POKEMON_MODES:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_mode", path=path, options=', '.join(POKEMON_MODES)))
        count = reward.get("count", 1)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_count", path=path))
        slots = reward.get("slots")
        if slots is not None and (not isinstance(slots, list) or not slots or not all(
                isinstance(s, int) and 1 <= s <= 6 for s in slots)):
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_slots", path=path))
        level = reward.get("level")
        if level is not None and (not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 255):
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_level", path=path))
    elif kind == "pokemon":
        species = resolve_species(str(reward.get("species", ""))) if reward.get("species") else None
        if species is None:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_species", path=path, species=reward.get('species')))
        level = reward.get("level", 5)
        if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 255:
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_level", path=path))
        moves = reward.get("moves")
        if moves is not None:
            if not isinstance(moves, list) or not 1 <= len(moves) <= 4:
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_moves", path=path))
            else:
                for m in moves:
                    if not isinstance(m, str) or _resolve_move_slug(m) is None:
                        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_move", path=path, m=m))
        held = reward.get("held_item")
        if held is not None and (not isinstance(held, str) or resolve_item_name(held) is None):
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_held", path=path, held=held))
        if species is not None and reward.get("ability"):
            wanted = str(reward["ability"]).strip().lower().replace(" ", "-")
            if wanted not in {a.name for a in species.abilities}:
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_ability", path=path, species=species.name, ability=reward['ability']))
    elif kind == "message":
        if not isinstance(reward.get("text"), str) or not reward["text"].strip():
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_text", path=path))

    return errors


def validate_rule(rule: Any, path: str = "rules[?]", lang: str = i18n.DEFAULT_LANGUAGE) -> list[str]:
    if not isinstance(rule, dict):
        return [i18n.tr(lang, "pokemon.boss_rewards.err_object", path=path)]

    errors: list[str] = []
    rid = rule.get("id")
    if not isinstance(rid, str) or not rid.strip() or len(rid) > 64:
        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_id", path=path))
    else:
        path = i18n.tr(lang, "pokemon.boss_rewards.rule_path", rid=rid)

    if str(rule.get("on", "win")).lower() not in OUTCOMES:
        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_on", path=path, options=', '.join(OUTCOMES)))
    if str(rule.get("recipients", "each")).lower() not in RECIPIENTS:
        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_recipients", path=path, options=', '.join(RECIPIENTS)))
    if "when" in rule:
        errors += validate_condition(rule["when"], f"{path}.when", lang)

    limit = rule.get("limit")
    if limit is not None:
        if not isinstance(limit, dict):
            errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_limit", path=path))
        else:
            if str(limit.get("scope", "boss")).lower() not in SCOPES:
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_scope", path=path, options=', '.join(SCOPES)))
            mx = limit.get("max")
            if mx is not None and (not isinstance(mx, int) or isinstance(mx, bool) or mx < 1):
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_max", path=path))
            days = limit.get("per_days")
            if days is not None and (not isinstance(days, (int, float)) or isinstance(days, bool) or days <= 0):
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_days", path=path))

    rewards = rule.get("rewards")
    if not isinstance(rewards, list) or not rewards:
        errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_rewards", path=path))
    else:
        for i, reward in enumerate(rewards):
            errors += validate_reward(reward, f"{path}.rewards[{i}]", lang)
    return errors


def parse_document(raw: str | dict | list, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[list[dict], list[str]]:
    try:
        doc = loads(raw) if isinstance(raw, str) else raw
    except JSONDecodeError as e:
        return [], [i18n.tr(lang, "pokemon.boss_rewards.err_json", msg=e.msg, lineno=e.lineno, colno=e.colno)]

    if isinstance(doc, list):
        doc = {"rules": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
        return [], [i18n.tr(lang, "pokemon.boss_rewards.err_document")]

    errors: list[str] = []
    seen: set[str] = set()
    for i, rule in enumerate(doc["rules"]):
        errors += validate_rule(rule, f"rules[{i}]", lang)
        rid = rule.get("id") if isinstance(rule, dict) else None
        if isinstance(rid, str):
            if rid in seen:
                errors.append(i18n.tr(lang, "pokemon.boss_rewards.err_duplicate", rid=rid))
            seen.add(rid)
    return doc["rules"], errors


@dataclass
class BattleSummary:
    outcome: str
    turns: int
    format: str
    challenger_ids: list[int]
    team: list[dict]
    items_used: int
    boss_fainted: int
    boss_team_size: int


def summarize_battle(engine, my_side, boss_side, *, outcome: str, challenger_ids: list[int], format: str) -> BattleSummary:
    repo = get_species_repo()
    team = []
    for b in my_side.roster:
        species = repo.get(b.identity.species_id)
        team.append({
            "level": b.identity.level,
            "species": (species.name if species else b.identity.species_name).lower(),
            "types": [t.lower() for t in (species.types if species else b.identity.types)],
            "fainted": b.fainted
        })
    return BattleSummary(
        outcome=outcome, turns=engine.turn_number, format=format.lower(), challenger_ids=list(challenger_ids), team=team,
        items_used=my_side.items_used_total, boss_fainted=sum(1 for b in boss_side.roster if b.fainted),
        boss_team_size=len(boss_side.roster))


async def build_facts(summary: BattleSummary, boss_user_id: int, trainer_id: int) -> dict[str, Any]:
    levels = [m["level"] for m in summary.team] or [0]
    now = datetime.now()
    return {
        "outcome": summary.outcome, "turns": summary.turns, "format": summary.format,
        "challenger_count": len(summary.challenger_ids), "team_size": len(summary.team),
        "fainted": sum(1 for m in summary.team if m["fainted"]),
        "survivors": sum(1 for m in summary.team if not m["fainted"]),
        "items_used": summary.items_used, "min_level": min(levels), "max_level": max(levels),
        "avg_level": sum(levels) / len(levels),
        "team_species": [m["species"] for m in summary.team],
        "team_types": sorted({t for m in summary.team for t in m["types"]}),
        "boss_fainted": summary.boss_fainted, "boss_team_size": summary.boss_team_size,
        "boss_defeats": await repository.count_boss_results(boss_user_id, outcome="win"),
        "boss_attempts": await repository.count_boss_results(boss_user_id),
        "trainer_defeats": await repository.count_boss_results(boss_user_id, outcome="win", trainer_id=trainer_id),
        "trainer_attempts": await repository.count_boss_results(boss_user_id, trainer_id=trainer_id),
        "weekday": now.strftime("%A").lower(), "hour": now.hour
    }


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


def evaluate(cond: dict, facts: dict[str, Any]) -> bool:
    if "all" in cond:
        return all(evaluate(c, facts) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, facts) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], facts)
    if "chance" in cond:
        return random.random() < cond["chance"]

    actual, wanted, op = facts[cond["fact"]], cond["value"], cond["op"]
    if isinstance(actual, list):
        found = _lower(wanted) in actual
        return found if op == "contains" else not found

    actual, wanted = _lower(actual), ([_lower(v) for v in wanted] if isinstance(wanted, list) else _lower(wanted))
    return {
        "==": lambda: actual == wanted, "!=": lambda: actual != wanted, "<": lambda: actual < wanted,
        "<=": lambda: actual <= wanted, ">": lambda: actual > wanted, ">=": lambda: actual >= wanted,
        "in": lambda: actual in wanted, "not_in": lambda: actual not in wanted,
    }[op]()


def apply_generation_rules(snap: dict, generation: int | None) -> dict:
    if generation is None:
        return snap
    snap["generation"] = generation
    if spawning.shiny_odds(generation) is None:
        snap["shiny"] = False
    if not spawning.has_natures(generation):
        snap["nature"] = "Hardy"
    if generation <= 2:
        snap["ability"] = ""
    return snap


def snapshot_boss_pokemon(p: dict, *, level: int | None, shiny: bool, generation: int | None = None) -> dict:
    moves = loads(p["moves"]) if isinstance(p["moves"], str) else p["moves"]
    return apply_generation_rules({
        "species_id": p["species_id"], "nickname": p.get("nickname"), "level": level or p["level"],
        "gender": p.get("gender") or "genderless", "nature": p.get("nature") or "Hardy", "ability": p.get("ability") or "",
        "held_item": p.get("held_item"), "moves": moves, "evs": repository.parse_evs(p.get("evs")),
        "ivs": repository.parse_ivs(p["ivs"]), "shiny": shiny, "ball": "Cherish Ball",
        "tera_type": p.get("tera_type"), "gigantamax": bool(p.get("gigantamax"))
    }, generation)


def snapshot_custom_pokemon(spec: dict, generation: int | None = None) -> dict:
    species = resolve_species(str(spec["species"]))
    slugs = [_resolve_move_slug(m) for m in spec.get("moves", [])] if spec.get("moves") else None
    level = spec.get("level", 5)
    ability = spec.get("ability")
    return apply_generation_rules({
        "species_id": species.id, "nickname": spec.get("nickname"), "level": level,
        "gender": spawning.roll_gender(species), "nature": spec.get("nature") or random.choice(NATURES),
        "ability": (str(ability).strip().lower().replace(" ", "-") if ability else spawning.pick_ability(species, generation=generation)),
        "held_item": resolve_item_name(spec["held_item"]) if spec.get("held_item") else None,
        "moves": ([{"name": s, "pp": move_pp(s), "max_pp": move_pp(s)} for s in slugs] if slugs else None),
        "evs": {}, "ivs": {k: random.randint(0, 31) for k in STAT_KEYS},
        "shiny": bool(spec.get("shiny", False)), "ball": spec.get("ball") or "Poké Ball"
    }, generation)


async def grant_pokemon(trainer_id: int, snap: dict, *, original_trainer_id: int | None = None) -> int:
    moves = [MoveSlot(name=m["name"], pp=m["pp"], max_pp=m["max_pp"]) for m in snap["moves"]] if snap.get("moves") else None
    pid = await repository.add_pokemon(
        trainer_id, snap["species_id"], snap["level"], snap["ivs"], snap["nature"], shiny=bool(snap["shiny"]),
        ball_type=snap.get("ball") or "Poké Ball", initial_moves=moves, ability=snap.get("ability") or "",
        gender=snap.get("gender"), held_item=snap.get("held_item"), friendship=255 if snap.get("ball") == "Cherish Ball" else None,
        tera_type=snap.get("tera_type"), generation=snap.get("generation")
    )
    if snap.get("gigantamax"):
        await repository.set_pokemon_gigantamax(pid, True)
    if snap.get("evs"):
        await repository.set_pokemon_evs(pid, snap["evs"])
    if snap.get("nickname"):
        await repository.set_pokemon_nickname(pid, trainer_id, snap["nickname"])
    if original_trainer_id is not None:
        await repository.set_pokemon_original_trainer(pid, original_trainer_id)
    await auto_add_to_team(trainer_id, pid)
    return pid


def _roll(spec: dict, key: str) -> int:
    if "min" in spec:
        return random.randint(spec["min"], spec["max"])
    return int(spec.get(key, 1))


def _snap_label(snap: dict) -> str:
    species = get_species_repo().get(snap["species_id"])
    return snap.get("nickname") or (species.name if species else "?")


class BossPokemonChoiceView(View):
    def __init__(self, pending_id: int, trainer_id: int, boss_user_id: int, snapshots: list[dict], count: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=None)
        self.lang = lang
        self.pending_id, self.trainer_id, self.boss_user_id = pending_id, trainer_id, boss_user_id
        self.snapshots, self.count = snapshots, min(count, len(snapshots))
        options = []
        for i, snap in enumerate(snapshots):
            species = get_species_repo().get(snap["species_id"])
            options.append(SelectOption(
                label=_snap_label(snap)[:25], value=str(i), emoji=species_emoji(snap["species_id"], bool(snap["shiny"])),
                description=f"{species.name if species else '?'} · Lv.{snap['level']}"[:100]
            ))

        select = Select(
            placeholder=i18n.tr(self.lang, "pokemon.boss_rewards.choose_many", count=self.count) if self.count > 1 else i18n.tr(self.lang, "pokemon.boss_rewards.choose_one"),
            options=options, min_values=self.count, max_values=self.count, custom_id=f"bossreward:{pending_id}"
        )
        select.callback = self._on_pick
        self.add_item(select)

    async def interaction_check(self, ctx: Interaction) -> bool:
        lang = await i18n.get_user_language(ctx.user.id)
        if ctx.user.id != self.trainer_id:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.boss_rewards.not_your_prize"), ephemeral=True)
            return False
        return True

    async def _on_pick(self, ctx: Interaction) -> None:
        lang = await i18n.get_user_language(ctx.user.id)
        picks = [self.snapshots[int(v)] for v in ctx.data["values"]]
        row = await repository.take_pending_boss_reward(self.pending_id)
        if row is None:
            await ctx.response.edit_message(content=i18n.tr(lang, "pokemon.boss_rewards.collected"), embed=None, view=None)
            self.stop()
            return

        lines = []
        for snap in picks:
            await grant_pokemon(self.trainer_id, snap, original_trainer_id=self.boss_user_id)
            lines.append(f"{species_emoji(snap['species_id'], bool(snap['shiny']))} **{_snap_label(snap)}** (Lv.{snap['level']})")
        fgen = picks[0].get("gender")
        who = "he" if fgen == "male" else "she" if fgen == "female" else "it"
        embed = Embed(title="🏆 " + i18n.tr(lang, "pokemon.boss_rewards.join_many" if len(picks) > 1 else f"pokemon.boss_rewards.joins_{who}"), description="\n".join(lines), color=0xF7B71E)

        await ctx.response.edit_message(content=None, embed=embed, view=None)
        self.stop()


def view_for_pending(row: dict) -> BossPokemonChoiceView | None:
    try:
        spec = loads(row["spec"])
        return BossPokemonChoiceView(row["id"], row["trainer_id"], row["boss_user_id"], spec["choices"], spec.get("count", 1),
                                     spec.get("lang", i18n.DEFAULT_LANGUAGE))
    except Exception:
        log.exception("could not rebuild pending boss reward %s", row.get("id"))
        return None


async def restore_pending_boss_rewards(bot) -> None:
    restored = 0
    for row in await repository.get_pending_boss_rewards():
        view = view_for_pending(row)
        if view is not None:
            bot.add_view(view)
            restored += 1
    if restored:
        print(f"[bot] pokemon: restored {restored} pending boss prize prompts")


async def _deliver_choice(bot, row_id: int, trainer_id: int, boss_user_id: int, channel_id: int | None, spec: dict) -> None:
    view = BossPokemonChoiceView(row_id, trainer_id, boss_user_id, spec["choices"], spec["count"], spec["lang"])
    bot.add_view(view)
    text = spec["message"]
    try:
        user = bot.get_user(trainer_id) or await bot.fetch_user(trainer_id)
        await user.send(text, view=view)
        return
    except Exception:
        pass
    channel = bot.get_channel(channel_id) if channel_id else None
    if channel is not None:
        try:
            await channel.send(f"<@{trainer_id}> {text}", view=view, allowed_mentions=AllowedMentions(users=True))
        except Exception:
            log.exception("could not deliver a boss prize prompt to %s", trainer_id)


async def _grant_reward(
    bot, reward: dict, *, rule: dict, trainer_id: int, boss_user_id: int, boss_name: str, boss_team: list[dict],
    channel_id: int | None, rolls: dict[int, int], index: int, public: str, generation: int | None = None
) -> list[str]:
    kind = str(reward["type"]).lower()
    if kind == "money":
        amount = rolls.setdefault(index, _roll(reward, "amount"))
        await repository.add_pokedollars(trainer_id, amount)
        return [f"**₽{amount:,}**"]

    if kind == "item":
        qty = rolls.setdefault(index, _roll(reward, "qty"))
        name = resolve_item_name(reward["item"])
        if qty > 0:
            await repository.add_item(trainer_id, name, qty)
        return [f"{qty}× **{name}**"]

    if kind == "message":
        return []

    if kind == "pokemon":
        snap = snapshot_custom_pokemon(reward, generation)
        await grant_pokemon(trainer_id, snap)
        return [f"**{_snap_label(snap)}** (Lv.{snap['level']})"]

    lang = await i18n.get_user_language(trainer_id)
    mode = str(reward.get("mode", "choose")).lower()
    slots = reward.get("slots")
    pool = [p for i, p in enumerate(boss_team) if not slots or (i + 1) in slots]
    if not pool:
        return []

    snaps = [snapshot_boss_pokemon(p, level=reward.get("level"), shiny=bool(reward.get("shiny", True)), generation=generation) for p in pool]
    count = min(int(reward.get("count", 1)), len(snaps))
    if mode == "all":
        picks = snaps
    elif mode == "random":
        picks = random.sample(snaps, count)
    else:
        level_note = i18n.sentence_separator(lang) + i18n.tr(lang, "pokemon.boss_rewards.level_note", level=reward['level']) if reward.get("level") else ""
        default = (i18n.tr(lang, "pokemon.boss_rewards.prize", boss_name=boss_name, count=count, level_note=level_note))
        text = str(reward.get("message") or default).replace("{boss}", boss_name).replace("{count}", str(count)) \
            .replace("{level}", str(reward.get("level", "")))
        spec = {"choices": snaps, "count": count, "message": text, "lang": lang}
        row_id = await repository.add_pending_boss_reward(boss_user_id, trainer_id, rule["id"], channel_id, spec)
        await _deliver_choice(bot, row_id, trainer_id, boss_user_id, channel_id, spec)
        return [i18n.tr(public, "pokemon.boss_rewards.choice_phrase", count=count, boss_name=boss_name)]

    for snap in picks:
        await grant_pokemon(trainer_id, snap, original_trainer_id=boss_user_id)
    return [f"**{_snap_label(s)}** (Lv.{s['level']})" for s in picks]


async def run_boss_rewards(
    bot, *, boss_user_id: int, boss_name: str, summary: BattleSummary, boss_team: list[dict], channel_id: int | None
) -> list[str]:
    lines: list[str] = []
    channel = bot.get_channel(channel_id) if channel_id else None
    guild = getattr(channel, "guild", None)
    generation = await repository.guild_generation(guild.id) if guild else None
    public = await i18n.get_public_language(guild.id if guild else None, summary.challenger_ids[0] if summary.challenger_ids else boss_user_id)
    try:
        raw = await repository.get_boss_rewards_doc(boss_user_id)
        rules, errors = parse_document(raw)
        if errors:
            log.error("boss %s has an invalid reward document, paying nothing: %s", boss_user_id, "; ".join(errors))
            rules = []

        for rule in rules:
            on = str(rule.get("on", "win")).lower()
            if on != "any" and on != summary.outcome:
                continue

            recipients = summary.challenger_ids[:1] if str(rule.get("recipients", "each")).lower() == "first" else summary.challenger_ids
            limit = rule.get("limit")
            rolls: dict[int, int] = {}
            phrases_by_trainer: dict[int, list[str]] = {}
            extra = [r["text"] for r in rule["rewards"] if str(r["type"]).lower() == "message"]

            for trainer_id in recipients:
                if rule.get("when") is not None:
                    facts = await build_facts(summary, boss_user_id, trainer_id)
                    if not evaluate(rule["when"], facts):
                        continue

                claimed = False
                if limit is not None:
                    max_claims, per_days = limit.get("max"), limit.get("per_days")
                    if max_claims is None and per_days is None:
                        max_claims = 1
                    if not await repository.claim_boss_reward(
                            boss_user_id, rule["id"], trainer_id, scope=str(limit.get("scope", "boss")).lower(),
                            max_claims=max_claims, per_days=per_days):
                        continue
                    claimed = True

                got: list[str] = []
                try:
                    for i, reward in enumerate(rule["rewards"]):
                        got += await _grant_reward(
                            bot, reward, rule=rule, trainer_id=trainer_id, boss_user_id=boss_user_id,
                            boss_name=boss_name, boss_team=boss_team, channel_id=channel_id, rolls=rolls, index=i, public=public,
                            generation=generation)
                    phrases_by_trainer[trainer_id] = got
                except Exception:
                    log.exception("boss reward rule %r failed for trainer %s", rule["id"], trainer_id)
                    if got:
                        phrases_by_trainer[trainer_id] = got
                    elif claimed:
                        await repository.release_boss_reward_claim(boss_user_id, rule["id"], trainer_id)

            groups: dict[tuple[str, ...], list[int]] = {}
            for trainer_id, got in phrases_by_trainer.items():
                if got:
                    groups.setdefault(tuple(got), []).append(trainer_id)
            for got, trainers in groups.items():
                who = " & ".join(f"<@{t}>" for t in trainers)
                lines.append(i18n.tr(public, "pokemon.boss_rewards.gets_one" if len(trainers) == 1 else "pokemon.boss_rewards.gets_each",
                                     who=who, rewards=", ".join(got)))
            if phrases_by_trainer:
                lines.extend(extra)
    except Exception:
        log.exception("boss reward processing failed")
    finally:
        try:
            for trainer_id in summary.challenger_ids:
                await repository.record_boss_result(boss_user_id, trainer_id, summary.outcome, summary.turns)
        except Exception:
            log.exception("could not record the boss battle result")
    return lines
