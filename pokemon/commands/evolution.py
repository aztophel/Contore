from __future__ import annotations

import asyncio
from json import loads

from core.scheduling import spawn_task
from pokemon.commands import repository
from pokemon.commands.display import pokedisplay, pokedisplay_naked, species_emoji
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.moveset import MoveSlot, move_summary, roll_initial_moveset
from pokemon.commands.relearn import MoveLearningView, sync_keldeo_form
from pokemon.commands.spawning import pick_ability
from pokemon.commands.stats import pokemon_max_hp, pokemon_stats
from pokemon.commands.transfer import auto_add_to_team
from pokemon.dex.evolution import get_default_repository as get_evolution_repo
from pokemon.dex.items_repo import TRADE_EVOLUTION_ITEMS
from pokemon.dex.learnsets_repo import get_default_repository as get_learnsets
from pokemon.dex.species import Species
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.dex.time_slot import time_slot


async def check_item_evolution(pokemon: dict, item_name: str):
    item_slug = item_name.lower().replace(" ", "-")
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger == "use-item" and cond.item == item_slug:
            return cond
    return None


async def check_trade_evolution(pokemon: dict, partner_species_id: int | None = None):
    held_name = pokemon.get("held_item")
    if held_name == "Everstone":
        return None
    held_slug = TRADE_EVOLUTION_ITEMS.get(held_name, {}).get("slug") if held_name else None
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger != "trade":
            continue
        if cond.held_item and cond.held_item != held_slug:
            continue
        if cond.trade_species and partner_species_id != cond.trade_species:
            continue
        return cond
    return None


_UNSUPPORTED_LEVEL_CONDITIONS = ("location", "needs_rain", "party_species", "party_type", "near_special_rock",
                                 "min_beauty", "min_steps", "min_damage_taken", "min_move_count")


async def check_level_evolution(pokemon: dict):
    if pokemon.get("held_item") == "Everstone":
        return None
    species = get_species_repo().get(pokemon["species_id"])
    known = {m["name"] for m in loads(pokemon.get("moves") or "[]")}
    held_slug = (pokemon.get("held_item") or "").lower().replace(" ", "-")
    for cond in get_evolution_repo().evolutions_from(pokemon["species_id"]):
        if cond.trigger != "level-up" or any(getattr(cond, f) for f in _UNSUPPORTED_LEVEL_CONDITIONS):
            continue
        if cond.min_level and pokemon["level"] < cond.min_level:
            continue
        if cond.min_happiness and (pokemon.get("friendship") or 0) < cond.min_happiness:
            continue
        if cond.time_of_day and (time_slot() == "night") != (cond.time_of_day == "night"):
            continue
        if cond.held_item and cond.held_item != held_slug:
            continue
        if cond.known_move and cond.known_move not in known:
            continue
        if cond.gender is not None and pokemon.get("gender") != {1: "female", 2: "male"}.get(cond.gender):
            continue
        if cond.relative_physical_stats is not None:
            stats = pokemon_stats(pokemon, species)
            if (stats["attack"] > stats["defense"]) - (stats["attack"] < stats["defense"]) != cond.relative_physical_stats:
                continue
        return cond
    return None


async def handle_level_up(bot, pokemon_id: int, old_level: int, new_level: int, log: list[str]) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    learnset = get_learnsets().get(p["species_id"])
    new_moves = [mv for lvl in range(old_level + 1, new_level + 1) for mv in learnset.moves_at_exactly(lvl)]
    cond = await check_level_evolution(p)
    if cond:
        log.append(f"What? **{pokedisplay_naked(p)}** is evolving!")

    async def _after_level_up():
        for mv in new_moves:
            await _offer_move_learn(bot, pokemon_id, p["owner_id"], mv)
        if cond:
            await evolve_pokemon(bot, pokemon_id, cond.to_id)
            new_sp = get_species_repo().get(cond.to_id)
            try:
                user = bot.get_user(p["owner_id"]) or await bot.fetch_user(p["owner_id"])
                await user.send(f"✨ {pokedisplay(p)} evolved into **{new_sp.name if new_sp else cond.to_name}**!")
            except Exception:
                pass

    if new_moves or cond:
        spawn_task(_after_level_up())


async def maybe_trigger_trade_evolution(bot, pokemon_id: int, partner_species_id: int | None = None) -> None:
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    cond = await check_trade_evolution(p, partner_species_id)
    if not cond:
        return

    async def _do_evolve():
        old_name = pokedisplay(p)
        if cond.held_item:
            await repository.set_held_item(pokemon_id, None)
        await evolve_pokemon(bot, pokemon_id, cond.to_id)
        new_sp = get_species_repo().get(cond.to_id)
        new_name = new_sp.name if new_sp else cond.to_name
        try:
            user = bot.get_user(p["owner_id"]) or await bot.fetch_user(p["owner_id"])
            await user.send(f"✨ {old_name} evolved into **{new_name}** through the magic of trading!")
        except Exception:
            pass

    spawn_task(_do_evolve())


async def _offer_move_learn(bot, pokemon_id: int, owner_id: int, move_name: str) -> bool:
    p = await repository.get_pokemon(pokemon_id)
    if not p or p["owner_id"] != owner_id:
        return False

    summary = move_summary(move_name)
    moves = loads(p.get("moves") or "[]")
    if any(m["name"] == move_name for m in moves):
        return False

    if len(moves) < 4:
        moves.append({"name": move_name, "pp": summary["pp"], "max_pp": summary["pp"]})
        await repository.set_pokemon_moves(pokemon_id, moves)
        await sync_keldeo_form(pokemon_id)
        try:
            user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
            await user.send(f"{pokedisplay(p)} learned **{summary['display_name']}**!")
        except Exception:
            pass
        return True

    try:
        user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
        name = pokedisplay_naked(p)
        view = MoveLearningView(pokemon_id, name, moves, move_name, summary, require_max_pp=False)
        await user.send(
            content=f"**{name}** wants to learn **{summary['display_name']}**, but already knows 4 moves. "
            "Which one should be forgotten?",
            view=view)
        await view.wait()
        return view.learned
    except Exception:
        pass
    return False


async def try_spawn_shedinja(bot, nincada_before: dict) -> None:
    owner_id = nincada_before["owner_id"]
    if not get_species_repo().get(292):
        return
    if await repository.get_item_qty(owner_id, "Poké Ball") <= 0:
        return
    if len(await repository.get_team_slots(owner_id)) >= 6:
        return

    await repository.add_item(owner_id, "Poké Ball", -1)

    ivs = repository.parse_ivs(nincada_before.get("ivs"))
    moves = loads(nincada_before.get("moves") or "[]")
    initial_moves = None
    if moves:
        initial_moves = [MoveSlot(**m) for m in moves]
    shiny = bool(nincada_before["shiny"])
    pid = await repository.add_pokemon(
        owner_id, 292, nincada_before["level"], ivs, nincada_before.get("nature") or "Hardy",
        shiny=shiny, caught_guild_id=nincada_before.get("caught_guild_id"), ball_type="Poké Ball",
        initial_moves=initial_moves, ability="wonder-guard", gender="genderless")
    await repository.set_pokemon_original_trainer(pid, nincada_before.get("original_trainer_id", owner_id))

    await auto_add_to_team(owner_id, pid)

    dex = await repository.get_pokedex_seen(owner_id)
    if 292 not in dex:
        dex.add(292)
        await repository.set_pokedex_seen(owner_id, dex)
        await check_and_notify_milestones(bot, owner_id, dex)

    try:
        user = bot.get_user(owner_id) or await bot.fetch_user(owner_id)
        await user.send(
            f"A Poké Ball trembled just as your **{species_emoji(290, shiny)} Nincada** evolved...\n"
            f"**{species_emoji(292, shiny)} Shedinja** appeared, leaving behind an empty shell!")
    except Exception:
        pass


async def evolve_pokemon(bot, pokemon_id: int, to_species_id: int) -> None:
    species_repo = get_species_repo()
    new_sp: Species | None = species_repo.get(to_species_id)
    if not new_sp:
        return
    p = await repository.get_pokemon(pokemon_id)
    if not p:
        return
    old_sp = species_repo.get(p["species_id"])

    old_max = pokemon_max_hp(p, old_sp) if old_sp else p.get("current_hp") or 1
    new_max = pokemon_max_hp(p, new_sp)
    hp_gain = max(0, new_max - old_max)
    cur_hp = p.get("current_hp")
    new_hp = (cur_hp + hp_gain) if (cur_hp is not None and not p.get("fainted_at") and cur_hp > 0) else cur_hp

    old_abilities = old_sp.abilities if old_sp else ()
    new_abilities = new_sp.abilities
    cur_entry = next((a for a in old_abilities if a.name == p.get("ability")), None)
    if cur_entry and new_abilities:
        same_slot = [a for a in new_abilities if a.is_hidden == cur_entry.is_hidden]
        if same_slot:
            old_same = [a for a in old_abilities if a.is_hidden == cur_entry.is_hidden]
            idx = old_same.index(cur_entry) if cur_entry in old_same else 0
            new_ability = same_slot[min(idx, len(same_slot) - 1)].name
        else:
            new_ability = pick_ability(new_sp)
    else:
        new_ability = pick_ability(new_sp)

    existing = loads(p.get("moves") or "[]")
    if existing:
        new_moves = existing
    else:
        new_moves = [
            {"name": m.name, "pp": m.pp, "max_pp": m.max_pp}
            for m in roll_initial_moveset(to_species_id, p["level"])
        ]
    await repository.evolve_pokemon_row(pokemon_id, to_species_id, new_moves, new_hp, new_ability)

    known = {m["name"] for m in new_moves}
    learnset = get_learnsets().get(to_species_id)
    new_move_names = [
        mv for mv in learnset.moves_at_or_below(p["level"]) if mv not in known
    ] + [mv for mv in learnset.moves_at_exactly(0) if mv not in known]

    if new_move_names:
        async def _teach_evolution_moves(names: list[str]):
            for mv_name in names:
                await _offer_move_learn(bot, pokemon_id, p["owner_id"], mv_name)

        spawn_task(_teach_evolution_moves(new_move_names))

    owner_id = p["owner_id"]
    dex = await repository.get_pokedex_seen(owner_id)
    if to_species_id not in dex:
        dex.add(to_species_id)
        await repository.set_pokedex_seen(owner_id, dex)
        await check_and_notify_milestones(bot, owner_id, dex)

    if p["species_id"] == 290 and to_species_id == 291:
        spawn_task(try_spawn_shedinja(bot, p))
