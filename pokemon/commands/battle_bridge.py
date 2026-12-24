from __future__ import annotations

from datetime import datetime
from json import loads
from random import randint, uniform

from cogs.levelling import award_xp
from core import i18n
from core.i18n import DEFAULT_LANGUAGE

from pokemon.battle.bag import usable_bag_names
from pokemon.battle.battler import Battler, Boosts, Identity, Moveset, MoveSlot, Vitals
from pokemon.battle.engine import BattleEngine
from pokemon.battle.field import Field
from pokemon.battle.fixed import modify
from pokemon.battle.gimmicks import end_dynamax
from pokemon.battle.gimmick_data import GEAR, default_tera_type
from pokemon.commands import moveset as moveset_mod
from pokemon.commands import spawning
from pokemon.commands.display import pokedisplay, species_emoji
from pokemon.commands.evolution import handle_level_up
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.pickup import try_pickup
from pokemon.commands.reminders import schedule_hunt_notification
from pokemon.commands.repository import (
    add_item,
    add_pokedollars,
    add_pokemon,
    adjust_friendship,
    award_pokemon_xp,
    get_hunt_cooldown,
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
    set_hunt_cooldown,
    set_pokemon_evs,
    set_pokemon_moves,
    set_pp_reset,
    set_trainer_flag
)
from pokemon.commands.spawn_state import update_wild_spawn_embed
from pokemon.commands.spawning import WildEncounter
from pokemon.commands.stats import form_base_stats, form_types, pokemon_max_hp
from pokemon.commands.transfer import auto_add_to_team
from pokemon.dex.evolution import get_default_repository as get_evolution_repo
from pokemon.dex.items_repo import HELD_ITEMS
from pokemon.dex.species import Species
from pokemon.dex.stat_keys import STAT_KEYS, old_stat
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


def battler_from_owned(battler_id: str, p: dict, species: Species | None = None, generation: int | None = None) -> Battler:
    species = species or get_species_repo().get(p["species_id"])
    ivs = parse_ivs(p["ivs"])
    evs = parse_evs(p.get("evs"))
    nature = p["nature"]
    level = p["level"]
    base_stats = form_base_stats(p, species)
    max_hp = pokemon_max_hp(p, species, generation)
    current_hp = p.get("current_hp")
    current_hp = max_hp if current_hp is None else current_hp

    identity = Identity(
        species_id=species.id, species_name=species.name, types=form_types(p, species),
        base_stats=dict(base_stats), ability_slug=p.get("ability") or "", held_item=p.get("held_item") or "",
        gender=p.get("gender") or "genderless", nickname=p.get("nickname"), level=level, nature=nature,
        ivs=ivs, evs=evs, weight_kg=species.weight_kg, friendship=p.get("friendship", 70),
        can_evolve=bool(species.evolves_to), shiny=bool(p.get("shiny")), form_slug=p.get("form"),
        emoji=str(species_emoji(species.id, bool(p.get("shiny")), p.get("form")))
    )
    vitals = Vitals(hp=current_hp, max_hp=max_hp, status=p.get("status_cond"))
    battler = Battler(battler_id, identity, vitals, Boosts(), Moveset(_moveslots_from_stored(p.get("moves"))))
    battler.origin_ball = p.get("ball_type")
    battler.tera_type = p.get("tera_type") or default_tera_type(species, p.get("form"), p.get("id", 0))
    level_stored = p.get("dynamax_level")
    battler.dynamax_level = 10 if level_stored is None else max(0, min(10, int(level_stored)))
    battler.gigantamax = bool(p.get("gigantamax"))
    return battler


def battler_from_wild_encounter(battler_id: str, encounter: WildEncounter, generation: int | None = None) -> Battler:
    species = encounter.species
    form = encounter.form()
    base_stats = form.base_stats if form else species.base_stats
    types = list(form.types) if form else list(species.types)
    ability = spawning.pick_ability(species, generation=generation)
    no_evs = { k: 0 for k in STAT_KEYS }
    max_hp = int((2 * base_stats["hp"] + encounter.ivs["hp"]) * encounter.level / 100) + encounter.level + 10
    if generation is not None and generation <= 2:
        max_hp = old_stat(base_stats["hp"], encounter.level, encounter.ivs, no_evs, "hp")
    if species.id == 292:
        max_hp = 1

    identity = Identity(
        species_id=species.id, species_name=species.name, types=types, base_stats=dict(base_stats),
        ability_slug=ability, held_item=encounter.held_item or "", gender=encounter.gender,
        nickname=None, level=encounter.level, nature=encounter.nature, ivs=dict(encounter.ivs),
        evs=no_evs, weight_kg=species.weight_kg, friendship=70, can_evolve=bool(species.evolves_to),
        shiny=encounter.shiny, form_slug=encounter.form_slug,
        emoji=str(species_emoji(species.id, encounter.shiny, encounter.form_slug))
    )
    vitals = Vitals(hp=max_hp, max_hp=max_hp)
    rolled = moveset_mod.roll_initial_moveset(species.id, encounter.level, generation)
    battler = Battler(battler_id, identity, vitals, Boosts(), Moveset(_moveslots_from_rolled(rolled)))
    battler.tera_type = encounter.tera_type
    return battler


def build_wild_battle_engine(bot, user, team: list[dict], encounter: WildEncounter, ruleset: GenerationRuleset, *, lang: str = DEFAULT_LANGUAGE):
    field = Field("trainer", "wild", side_a_trainer=user.id, side_b_trainer=None)
    usable = [p for p in team if not p["fainted_at"]]
    for i, p in enumerate(usable):
        b = battler_from_owned(f"trainer:{p['id']}", p, generation=ruleset.number)
        b.owner_id = user.id
        if i == 0:
            field.side_a.place(0, b)
        else:
            field.side_a.bench.append(b)
        field.side_a.roster.append(b)

    wild = battler_from_wild_encounter("wild:0", encounter, ruleset.number)
    field.side_b.place(0, wild)
    field.side_b.roster.append(wild)
    field.side_b.wild_encounter = encounter
    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset, lang=lang)
    return engine, field.side_a, field.side_b


def _populate_pvp_side(side, rosters: dict[int, list[dict]], user_ids: list[int], active_per_user: int, generation: int | None = None) -> None:
    next_slot = 0
    for uid in user_ids:
        usable = [p for p in rosters[uid] if not p["fainted_at"]]
        for i, p in enumerate(usable):
            b = battler_from_owned(f"trainer:{p['id']}", p, generation=generation)
            b.owner_id = uid
            if i < active_per_user:
                side.place(next_slot, b)
                next_slot += 1
            else:
                side.bench.append(b)
            side.roster.append(b)


def build_pvp_battle_engine(
    bot, rosters: dict[int, list[dict]], side_a_ids: list[int], side_b_ids: list[int],
    ruleset: GenerationRuleset, *, format: str, lang: str = DEFAULT_LANGUAGE
):
    active_per_user = 2 if format == "Doubles" else 1
    field = Field("side_a", "side_b", side_a_trainer=side_a_ids[0], side_b_trainer=side_b_ids[0])
    _populate_pvp_side(field.side_a, rosters, side_a_ids, active_per_user, ruleset.number)
    _populate_pvp_side(field.side_b, rosters, side_b_ids, active_per_user, ruleset.number)

    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset, lang=lang)
    return engine, field.side_a, field.side_b


def build_boss_battle_engine(
    bot, rosters: dict[int, list[dict]], challenger_ids: list[int], boss_user_id: int,
    boss_team: list[dict], ruleset: GenerationRuleset, *, format: str, lang: str = DEFAULT_LANGUAGE
):
    is_doubles = format in ("Doubles", "Doubles 2v2")
    active_per_user = 2 if format == "Doubles" else 1
    field = Field("challengers", "boss", side_a_trainer=challenger_ids[0], side_b_trainer=boss_user_id)
    _populate_pvp_side(field.side_a, rosters, challenger_ids, active_per_user, ruleset.number)

    boss_active = 2 if is_doubles else 1
    for i, p in enumerate(boss_team):
        b = battler_from_owned(f"boss:{p['id']}", p, generation=ruleset.number)
        b.owner_id = boss_user_id
        if i < boss_active:
            field.side_b.place(i, b)
        else:
            field.side_b.bench.append(b)
        field.side_b.roster.append(b)

    engine = BattleEngine(
        field, abilities=bot.pokemon_registries.abilities, moves=bot.pokemon_registries.moves,
        items=bot.pokemon_registries.items, ruleset=ruleset, lang=lang
    )
    return engine, field.side_a, field.side_b


def _owned_pokemon_id(battler: Battler) -> int | None:
    if isinstance(battler.id, str) and battler.id.startswith("trainer:"):
        return int(battler.id.split(":", 1)[1])
    return None


async def persist_battle_result(*sides) -> None:
    for side in sides:
        for b in side.roster:
            end_dynamax(None, b)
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


async def populate_battle_gear(*sides) -> None:
    for side in sides:
        for uid in {side.trainer_id, *(b.owner_id for b in side.roster)} - {None}:
            if not isinstance(uid, int):
                continue
            qties = await get_item_qties(uid)
            if qties.get("Mega Ring", 0) > 0:
                side.mega_rings.add(uid)
            for kind, item in GEAR.items():
                if qties.get(item, 0) > 0:
                    side.gear.setdefault(kind, set()).add(uid)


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


def _t(lang: str, key: str, /, **fmt) -> str:
    return i18n.tr(lang, f"pokemon.commands.battle_bridge.{key}", **fmt)


async def _grant_xp(bot, pid: int, amount: int, engine_log: list[str], *, friendship: int = 0, lang: str = DEFAULT_LANGUAGE, ruleset: int = 9) -> None:
    old_level, new_level = await award_pokemon_xp(pid, amount)
    p = await get_pokemon(pid)
    if p is None:
        return
    if friendship:
        await adjust_friendship(pid, friendship * (2 if p.get("ball_type") == "Luxury Ball" else 1))

    engine_log.append(_t(lang, "exp_gained.one" if abs(amount) == 1 else "exp_gained.other", pokemon=pokedisplay(p), amount=amount))
    if new_level > old_level:
        engine_log.append(_t(lang, "level_up", pokemon=pokedisplay(p), level=new_level))
        await handle_level_up(bot, pid, old_level, new_level, engine_log, ruleset)
        species = get_species_repo().get(p["species_id"])
        if species and p.get("current_hp") is not None and not p.get("fainted_at"):
            old_max = pokemon_max_hp({**p, "level": old_level}, species, ruleset)
            new_max = pokemon_max_hp(p, species, ruleset)
            gained = max(0, new_max - old_max)
            await set_pokemon_current_hp(pid, min(new_max, p["current_hp"] + gained))


def _xp_pool(fainted: Battler, *, trainer_battle: bool, generation: int | None = None) -> int:
    level = fainted.identity.level
    species = get_species_repo().for_generation(fainted.identity.species_id, generation)
    base_exp = (species.base_experience if species else None) or max(5, level * 4)
    return max(1, int(base_exp * level * (1.5 if trainer_battle else 1.0) / 7))


LUCKY_EGG = "Lucky Egg"
LUCKY_EGG_MULTIPLIER = 1.5
EVOLUTION_LEVEL_MULTIPLIER = 1.2
EVOLUTION_LEVEL_BONUS_GENERATION = 6
BOND_MULTIPLIER = 1.2
BOND_BONUS_GENERATION = 6
BASE_FRIENDSHIP = 70
BOND_THRESHOLD = 50


def reached_evolution_level(battler: Battler) -> bool:
    identity = battler.identity
    return any(
        cond.trigger == "level-up" and cond.min_level and identity.level >= cond.min_level and cond.allows_form(identity.form_slug)
        for cond in get_evolution_repo().evolutions_from(identity.species_id)
    )


def apply_xp_bonuses(battler: Battler, xp: int, generation: int | None = None) -> int:
    if battler.identity.held_item == LUCKY_EGG and (generation is None or generation >= HELD_ITEMS[LUCKY_EGG]["gen"]):
        xp = modify(xp, LUCKY_EGG_MULTIPLIER)
    if (generation is None or generation >= EVOLUTION_LEVEL_BONUS_GENERATION) and reached_evolution_level(battler):
        xp = modify(xp, EVOLUTION_LEVEL_MULTIPLIER)
    if (generation is None or generation >= BOND_BONUS_GENERATION) and battler.identity.friendship - BASE_FRIENDSHIP >= BOND_THRESHOLD:
        xp = modify(xp, BOND_MULTIPLIER)
    return max(1, xp)


class XpLedger:
    def __init__(self) -> None:
        self.xp: dict[Battler, int] = {}
        self.friendship: dict[Battler, int] = {}

    def add(self, battler: Battler, xp: int, friendship: int) -> None:
        self.xp[battler] = self.xp.get(battler, 0) + xp
        self.friendship[battler] = self.friendship.get(battler, 0) + friendship

    async def pay(self, bot, log: list[str], lang: str = DEFAULT_LANGUAGE, ruleset: int = 9) -> None:
        for battler, xp in self.xp.items():
            await _grant_xp(bot, _owned_pokemon_id(battler), xp, log, friendship=self.friendship.get(battler, 0), lang=lang, ruleset=ruleset)


def collect_xp_for_record(
    ledger: XpLedger, my_side, record, *, trainer_battle: bool, friendship_gain: int, generation: int | None = None
) -> list[Battler]:
    fighters = [b for b in record.recipients if b in my_side.roster and _owned_pokemon_id(b) is not None]
    if not fighters:
        fighters = [b for b in my_side.active if b is not None and not b.fainted and _owned_pokemon_id(b) is not None]
    holders = [b for b in record.exp_share_holders if b in my_side.roster and _owned_pokemon_id(b) is not None]
    holders = [b for b in holders if b not in fighters]
    if not fighters and not holders:
        return []

    total = _xp_pool(record.fainted, trainer_battle=trainer_battle, generation=generation)
    fainted_level = record.fainted.identity.level
    if holders and fighters:
        fighter_share = max(1, int((total / 2.0) // len(fighters)))
        holder_share = max(1, int((total / 2.0) // len(holders)))
    else:
        fighter_share = max(1, total // max(1, len(fighters)))
        holder_share = max(1, total // max(1, len(holders)))

    for group, share in ((fighters, fighter_share), (holders, holder_share)):
        for b in group:
            scale = ((2 * fainted_level + 10) / (fainted_level + b.identity.level + 10)) ** 2.5
            ledger.add(b, apply_xp_bonuses(b, max(1, int(round(share * scale))), generation), friendship_gain)
    return fighters


async def award_trainer_battle_xp(bot, engine: BattleEngine) -> list[str]:
    ledger, log = XpLedger(), []
    for side in engine.sides:
        if side.wild_encounter is not None:
            continue
        for record in engine.faint_records:
            if record.fainted.side is not side and record.fainted.side.wild_encounter is None:
                collect_xp_for_record(ledger, side, record, trainer_battle=True, friendship_gain=2, generation=engine.ruleset.number)

    await ledger.pay(bot, log, engine.lang, engine.ruleset.number)
    return log


async def award_pokemon_evs(pokemon_id: int, effort_yield: dict[str, int], multiplier: float = 1.0, generation: int = 9) -> None:
    per_stat_cap = 255 if generation <= 5 else 252
    p = await get_pokemon(pokemon_id)
    if not p:
        return

    evs = parse_evs(p.get("evs"))
    total = sum(evs.values())
    if total >= 510:
        return

    for key, amount in effort_yield.items():
        gain = int(amount * multiplier)
        if gain <= 0:
            continue
        actual = max(0, min(gain, per_stat_cap - evs[key], 510 - total))
        if actual <= 0:
            continue

        evs[key] = evs[key] + actual
        total += actual
        if total >= 510:
            break
    await set_pokemon_evs(pokemon_id, evs)


async def reduce_hunt_cooldown(bot, trainer_id: int, moves_used: int) -> list[str]:
    reduction = 20 * 60 if moves_used <= 1 else 10 * 60 if moves_used == 2 else 0
    if not reduction:
        return []
    ready_at = await get_hunt_cooldown(trainer_id)
    if not ready_at:
        return []

    new_ready = ready_at - reduction
    await set_hunt_cooldown(trainer_id, new_ready)
    schedule_hunt_notification(bot, trainer_id, new_ready)
    return []


async def award_wild_defeat_rewards(bot, engine, my_side, wild: Battler, species: Species, *, shiny: bool, hunt_trainer_id: int | None = None) -> list[str]:
    log: list[str] = []
    mine = next((b for b in my_side.active if b is not None), None)
    my_level = mine.identity.level if mine else wild.identity.level
    gain = calc_wild_reward(species, wild.identity.level, my_level, defeated=True, shiny=shiny)
    await add_pokedollars(my_side.trainer_id, gain)
    log.append(_t(engine.lang, "received_money", amount=gain))

    record = next((r for r in engine.faint_records if r.fainted is wild), None) or engine.make_faint_record(wild)
    ledger = XpLedger()
    fighters = collect_xp_for_record(ledger, my_side, record, trainer_battle=False, friendship_gain=3, generation=engine.ruleset.number)
    await ledger.pay(bot, log, engine.lang, engine.ruleset.number)
    if not fighters and mine is not None and _owned_pokemon_id(mine) is not None:
        fighters = [mine]
    for b in fighters:
        await award_pokemon_evs(
            _owned_pokemon_id(b), get_species_repo().for_generation(species.id, engine.ruleset.number).effort_yield,
            generation=engine.ruleset.number)
    log.extend(await try_pickup(my_side, engine.lang))

    if hunt_trainer_id is not None:
        await reduce_hunt_cooldown(bot, hunt_trainer_id, my_side.moves_used)
    return log


async def finalize_catch(bot, engine, my_side, *, guild_id: int | None, spawn: dict | None = None, channel_id: int | None = None) -> list[str]:
    outcome = engine.catch
    opp_side = next(s for s in engine.sides if s is not my_side)
    enc, wild, uid, ball = opp_side.wild_encounter, outcome.battler, my_side.trainer_id, outcome.ball
    species = enc.species
    log: list[str] = []

    if spawn is not None:
        if spawn.get("claimed"):
            return [_t(engine.lang, "got_away")]
        spawn["claimed"] = True

    heal_ball = ball == "Heal Ball"
    moves = [moveset_mod.MoveSlot(name=s.move_slug, pp=s.max_pp if heal_ball else s.pp, max_pp=s.max_pp)
             for s in wild.moves.slots]
    try:
        pid = await add_pokemon(
            uid, species.id, enc.level, enc.ivs, enc.nature, shiny=enc.shiny, caught_guild_id=guild_id,
            ball_type=ball, initial_moves=moves, ability=wild.identity.ability_slug, gender=enc.gender,
            form=enc.form_slug, held_item=wild.identity.held_item or None,
            friendship=200 if ball == "Friend Ball" else species.base_friendship,
            tera_type=wild.tera_type
        )
    except BaseException:
        if spawn is not None:
            spawn["claimed"] = False
        raise
    if species.rarity in ("legendary", "mythical"):
        await record_legendary_catch(uid, species.id)
        await set_trainer_flag(uid, "has_" + species.rarity, True)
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
    log.append(_t(engine.lang, "received_money", amount=gain))
    record = engine.make_faint_record(wild)
    if record is not None:
        ledger = XpLedger()
        collect_xp_for_record(ledger, my_side, record, trainer_battle=False, friendship_gain=2, generation=engine.ruleset.number)
        await ledger.pay(bot, log, engine.lang, engine.ruleset.number)

    if guild_id:
        cfg = await get_pokemon_config(guild_id)
        if cfg.get("catch_xp", 0) > 0:
            guild = bot.get_guild(guild_id)
            member = guild.get_member(uid) if guild else None
            scaled = max(1, round(cfg["catch_xp"] * _wild_difficulty_score(species, enc.level, my_level)))
            await award_xp(guild_id, uid, float(scaled), None, member, "pokemon_catch")

    if spawn is not None:
        await update_wild_spawn_embed(channel_id, spawn.get("message_id"), spawn, "pokemon.commands.battle_bridge.caught")
    return log


async def duel_win_reward(loser_uid: int) -> int:
    wallet = await get_pokedollars(loser_uid)
    lf, hf, lo, hi = DUEL_WIN_REWARD_RANGE
    return min(max(int(wallet * uniform(lf, hf)), randint(int(lo), int(hi))), wallet)


async def award_duel_win_rewards(bot, engine, winner_side, loser_uid: int) -> list[str]:
    log: list[str] = []
    gain = await duel_win_reward(loser_uid)
    if winner_side.trainer_id is not None:
        await add_pokedollars(winner_side.trainer_id, gain)
        await add_pokedollars(loser_uid, -gain)
        each = sum(1 for b in winner_side.active if b is not None) > 1
        log.append(_t(engine.lang, "duel_win_each" if each else "duel_win", amount=gain))
    log.extend(await award_trainer_battle_xp(bot, engine))
    return log
