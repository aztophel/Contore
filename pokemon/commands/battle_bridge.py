from __future__ import annotations

from datetime import datetime
from json import loads
from random import randint, uniform

from cogs.levelling import award_xp
from pokemon.battle.bag import usable_bag_names
from pokemon.battle.battler import Battler, Boosts, Identity, Moveset, MoveSlot, Vitals
from pokemon.battle.engine import BattleEngine
from pokemon.battle.field import Field
from pokemon.commands import moveset as moveset_mod
from pokemon.commands import spawning
from pokemon.commands.display import pokedisplay, species_emoji
from pokemon.commands.evolution import handle_level_up
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.repository import (
    add_item,
    add_pokedollars,
    add_pokemon,
    award_pokemon_xp,
    get_item_qties,
    get_pokedex_seen,
    get_pokedollars,
    get_pokemon,
    get_pokemon_config,
    parse_ivs,
    parse_evs,
    record_legendary_catch,
    set_pokedex_seen,
    set_pokemon_battle_state,
    set_pokemon_current_hp,
    set_pokemon_hp_status,
    set_pokemon_moves,
    set_pp_reset,
    set_trainer_flag
)
from pokemon.commands.spawn_state import update_wild_spawn_embed
from pokemon.commands.spawning import WildEncounter
from pokemon.commands.stats import pokemon_max_hp
from pokemon.commands.transfer import auto_add_to_team
from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.generations.ruleset import GenerationRuleset

DUEL_WIN_REWARD_RANGE: tuple[float, float, float, float] = (0.03, 0.08, 50, 400)


_POKEDOLLARS_GAIN = {
    "common": 175, "uncommon": 275, "rare": 400,
    "epic": 1500, "legendary": 3693, "mythical": 6969,
    "shiny_bonus": (1, 4096)
}


def _moveslots_from_stored(raw_moves: list[dict] | str | None) -> list[MoveSlot]:
    if isinstance(raw_moves, str):
        raw_moves = loads(raw_moves) if raw_moves else []
    return [MoveSlot(move_slug=m["name"], pp=m["pp"], max_pp=m["max_pp"]) for m in (raw_moves or [])]


def _moveslots_from_rolled(rolled: list[moveset_mod.MoveSlot]) -> list[MoveSlot]:
    return [MoveSlot(move_slug=m.name, pp=m.pp, max_pp=m.max_pp) for m in rolled]


def battler_from_owned(battler_id: str, p: dict, species: Species | None = None) -> Battler:
    species = species or get_species_repo().get(p["species_id"])
    ivs = parse_ivs(p.get("ivs"))
    evs = p.get("evs")
    evs = evs = parse_evs(p.get("evs")) if isinstance(evs, str) else (evs or {})
    nature = p.get("nature", "Hardy")
    level = p["level"]
    base_stats = (species.form(p.get("form")).base_stats if p.get("form") and species.form(p.get("form")) else species.base_stats)
    max_hp = pokemon_max_hp(p, species)
    current_hp = p.get("current_hp")
    current_hp = max_hp if current_hp is None else current_hp

    identity = Identity(
        species_id=species.id, species_name=species.name, types=list(species.types),
        base_stats=dict(base_stats), ability_slug=p.get("ability") or "", held_item=p.get("held_item") or "",
        gender=p.get("gender") or "genderless", nickname=p.get("nickname"), level=level, nature=nature,
        ivs=ivs, evs=evs, weight_kg=species.weight_kg, friendship=p.get("friendship", 70),
        can_evolve=bool(species.evolves_to), shiny=bool(p.get("shiny")), form_slug=p.get("form"),
        emoji=str(species_emoji(species.id, bool(p.get("shiny")), p.get("form")))
    )
    vitals = Vitals(hp=current_hp, max_hp=max_hp, status=p.get("status_cond"))
    battler = Battler(battler_id, identity, vitals, Boosts(), Moveset(_moveslots_from_stored(p.get("moves"))))
    battler.origin_ball = p.get("ball_type")
    return battler


def battler_from_wild_encounter(battler_id: str, encounter: WildEncounter) -> Battler:
    species = encounter.species
    form = encounter.form()
    base_stats = form.base_stats if form else species.base_stats
    types = list(form.types) if form else list(species.types)
    ability = spawning.pick_ability(species)
    max_hp = int((2 * base_stats.get("hp", 1) + encounter.ivs.get("hp", 0)) * encounter.level / 100) + encounter.level + 10
    if species.id == 292:
        max_hp = 1

    identity = Identity(
        species_id=species.id, species_name=species.name, types=types, base_stats=dict(base_stats),
        ability_slug=ability, held_item=encounter.held_item or "", gender=encounter.gender,
        nickname=None, level=encounter.level, nature=encounter.nature, ivs=dict(encounter.ivs),
        evs={}, weight_kg=species.weight_kg, friendship=70, can_evolve=bool(species.evolves_to),
        shiny=encounter.shiny, form_slug=encounter.form_slug,
        emoji=str(species_emoji(species.id, encounter.shiny, encounter.form_slug))
    )
    vitals = Vitals(hp=max_hp, max_hp=max_hp)
    rolled = moveset_mod.roll_initial_moveset(species.id, encounter.level)
    return Battler(battler_id, identity, vitals, Boosts(), Moveset(_moveslots_from_rolled(rolled)))


def build_wild_battle_engine(bot, user, team: list[dict], encounter: WildEncounter, ruleset: GenerationRuleset):
    field = Field("trainer", "wild", side_a_trainer=user.id, side_b_trainer=None)
    usable = [p for p in team if not p["fainted_at"]]
    for i, p in enumerate(usable):
        b = battler_from_owned(f"trainer:{p['id']}", p)
        if i == 0:
            field.side_a.place(0, b)
        else:
            field.side_a.bench.append(b)
        field.side_a.roster.append(b)

    wild = battler_from_wild_encounter("wild:0", encounter)
    field.side_b.place(0, wild)
    field.side_b.roster.append(wild)
    field.side_b.wild_encounter = encounter
    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset)
    return engine, field.side_a, field.side_b


def _populate_pvp_side(side, rosters: dict[int, list[dict]], user_ids: list[int], active_per_user: int) -> None:
    next_slot = 0
    for uid in user_ids:
        usable = [p for p in rosters[uid] if not p["fainted_at"]]
        for i, p in enumerate(usable):
            b = battler_from_owned(f"trainer:{p['id']}", p)
            b.owner_id = uid
            if i < active_per_user:
                side.place(next_slot, b)
                next_slot += 1
            else:
                side.bench.append(b)
            side.roster.append(b)


def build_pvp_battle_engine(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int],
    ruleset: GenerationRuleset, *, format: str,
):
    active_per_user = 2 if format == "Doubles" else 1
    field = Field("side_a", "side_b", side_a_trainer=side_a_ids[0], side_b_trainer=side_b_ids[0])
    _populate_pvp_side(field.side_a, rosters, side_a_ids, active_per_user)
    _populate_pvp_side(field.side_b, rosters, side_b_ids, active_per_user)

    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset)
    return engine, field.side_a, field.side_b


def build_boss_battle_engine(
    bot, rosters: dict[int, list[dict]], challenger_ids: list[int], boss_user_id: int,
    boss_team: list[dict], ruleset: GenerationRuleset, *, format: str,
):
    is_doubles = format in ("Doubles", "Doubles 2v2")
    active_per_user = 2 if format == "Doubles" else 1
    field = Field("challengers", "boss", side_a_trainer=challenger_ids[0], side_b_trainer=boss_user_id)
    _populate_pvp_side(field.side_a, rosters, challenger_ids, active_per_user)

    boss_active = 2 if is_doubles else 1
    for i, p in enumerate(boss_team):
        b = battler_from_owned(f"boss:{p['id']}", p)
        b.owner_id = boss_user_id
        if i < boss_active:
            field.side_b.place(i, b)
        else:
            field.side_b.bench.append(b)
        field.side_b.roster.append(b)

    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset)
    return engine, field.side_a, field.side_b


def _owned_pokemon_id(battler: Battler) -> int | None:
    if isinstance(battler.id, str) and battler.id.startswith("trainer:"):
        return int(battler.id.split(":", 1)[1])
    return None


async def persist_battle_result(*sides) -> None:
    for side in sides:
        for b in side.roster:
            pid = _owned_pokemon_id(b)
            if pid is None:
                continue
            now = datetime.now().isoformat()
            row = await get_pokemon(pid) or {}
            fainted_at = now if b.vitals.hp <= 0 else None
            hurt_at = (row.get("hurt_at") or now) if b.vitals.hp < b.vitals.max_hp else None
            await set_pokemon_battle_state(
                pid, max(0, b.vitals.hp), hurt_at, fainted_at, b.vitals.status)

            if b.transformed_into is None:
                slots = [{"name": s.move_slug, "pp": s.pp, "max_pp": s.max_pp} for s in b.moves.slots]
                stored = row.get("moves")
                stored = loads(stored) if isinstance(stored, str) else (stored or [])
                if slots and slots != [{"name": m["name"], "pp": m["pp"], "max_pp": m["max_pp"]} for m in stored]:
                    await set_pokemon_moves(pid, slots)
                    if not row.get("pp_reset_at") and any(s["pp"] < s["max_pp"] for s in slots):
                        await set_pp_reset(pid, datetime.now())


async def populate_bags(*sides) -> None:
    usable = usable_bag_names()
    for side in sides:
        uids = {side.trainer_id, *(b.owner_id for b in side.roster)} - {None}
        for uid in uids:
            if not isinstance(uid, int):
                continue
            qties = await get_item_qties(uid)
            side.bags[uid] = {n: q for n, q in qties.items() if q > 0 and n in usable}
            if not side.dex_seen:
                side.dex_seen = await get_pokedex_seen(uid)


async def populate_mega_rings(*sides) -> None:
    """Mega Evolution needs a Mega Ring in the trainer's bag. It isn't a consumable, so this runs even in no-items battles."""
    for side in sides:
        for uid in {side.trainer_id, *(b.owner_id for b in side.roster)} - {None}:
            if isinstance(uid, int) and (await get_item_qties(uid)).get("Mega Ring", 0) > 0:
                side.mega_rings.add(uid)


async def flush_bag_usage(*sides) -> None:
    for side in sides:
        used, side.bag_used = side.bag_used, {}
        for (uid, item), n in used.items():
            await add_item(uid, item, -n)


def _wild_difficulty_score(species: Species, level: int, my_level: int) -> float:
    bst_factor = sum(species.base_stats.values()) / 400.0
    level_factor = level / 25.0
    gap = my_level - level
    gap_factor = max(0.5, min(1.8, 1.0 + max(0.0, -gap) * 0.04 - max(0.0, gap) * 0.02))
    raw = bst_factor * 0.6 + level_factor * 0.6
    floor = 1.0 if abs(gap) <= 5 else 0.4
    return max(floor, raw) * gap_factor


def calc_wild_reward(species: Species, level: int, my_level: int, *, defeated: bool, shiny: bool) -> int:
    base = _POKEDOLLARS_GAIN.get(species.rarity, 50)
    difficulty = _wild_difficulty_score(species, level, my_level)
    reward = base * difficulty
    reward *= 1.6 if defeated else 1.0
    if shiny:
        a, b = _POKEDOLLARS_GAIN["shiny_bonus"]
        reward += randint(a, b) * (1.5 if defeated else 1.0)
    reward *= uniform(0.9, 1.1)
    return max(1, int(reward))


async def _grant_xp(bot, pid: int, amount: int, engine_log: list[str]) -> None:
    old_level, new_level = await award_pokemon_xp(pid, amount)
    p = await get_pokemon(pid)
    if p is None:
        return
    engine_log.append(f"{pokedisplay(p)} gained **{amount:,}** Exp. Point{'s' if abs(amount) != 1 else ''}!")
    if new_level > old_level:
        engine_log.append(f"{pokedisplay(p)} grew to Lv. {new_level}!")
        await handle_level_up(bot, pid, old_level, new_level, engine_log)
        species = get_species_repo().get(p["species_id"])
        if species and p.get("current_hp") is not None and not p.get("fainted_at"):
            old_max = pokemon_max_hp({**p, "level": old_level}, species)
            new_max = pokemon_max_hp(p, species)
            gained = max(0, new_max - old_max)
            await set_pokemon_current_hp(pid, min(new_max, p["current_hp"] + gained))


async def award_wild_defeat_rewards(bot, winner_uid: int, winner_pid: int | None, species: Species,
                                     wild_level: int, my_level: int, shiny: bool) -> list[str]:
    log: list[str] = []
    gain = calc_wild_reward(species, wild_level, my_level, defeated=True, shiny=shiny)
    await add_pokedollars(winner_uid, gain)
    log.append(f"Received **₽{gain:,}**!")

    if winner_pid is not None:
        base_exp = species.base_experience or max(5, wild_level * 4)
        total_xp = max(1, int(base_exp * wild_level / 7))
        await _grant_xp(bot, winner_pid, total_xp, log)
    return log


async def finalize_catch(bot, engine, my_side, *, guild_id: int | None, spawn: dict | None = None, channel_id: int | None = None) -> list[str]:
    outcome = engine.catch
    opp_side = next(s for s in engine.sides if s is not my_side)
    enc, wild, uid, ball = opp_side.wild_encounter, outcome.battler, my_side.trainer_id, outcome.ball
    species = enc.species
    log: list[str] = []

    if spawn is not None and spawn.get("claimed"):
        return ["It got away..."]

    if species.rarity in ("legendary", "mythical"):
        await record_legendary_catch(uid, species.id)
        await set_trainer_flag(uid, "has_" + species.rarity, True)

    heal_ball = ball == "Heal Ball"
    moves = [moveset_mod.MoveSlot(name=s.move_slug, pp=s.max_pp if heal_ball else s.pp, max_pp=s.max_pp)
             for s in wild.moves.slots]
    pid = await add_pokemon(
        uid, species.id, enc.level, enc.ivs, enc.nature, shiny=enc.shiny, caught_guild_id=guild_id,
        ball_type=ball, initial_moves=moves, ability=wild.identity.ability_slug, gender=enc.gender,
        form=enc.form_slug, held_item=wild.identity.held_item or None,
        friendship=200 if ball == "Friend Ball" else species.base_friendship)
    if heal_ball:
        await set_pokemon_hp_status(pid, None, None)
    else:
        await set_pokemon_hp_status(pid, max(1, wild.vitals.hp), wild.vitals.status)
    await auto_add_to_team(uid, pid)

    seen = await get_pokedex_seen(uid)
    seen.add(species.id)
    await set_pokedex_seen(uid, seen)
    await check_and_notify_milestones(bot, uid, seen)

    mine = sorted((b for b in my_side.active if b is not None), key=lambda b: b.identity.level)
    my_active = mine[0] if mine else None
    my_level = my_active.identity.level if my_active else enc.level
    gain = calc_wild_reward(species, enc.level, my_level, defeated=True, shiny=enc.shiny)
    await add_pokedollars(uid, gain)
    log.append(f"Received **₽{gain:,}**!")
    owned_id = _owned_pokemon_id(my_active) if my_active else None
    if owned_id is not None:
        total_xp = max(1, int((species.base_experience or max(5, enc.level * 4)) * enc.level / 7))
        await _grant_xp(bot, owned_id, total_xp, log)

    if guild_id:
        cfg = await get_pokemon_config(guild_id)
        if cfg.get("catch_xp", 0) > 0:
            guild = bot.get_guild(guild_id)
            member = guild.get_member(uid) if guild else None
            scaled = max(1, round(cfg["catch_xp"] * _wild_difficulty_score(species, enc.level, my_level)))
            await award_xp(guild_id, uid, float(scaled), None, member, "pokemon_catch")

    if spawn is not None:
        await update_wild_spawn_embed(channel_id, spawn.get("message_id"), spawn, "This Pokémon was caught!")
    return log


async def duel_win_reward(loser_uid: int) -> int:
    wallet = await get_pokedollars(loser_uid)
    lf, hf, lo, hi = DUEL_WIN_REWARD_RANGE
    return min(max(int(wallet * uniform(lf, hf)), randint(int(lo), int(hi))), wallet)


async def award_duel_win_rewards(bot, winner_side, loser_uid: int) -> list[str]:
    log: list[str] = []
    gain = await duel_win_reward(loser_uid)
    gain = await duel_win_reward(loser_uid)
    if winner_side.trainer_id is not None:
        await add_pokedollars(winner_side.trainer_id, gain)
        await add_pokedollars(loser_uid, -gain)
        each = " each" if sum(1 for b in winner_side.active if b is not None) > 1 else ""
        log.append(f"They win **₽{gain:,}**{each}.")

    total_xp = 50
    for b in winner_side.active:
        pid = _owned_pokemon_id(b) if b else None
        if pid is not None and b.vitals.hp > 0:
            await _grant_xp(bot, pid, total_xp, log)
    return log
