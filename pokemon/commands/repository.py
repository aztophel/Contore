from __future__ import annotations

from datetime import datetime, timedelta
from json import JSONDecodeError, dumps, loads

from cogs.achievements import check_automated_achievements
from core.db import db_set_progress

from pokemon.battle.gimmick_data import default_tera_type, roll_tera_type
from pokemon.commands import leveling, moveset, spawning
from pokemon.commands._db import affected, pool
from pokemon.commands.leveling import level_from_xp
from pokemon.dex.species import Species, get_default_repository as get_species_repo, resolve_form_change
from pokemon.dex.stat_keys import CANONICAL_STAT, STAT_KEYS

_FRIENDSHIP_RESTORE_WEEKS = 4


def parse_ivs(raw: str | dict | None) -> dict[str, int]:
    if isinstance(raw, str):
        try:
            d = loads(raw)
        except (JSONDecodeError, TypeError):
            d = {}
    elif isinstance(raw, dict):
        d = raw
    else:
        d = {}
    d = {CANONICAL_STAT.get(k, k): v for k, v in d.items()}
    return {k: int(d.get(k, 31)) for k in STAT_KEYS}


def parse_evs(raw: str | dict | None) -> dict[str, int]:
    if isinstance(raw, str):
        try:
            d = loads(raw)
        except (JSONDecodeError, TypeError):
            d = {}
    elif isinstance(raw, dict):
        d = raw
    else:
        d = {}
    d = { CANONICAL_STAT.get(k, k): v for k, v in d.items() }
    return { k: int(d.get(k, 0)) for k in STAT_KEYS }


async def get_pokemon_config(guild_id: int) -> dict:
    p = await pool()
    row = await p.fetchrow("SELECT * FROM pokemon_config WHERE guild_id=$1", guild_id)
    if not row:
        return {
            "enabled": False, "spawn_channel": None, "spawn_min": 15, "spawn_chance": 0.005,
            "catch_xp": 25, "generation": 6, "dex_cap_generation": None, "restrict_mode": "spawn_only"
        }
    return dict(row)


async def save_pokemon_config(guild_id: int, cfg: dict) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_config"
        "(guild_id, enabled, spawn_channel, spawn_min, spawn_chance, catch_xp,"
        " generation, dex_cap_generation, restrict_mode) "
        "VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (guild_id) DO UPDATE SET "
        "enabled=excluded.enabled, spawn_channel=excluded.spawn_channel, spawn_min=excluded.spawn_min, "
        "spawn_chance=excluded.spawn_chance, catch_xp=excluded.catch_xp, generation=excluded.generation, "
        "dex_cap_generation=excluded.dex_cap_generation, restrict_mode=excluded.restrict_mode",
        guild_id, int(cfg["enabled"]), cfg.get("spawn_channel"), cfg["spawn_min"], cfg["spawn_chance"],
        cfg["catch_xp"], cfg.get("generation", 6), cfg.get("dex_cap_generation"),
        cfg.get("restrict_mode", "spawn_only")
    )


async def add_pokemon(
    owner_id: int,
    species_id: int,
    level: int,
    ivs: dict[str, int],
    nature: str,
    *,
    shiny: bool = False,
    caught_guild_id: int | None = None,
    ball_type: str = "Poké Ball",
    initial_moves: list[moveset.MoveSlot] | None = None,
    ability: str = "",
    gender: str | None = None,
    form: str | None = None,
    held_item: str | None = None,
    friendship: int | None = None,
    tera_type: str | None = None
) -> int:
    species: Species | None = get_species_repo().get(species_id)

    if initial_moves is None:
        initial_moves = moveset.roll_initial_moveset(species_id, level)
    if not ability:
        ability = spawning.pick_ability(species) if species else ""
    if gender is None:
        gender = spawning.roll_gender(species) if species else "genderless"
    if friendship is None:
        friendship = species.base_friendship if species else 70
    if tera_type is None and species is not None:
        tera_type = roll_tera_type(species, form)
    growth_rate = species.growth_rate if species else "medium"
    initial_xp = leveling.total_xp_for_level(level, growth_rate)

    moves_json = dumps([{"name": m.name, "pp": m.pp, "max_pp": m.max_pp} for m in initial_moves])

    p = await pool()
    return await p.fetchval(
        "INSERT INTO pokemon_owned"
        "(owner_id, original_trainer_id, species_id, form, gender, level, xp, ivs, evs, nature, shiny,"
        " friendship, caught_at, caught_guild_id, ball_type, moves, ability, held_item, pp_reset_at, tera_type)"
        " VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20) RETURNING id",
        owner_id, owner_id, species_id, form, gender, level, initial_xp, dumps(ivs), "{}", nature,
        int(shiny), friendship, datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
        caught_guild_id, ball_type, moves_json, ability, held_item, datetime.now().isoformat(), tera_type
    )


async def get_pokemon(pokemon_id: int) -> dict | None:
    p = await pool()
    row = await p.fetchrow("SELECT * FROM pokemon_owned WHERE id=$1", pokemon_id)
    return dict(row) if row else None


async def get_user_pokemon(owner_id: int) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT po.* FROM pokemon_owned po "
        "WHERE po.owner_id = $1 "
        "  AND NOT EXISTS (SELECT 1 FROM pokemon_fused pf WHERE pf.partner_id = po.id) "
        "  AND NOT EXISTS (SELECT 1 FROM pokemon_gts_listings gl WHERE gl.pokemon_id = po.id AND gl.status = 'active') "
        "ORDER BY po.favorite DESC, po.id DESC", owner_id
    )
    return [dict(r) for r in rows]


async def pokemon_is_gts_listed(pokemon_id: int) -> bool:
    p = await pool()
    row = await p.fetchrow("SELECT 1 FROM pokemon_gts_listings WHERE pokemon_id=$1 AND status='active'", pokemon_id)
    return row is not None


async def delete_pokemon(pokemon_id: int, owner_id: int) -> bool:
    p = await pool()
    status = await p.execute("DELETE FROM pokemon_owned WHERE id=$1 AND owner_id=$2", pokemon_id, owner_id)
    return affected(status) > 0


async def set_pokemon_nickname(pokemon_id: int, owner_id: int, nickname: str | None) -> bool:
    p = await pool()
    status = await p.execute("UPDATE pokemon_owned SET nickname=$1 WHERE id=$2 AND owner_id=$3", nickname, pokemon_id, owner_id)
    return affected(status) > 0


async def set_pokemon_favorite(owner_id: int, pokemon_id: int) -> bool:
    p = await pool()
    async with p.acquire() as conn, conn.transaction():
        await conn.execute("UPDATE pokemon_owned SET favorite=0 WHERE owner_id=$1", owner_id)
        status = await conn.execute("UPDATE pokemon_owned SET favorite=1 WHERE id=$1 AND owner_id=$2", pokemon_id, owner_id)
    return affected(status) > 0


async def mark_left_team(pokemon_id: int) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET team_left_at=$1 WHERE id=$2 AND team_left_at IS NULL",
        datetime.now().isoformat(), pokemon_id
    )


async def mark_rejoined_team(pokemon_id: int) -> None:
    p = await pool()
    row = await p.fetchrow(
        "SELECT team_left_at, hurt_at, fainted_at, pp_reset_at FROM pokemon_owned WHERE id=$1", pokemon_id)
    if not row or not row["team_left_at"]:
        return
    left = datetime.fromisoformat(row["team_left_at"])
    elapsed = datetime.now() - left
    sets, vals = ["team_left_at=NULL"], []
    for col in ("hurt_at", "fainted_at", "pp_reset_at"):
        ts = row[col]
        if ts:
            vals.append((datetime.fromisoformat(ts) + elapsed).isoformat())
            sets.append(f"{col}=${len(vals)}")
    vals.append(pokemon_id)
    await p.execute(f"UPDATE pokemon_owned SET {', '.join(sets)} WHERE id=${len(vals)}", *vals)


async def transfer_pokemon(pokemon_id: int, from_id: int, to_id: int) -> bool:
    p = await pool()
    status = await p.execute(
        "UPDATE pokemon_owned SET owner_id=$1, favorite=0 WHERE id=$2 AND owner_id=$3",
        to_id, pokemon_id, from_id
    )
    ok = affected(status) > 0
    if ok:
        await set_trainer_flag(from_id, "has_traded_away", True)
        await remove_from_team(from_id, pokemon_id)
    return ok


class _Rollback(Exception):
    def __init__(self, reason: str):
        self.reason = reason


async def _give_pokemon(conn, pokemon_id: int, from_id: int, to_id: int) -> None:
    status = await conn.execute(
        "UPDATE pokemon_owned SET owner_id=$1, favorite=0 WHERE id=$2 AND owner_id=$3", to_id, pokemon_id, from_id
    )
    if affected(status) == 0:
        raise _Rollback("unavailable")
    await conn.execute(
        "INSERT INTO pokemon_trainer(user_id, has_traded_away) VALUES($1,1) "
        "ON CONFLICT (user_id) DO UPDATE SET has_traded_away=1", from_id
    )
    left = await conn.execute("DELETE FROM pokemon_team_members WHERE user_id=$1 AND pokemon_id=$2", from_id, pokemon_id)
    if affected(left) > 0:
        await conn.execute(
            "UPDATE pokemon_owned SET team_left_at=$1 WHERE id=$2 AND team_left_at IS NULL",
            datetime.now().isoformat(), pokemon_id
        )


async def swap_pokemon(first_id: int, first_owner: int, second_id: int, second_owner: int) -> bool:
    p = await pool()
    try:
        async with p.acquire() as conn, conn.transaction():
            await _give_pokemon(conn, first_id, first_owner, second_owner)
            await _give_pokemon(conn, second_id, second_owner, first_owner)
    except _Rollback:
        return False
    return True


async def settle_gts(listing_id: int, buyer_id: int, offered_id: int | None, money: int | None) -> tuple[str, int | None]:
    p = await pool()
    try:
        async with p.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "UPDATE pokemon_gts_listings SET status='fulfilled', fulfilled_by=$2, fulfilled_at=$3 "
                "WHERE id=$1 AND status='active' RETURNING lister_id, pokemon_id",
                listing_id, buyer_id, datetime.now().isoformat()
            )
            if row is None:
                raise _Rollback("closed")
            lister_id = row["lister_id"]
            await _give_pokemon(conn, row["pokemon_id"], lister_id, buyer_id)
            if offered_id is not None:
                try:
                    await _give_pokemon(conn, offered_id, buyer_id, lister_id)
                except _Rollback:
                    raise _Rollback("offer_unavailable")
            if money:
                paid = await conn.execute(
                    "UPDATE pokedollars SET amount = amount - $2 WHERE user_id=$1 AND amount >= $2", buyer_id, money
                )
                if affected(paid) == 0:
                    raise _Rollback("no_money")
                await conn.execute(
                    "INSERT INTO pokedollars(user_id, amount) VALUES($1,$2) "
                    "ON CONFLICT (user_id) DO UPDATE SET amount = pokedollars.amount + $2", lister_id, money
                )
    except _Rollback as r:
        return r.reason, None
    return "ok", lister_id


async def get_pokedex_seen(user_id: int) -> set[int]:
    p = await pool()
    row = await p.fetchrow("SELECT dex_seen FROM pokemon_trainer WHERE user_id=$1", user_id)
    return set(loads(row["dex_seen"])) if row else set()


async def set_pokedex_seen(user_id: int, seen: set[int]) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_trainer(user_id, dex_seen) VALUES($1,$2) "
        "ON CONFLICT (user_id) DO UPDATE SET dex_seen=excluded.dex_seen",
        user_id, dumps(list(seen))
    )


async def get_pokemon_leaderboard(user_ids: list[int]) -> list[tuple[int, int, int]]:
    if not user_ids:
        return []
    p = await pool()
    rows = await p.fetch(
        "SELECT owner_id, COUNT(*) as total, SUM(shiny) as shinies FROM pokemon_owned "
        "WHERE owner_id = ANY($1::bigint[]) GROUP BY owner_id ORDER BY total DESC", user_ids)
    return [(r["owner_id"], r["total"], r["shinies"] or 0) for r in rows]


async def record_duel_result(winner_ids: list[int], loser_ids: list[int]) -> None:
    p = await pool()
    async with p.acquire() as conn, conn.transaction():
        for uid in winner_ids:
            await conn.execute(
                "INSERT INTO pokemon_trainer(user_id, duel_wins) VALUES($1,1) "
                "ON CONFLICT (user_id) DO UPDATE SET duel_wins=pokemon_trainer.duel_wins+1", uid
            )
        for uid in loser_ids:
            await conn.execute(
                "INSERT INTO pokemon_trainer(user_id, duel_losses) VALUES($1,1) "
                "ON CONFLICT (user_id) DO UPDATE SET duel_losses=pokemon_trainer.duel_losses+1", uid
            )


async def get_duel_record(user_id: int) -> tuple[int, int]:
    p = await pool()
    row = await p.fetchrow("SELECT duel_wins, duel_losses FROM pokemon_trainer WHERE user_id=$1", user_id)
    return (row["duel_wins"], row["duel_losses"]) if row else (0, 0)


async def get_duel_leaderboard(user_ids: list[int]) -> list[tuple[int, int, int]]:
    if not user_ids:
        return []
    p = await pool()
    rows = await p.fetch(
        "SELECT user_id, duel_wins, duel_losses FROM pokemon_trainer WHERE user_id = ANY($1::bigint[])",
        user_ids
    )
    return [(r["user_id"], r["duel_wins"], r["duel_losses"]) for r in rows]


async def set_pokemon_moves(pokemon_id: int, moves: list[dict]) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET moves=$1 WHERE id=$2", dumps(moves), pokemon_id)


async def set_pokemon_form(pokemon_id: int, form: str | None) -> None:
    p = await pool()
    row = await p.fetchrow("SELECT species_id, form, ability, ability_before_form FROM pokemon_owned WHERE id=$1", pokemon_id)
    if row is None or row["form"] == form:
        return
    species = get_species_repo().get(row["species_id"])
    ability, remembered = (row["ability"], row["ability_before_form"]) if species is None else \
        resolve_form_change(species, row["form"], form, row["ability"], row["ability_before_form"])
    await p.execute("UPDATE pokemon_owned SET form=$1, ability=$2, ability_before_form=$3 WHERE id=$4", form, ability, remembered, pokemon_id)


async def set_pokemon_ivs(pokemon_id: int, ivs: dict) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET ivs=$1 WHERE id=$2", dumps(ivs), pokemon_id)


async def set_pokemon_evs(pokemon_id: int, evs: dict) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET evs=$1 WHERE id=$2", dumps(evs), pokemon_id)


async def set_pokemon_nature(pokemon_id: int, nature: str) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET nature=$1 WHERE id=$2", nature, pokemon_id)


async def set_pokemon_tera_type(pokemon_id: int, tera_type: str) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET tera_type=$1 WHERE id=$2", tera_type, pokemon_id)


async def set_pokemon_dynamax_level(pokemon_id: int, level: int) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET dynamax_level=$1 WHERE id=$2", level, pokemon_id)


async def set_pokemon_gigantamax(pokemon_id: int, factor: bool) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET gigantamax=$1 WHERE id=$2", int(factor), pokemon_id)


async def backfill_tera_types() -> int:
    p = await pool()
    rows = await p.fetch("SELECT id, species_id, form FROM pokemon_owned WHERE tera_type IS NULL")
    if not rows:
        return 0
    species_repo = get_species_repo()
    updates: list[tuple[str, int]] = []
    for r in rows:
        species = species_repo.get(r["species_id"])
        tera = default_tera_type(species, r["form"], r["id"]) if species else None
        if tera:
            updates.append((tera, r["id"]))
    if updates:
        await p.executemany("UPDATE pokemon_owned SET tera_type=$1 WHERE id=$2", updates)
    return len(updates)


async def set_pokemon_ability(pokemon_id: int, ability: str) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET ability=$1 WHERE id=$2", ability, pokemon_id)


async def set_pokemon_xp_level(pokemon_id: int, xp: float, level: int) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET xp=$1, level=$2 WHERE id=$3", xp, level, pokemon_id)


async def evolve_pokemon_row(
    pokemon_id: int, to_species_id: int, moves: list[dict], current_hp: int | None, ability: str, *, form: str | None = None
) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET species_id=$1, moves=$2, current_hp=$3, ability=$4, form=$5 WHERE id=$6",
        to_species_id, dumps(moves), current_hp, ability, form, pokemon_id
    )


async def set_pokemon_battle_state(
    pokemon_id: int, current_hp: int, hurt_at: str | None, fainted_at: str | None, status: str | None
) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET current_hp=$1, hurt_at=$2, fainted_at=$3, status_cond=$4 WHERE id=$5",
        current_hp, hurt_at, fainted_at, status, pokemon_id
    )


async def set_pokemon_fainted(pokemon_id: int, fainted_at: str) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET fainted_at=$1, current_hp=0 WHERE id=$2", fainted_at, pokemon_id)


async def set_pokemon_held_and_cosmetic(
    pokemon_id: int, cosmetic_species_id: int | None, cosmetic_form: str | None
) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET held_item=NULL, cosmetic_species_id=$1, cosmetic_form=$2 WHERE id=$3",
        cosmetic_species_id, cosmetic_form, pokemon_id
    )


async def add_egg(
    owner_id: int, parent_a: int | None, parent_b: int | None, species_id: int, ivs: dict,
    form: str | None, moves: list[dict], created_at: str, hatch_at: str, ball_type: str,
    nature: str, ability: str, hatch_guild_id: int | None,
) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_eggs(owner_id, parent_a, parent_b, species_id, ivs, form, moves, "
        "created_at, hatch_at, ball_type, nature, ability, hatch_guild_id) "
        "VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)",
        owner_id, parent_a, parent_b, species_id, dumps(ivs), form, dumps(moves),
        created_at, hatch_at, ball_type, nature, ability, hatch_guild_id
    )


async def get_due_eggs(now_iso: str) -> list[dict]:
    p = await pool()
    rows = await p.fetch("SELECT * FROM pokemon_eggs WHERE hatch_at <= $1", now_iso)
    return [dict(r) for r in rows]


async def delete_egg(egg_id: int) -> None:
    p = await pool()
    await p.execute("DELETE FROM pokemon_eggs WHERE id=$1", egg_id)


async def get_user_eggs(user_id: int) -> list[dict]:
    p = await pool()
    rows = await p.fetch("SELECT * FROM pokemon_eggs WHERE owner_id=$1 ORDER BY hatch_at", user_id)
    return [dict(r) for r in rows]


async def set_pokemon_hp_status(pokemon_id: int, current_hp: int, status: str | None) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET current_hp=$1, status_cond=$2 WHERE id=$3", current_hp, status, pokemon_id)


async def revive_pokemon(pokemon_id: int, new_hp: int | None) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET fainted_at=NULL, current_hp=$1, status_cond=NULL WHERE id=$2",
        new_hp, pokemon_id
    )


async def set_pokemon_original_trainer(pokemon_id: int, trainer_id: int) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET original_trainer_id=$1 WHERE id=$2", trainer_id, pokemon_id)


async def set_pokemon_current_hp(pokemon_id: int, current_hp: int) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET current_hp=$1 WHERE id=$2", current_hp, pokemon_id)


async def award_pokemon_xp(pokemon_id: int, amount: int) -> tuple[int, int]:
    p = await pool()
    row = await p.fetchrow("SELECT xp, level, species_id FROM pokemon_owned WHERE id=$1", pokemon_id)
    if row is None:
        return 0, 0
    species = get_species_repo().get(row["species_id"])
    growth_rate = species.growth_rate if species else "medium"
    new_xp = row["xp"] + amount
    old_level = row["level"]
    new_level = min(100, max(old_level, level_from_xp(new_xp, growth_rate)))
    await p.execute("UPDATE pokemon_owned SET xp=$1, level=$2 WHERE id=$3", new_xp, new_level, pokemon_id)
    return old_level, new_level


async def get_item_qties(user_id: int) -> dict[str, int]:
    p = await pool()
    rows = await p.fetch("SELECT item, qty FROM pokemon_items WHERE user_id=$1", user_id)
    return {row["item"]: row["qty"] for row in rows}


async def get_item_qty(user_id: int, item: str) -> int:
    p = await pool()
    row = await p.fetchrow("SELECT qty FROM pokemon_items WHERE user_id=$1 AND item=$2", user_id, item)
    return row["qty"] if row else 0


class _InsufficientItems(Exception):
    pass


async def add_item(user_id: int, item: str, delta: int) -> None:
    """Change an item count atomically (concurrent calls no longer overwrite each other); never goes below zero."""
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_items(user_id, item, qty) VALUES($1,$2,GREATEST(0,$3)) "
        "ON CONFLICT (user_id, item) DO UPDATE SET qty = GREATEST(0, pokemon_items.qty + $3)", user_id, item, delta
    )


async def consume_item(user_id: int, item: str, qty: int = 1) -> bool:
    """Take `qty` of an item only if the user has that many; the check and the decrement are a single statement."""
    p = await pool()
    status = await p.execute(
        "UPDATE pokemon_items SET qty = qty - $3 WHERE user_id=$1 AND item=$2 AND qty >= $3", user_id, item, qty
    )
    return affected(status) > 0


async def consume_items(user_id: int, items: dict[str, int]) -> bool:
    """All-or-nothing version of consume_item for several items at once."""
    p = await pool()
    try:
        async with p.acquire() as conn, conn.transaction():
            for item, qty in items.items():
                status = await conn.execute(
                    "UPDATE pokemon_items SET qty = qty - $3 WHERE user_id=$1 AND item=$2 AND qty >= $3", user_id, item, qty
                )
                if affected(status) == 0:
                    raise _InsufficientItems
    except _InsufficientItems:
        return False
    return True


async def set_held_item(pokemon_id: int, item: str | None) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET held_item=$1 WHERE id=$2", item, pokemon_id)


async def get_contore_first_winner() -> int | None:
    p = await pool()
    row = await p.fetchrow("SELECT user_id FROM pokemon_trainer WHERE beaten_contore=1 LIMIT 1")
    return row["user_id"] if row else None


async def claim_contore_first_win(user_id: int) -> bool:
    p = await pool()
    await p.execute("INSERT INTO pokemon_trainer(user_id) VALUES($1) ON CONFLICT (user_id) DO NOTHING", user_id)
    status = await p.execute("UPDATE pokemon_trainer SET beaten_contore=1 WHERE user_id=$1 AND beaten_contore=0", user_id)
    return affected(status) > 0


async def get_pokemon_trainer_flags(user_id: int) -> dict:
    p = await pool()
    row = await p.fetchrow(
        "SELECT has_legendary, has_mythical, has_traded_away, beaten_contore FROM pokemon_trainer WHERE user_id=$1",
        user_id
    )
    if not row:
        await p.execute("INSERT INTO pokemon_trainer(user_id) VALUES($1) ON CONFLICT DO NOTHING", user_id)
        return { "has_legendary": False, "has_mythical": False, "has_traded_away": False, "beaten_contore": False }
    return {
        "has_legendary": bool(row["has_legendary"]), "has_mythical": bool(row["has_mythical"]),
        "has_traded_away": bool(row["has_traded_away"]), "beaten_contore": bool(row["beaten_contore"])
    }


async def set_trainer_flag(user_id: int, flag: str, value: bool) -> None:
    p = await pool()
    await p.execute(
        f"INSERT INTO pokemon_trainer(user_id, {flag}) VALUES($1,$2) "
        f"ON CONFLICT (user_id) DO UPDATE SET {flag}=excluded.{flag}", user_id, int(value)
    )


async def get_pokedollars(user_id: int) -> int:
    p = await pool()
    row = await p.fetchrow("SELECT amount FROM pokedollars WHERE user_id=$1", user_id)
    return row["amount"] if row else 0


async def spend_pokedollars(user_id: int, amount: int) -> bool:
    """Deduct money only if the balance covers it; the check and the deduction are a single statement."""
    if amount <= 0:
        return True
    p = await pool()
    status = await p.execute("UPDATE pokedollars SET amount = amount - $2 WHERE user_id=$1 AND amount >= $2", user_id, amount)
    return affected(status) > 0


async def add_pokedollars(user_id: int, amount: int) -> int:
    p = await pool()
    return await p.fetchval(
        "INSERT INTO pokedollars(user_id, amount) VALUES($1, GREATEST(0, $2)) "
        "ON CONFLICT (user_id) DO UPDATE SET amount = GREATEST(0, pokedollars.amount + $2) "
        "RETURNING amount", user_id, amount
    )


async def has_caught_legendary_species(user_id: int, species_id: int) -> bool:
    p = await pool()
    row = await p.fetchrow("SELECT 1 FROM legendary_catches WHERE user_id=$1 AND species_id=$2", user_id, species_id)
    return bool(row)


async def record_legendary_catch(user_id: int, species_id: int) -> None:
    p = await pool()
    await p.execute("INSERT INTO legendary_catches VALUES($1,$2) ON CONFLICT DO NOTHING", user_id, species_id)


async def set_pokemon_friendship(pokemon_id: int, friendship: int) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_owned SET friendship=$1 WHERE id=$2", friendship, pokemon_id)


async def adjust_friendship(pokemon_id: int, delta: int) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET friendship = GREATEST(0, LEAST(255, friendship + $1)) WHERE id=$2",
        delta, pokemon_id
    )


async def set_starter(user_id: int, species_id: int, chosen_at: str) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_starters(user_id, species_id, chosen_at) VALUES($1,$2,$3) "
        "ON CONFLICT (user_id) DO NOTHING", user_id, species_id, chosen_at
    )


async def has_starter(user_id: int) -> bool:
    p = await pool()
    row = await p.fetchrow("SELECT 1 FROM pokemon_starters WHERE user_id=$1", user_id)
    return bool(row)


async def delete_starter(user_id: int) -> bool:
    p = await pool()
    status = await p.execute("DELETE FROM pokemon_starters WHERE user_id=$1", user_id)
    return affected(status) > 0


async def has_item(user_id: int, item_name: str, *, exclude_pokemon_id: int | None = None) -> bool:
    p = await pool()
    bag_qty = await get_item_qty(user_id, item_name)
    if exclude_pokemon_id is not None:
        row = await p.fetchrow(
            "SELECT COUNT(*) AS c FROM pokemon_owned WHERE owner_id=$1 AND held_item=$2 AND id!=$3",
            user_id, item_name, exclude_pokemon_id
        )
    else:
        row = await p.fetchrow("SELECT COUNT(*) AS c FROM pokemon_owned WHERE owner_id=$1 AND held_item=$2", user_id, item_name)
    return bag_qty + (row["c"] if row else 0) > 0


async def get_dex_milestones(user_id: int) -> set[int]:
    p = await pool()
    row = await p.fetchrow("SELECT dex_milestones FROM pokemon_trainer WHERE user_id=$1", user_id)
    return set(loads(row["dex_milestones"])) if row and row["dex_milestones"] else set()


async def set_dex_milestones(user_id: int, milestones: set[int]) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_trainer(user_id, dex_milestones) VALUES($1,$2) "
        "ON CONFLICT (user_id) DO UPDATE SET dex_milestones=excluded.dex_milestones",
        user_id, dumps(list(milestones))
    )


async def get_notify_prefs(user_id: int) -> dict:
    p = await pool()
    row = await p.fetchrow("SELECT notify_hunt, notify_breed FROM pokemon_trainer WHERE user_id=$1", user_id)
    return { "notify_hunt": bool(row["notify_hunt"]), "notify_breed": bool(row["notify_breed"]) } \
        if row else { "notify_hunt": False, "notify_breed": False }


async def set_notify_pref(user_id: int, field: str, value: bool) -> None:
    p = await pool()
    await p.execute(
        f"INSERT INTO pokemon_trainer(user_id, {field}) VALUES($1,$2) "
        f"ON CONFLICT (user_id) DO UPDATE SET {field}=excluded.{field}", user_id, int(value)
    )


async def fuse_partner(kyurem_id: int, partner_id: int) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_fused VALUES($1,$2) ON CONFLICT (kyurem_id) DO UPDATE SET partner_id=excluded.partner_id",
        kyurem_id, partner_id
    )


async def unfuse_partner(kyurem_id: int) -> int | None:
    p = await pool()
    row = await p.fetchrow("SELECT partner_id FROM pokemon_fused WHERE kyurem_id=$1", kyurem_id)
    if row:
        await p.execute("DELETE FROM pokemon_fused WHERE kyurem_id=$1", kyurem_id)
        return row["partner_id"]
    return None


async def set_hurt_at(pokemon_id: int, hurt_at: datetime | None) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET hurt_at=$1 WHERE id=$2",
        hurt_at.strftime("%Y-%m-%d %H:%M:%S.%f") if hurt_at else None, pokemon_id
    )


async def set_pp_reset(pokemon_id: int, reset_at: datetime | None) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET pp_reset_at=$1 WHERE id=$2",
        reset_at.strftime("%Y-%m-%d %H:%M:%S.%f") if reset_at else None, pokemon_id
    )


async def set_cosmetic_appearance(
    pokemon_id: int, owner_id: int, cosmetic_species_id: int | None, cosmetic_form: str | None
) -> bool:
    p = await pool()
    status = await p.execute(
        "UPDATE pokemon_owned SET cosmetic_species_id=$1, cosmetic_form=$2 WHERE id=$3 AND owner_id=$4",
        cosmetic_species_id, cosmetic_form, pokemon_id, owner_id
    )
    return affected(status) > 0


async def get_team_slots(user_id: int) -> list[int]:
    p = await pool()
    rows = await p.fetch("SELECT pokemon_id FROM pokemon_team_members WHERE user_id=$1 ORDER BY slot", user_id)
    return [r["pokemon_id"] for r in rows]


async def save_team_slots(user_id: int, slots: list[int]) -> None:
    p = await pool()
    async with p.acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM pokemon_team_members WHERE user_id=$1", user_id)
        if slots:
            await conn.executemany(
                "INSERT INTO pokemon_team_members(user_id, pokemon_id, slot) VALUES($1,$2,$3)",
                [(user_id, pid, i) for i, pid in enumerate(slots)]
            )


async def remove_from_team(user_id: int, pokemon_id: int) -> bool:
    p = await pool()
    status = await p.execute("DELETE FROM pokemon_team_members WHERE user_id=$1 AND pokemon_id=$2", user_id, pokemon_id)
    if affected(status) <= 0:
        return False
    await mark_left_team(pokemon_id)
    return True


async def get_hurt_team_pokemon(cutoff_iso: str) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT DISTINCT po.id, po.level, po.species_id, po.hurt_at FROM pokemon_owned po "
        "JOIN pokemon_team_members tm ON tm.pokemon_id = po.id "
        "WHERE po.hurt_at IS NOT NULL AND po.hurt_at <= $1 AND po.fainted_at IS NULL", cutoff_iso
    )
    return [dict(r) for r in rows]


async def get_pp_needing_team_pokemon(cutoff_iso: str) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT DISTINCT po.id, po.level, po.species_id, po.moves, po.pp_reset_at FROM pokemon_owned po "
        "JOIN pokemon_team_members tm ON tm.pokemon_id = po.id "
        "WHERE po.moves != '[]' AND (po.pp_reset_at IS NULL OR po.pp_reset_at <= $1)", cutoff_iso
    )
    return [dict(r) for r in rows]


async def get_fainted_team_pokemon(cutoff_iso: str) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT DISTINCT po.id, po.level, po.species_id, po.evs, po.ivs, po.fainted_at FROM pokemon_owned po "
        "JOIN pokemon_team_members tm ON tm.pokemon_id = po.id "
        "WHERE po.fainted_at IS NOT NULL AND po.fainted_at <= $1", cutoff_iso
    )
    return [dict(r) for r in rows]


async def bulk_heal(pokemon_ids: list[int]) -> None:
    if not pokemon_ids:
        return
    p = await pool()
    await p.execute(
        "UPDATE pokemon_owned SET current_hp=NULL, status_cond=NULL, fainted_at=NULL, hurt_at=NULL "
        "WHERE id = ANY($1::bigint[])", pokemon_ids
    )


async def bulk_reset_pp(rows: list[tuple[int, str]]) -> None:
    if not rows:
        return
    p = await pool()
    now_iso = datetime.now().isoformat()
    async with p.acquire() as conn, conn.transaction():
        await conn.executemany(
            "UPDATE pokemon_owned SET moves=$1, pp_reset_at=$2 WHERE id=$3",
            [(moves_json, now_iso, pid) for pid, moves_json in rows]
        )


async def bulk_revive(rows: list[tuple[int, int]]) -> None:
    if not rows:
        return
    p = await pool()
    now_iso = datetime.now().isoformat()
    async with p.acquire() as conn, conn.transaction():
        await conn.executemany(
            "UPDATE pokemon_owned SET fainted_at=NULL, status_cond=NULL, current_hp=$1, hurt_at=$2 WHERE id=$3",
            [(hp, now_iso, pid) for pid, hp in rows]
        )


async def save_team_preset(user_id: int, name: str, slots: list[int]) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_team_presets(user_id, name, slots) VALUES($1,$2,$3) "
        "ON CONFLICT (user_id, name) DO UPDATE SET slots=excluded.slots", user_id, name, dumps(slots)
    )


async def get_team_presets(user_id: int) -> dict[str, list[int]]:
    p = await pool()
    rows = await p.fetch("SELECT name, slots FROM pokemon_team_presets WHERE user_id=$1 ORDER BY name", user_id)
    return { r["name"]: loads(r["slots"]) for r in rows }


async def get_team_preset(user_id: int, name: str) -> list[int] | None:
    p = await pool()
    row = await p.fetchrow("SELECT slots FROM pokemon_team_presets WHERE user_id=$1 AND name=$2", user_id, name)
    return loads(row["slots"]) if row else None


async def delete_team_preset(user_id: int, name: str) -> bool:
    p = await pool()
    status = await p.execute("DELETE FROM pokemon_team_presets WHERE user_id=$1 AND name=$2", user_id, name)
    return affected(status) > 0


async def save_friendship_memory(pokemon_id: int, trainer_id: int, friendship: int) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_friendship_memory VALUES($1,$2,$3,$4) "
        "ON CONFLICT (pokemon_id, trainer_id) DO UPDATE SET friendship=excluded.friendship, stored_at=excluded.stored_at",
        pokemon_id, trainer_id, friendship, datetime.now().isoformat()
    )


async def get_friendship_memory(pokemon_id: int, trainer_id: int) -> int | None:
    p = await pool()
    row = await p.fetchrow(
        "SELECT friendship, stored_at FROM pokemon_friendship_memory WHERE pokemon_id=$1 AND trainer_id=$2",
        pokemon_id, trainer_id
    )
    if not row:
        return None
    cutoff = datetime.now() - timedelta(weeks=_FRIENDSHIP_RESTORE_WEEKS)
    return row["friendship"] if datetime.fromisoformat(row["stored_at"]) > cutoff else None


async def clear_friendship_memory(pokemon_id: int, trainer_id: int) -> None:
    p = await pool()
    await p.execute("DELETE FROM pokemon_friendship_memory WHERE pokemon_id=$1 AND trainer_id=$2", pokemon_id, trainer_id)


def listing_conditions(listing: dict) -> list[dict]:
    raw = listing.get("want_conditions")
    if not raw:
        return []
    try:
        conditions = loads(raw)
    except (JSONDecodeError, TypeError):
        return []
    return conditions or []


async def create_gts_listing(lister_id: int, pokemon_id: int, want_conditions: list[dict]) -> int:
    p = await pool()
    return await p.fetchval(
        "INSERT INTO pokemon_gts_listings(lister_id, pokemon_id, want_conditions, status, created_at) "
        "VALUES($1,$2,$3, 'active', $4) RETURNING id",
        lister_id, pokemon_id, dumps(want_conditions), datetime.now().isoformat()
    )


async def add_gts_condition(listing_id: int, condition: dict) -> bool:
    listing = await get_gts_listing(listing_id)
    if not listing or listing["status"] != "active":
        return False
    conditions = listing_conditions(listing)
    conditions.append(condition)
    p = await pool()
    await p.execute("UPDATE pokemon_gts_listings SET want_conditions=$1 WHERE id=$2", dumps(conditions), listing_id)
    return True


async def set_gts_conditions(listing_id: int, conditions: list[dict]) -> None:
    p = await pool()
    await p.execute("UPDATE pokemon_gts_listings SET want_conditions=$1 WHERE id=$2", dumps(conditions), listing_id)


async def get_gts_listing(listing_id: int) -> dict | None:
    p = await pool()
    row = await p.fetchrow("SELECT * FROM pokemon_gts_listings WHERE id=$1", listing_id)
    return dict(row) if row else None


async def get_gts_listings_by_lister(user_id: int) -> list[dict]:
    p = await pool()
    rows = await p.fetch("SELECT * FROM pokemon_gts_listings WHERE lister_id=$1", user_id)
    return [dict(r) for r in rows]


async def get_gts_listings_fulfilled_by(user_id: int) -> list[dict]:
    p = await pool()
    rows = await p.fetch("SELECT * FROM pokemon_gts_listings WHERE fulfilled_by=$1", user_id)
    return [dict(r) for r in rows]


async def get_active_gts_listings_page(
    *, limit: int = 25, before_created_at: str | None = None,
    species_id: int | None = None, nature: str | None = None,
    ability: str | None = None, gender: str | None = None,
    shiny: bool | None = None, exclude_lister_id: int | None = None
) -> list[dict]:
    conditions = ["gl.status = 'active'"]
    params: list = []

    def _p(v):
        params.append(v)
        return f"${len(params)}"

    if before_created_at:
        conditions.append(f"gl.created_at < {_p(before_created_at)}")
    if exclude_lister_id is not None:
        conditions.append(f"gl.lister_id != {_p(exclude_lister_id)}")
    if species_id is not None:
        conditions.append(f"po.species_id = {_p(species_id)}")
    if nature:
        conditions.append(f"po.nature = {_p(nature)}")
    if ability:
        conditions.append(f"po.ability = {_p(ability)}")
    if gender:
        conditions.append(f"po.gender = {_p(gender)}")
    if shiny is not None:
        conditions.append(f"po.shiny = {_p(int(shiny))}")

    where = " AND ".join(conditions)
    query = (
        "SELECT gl.* FROM pokemon_gts_listings gl "
        "JOIN pokemon_owned po ON po.id = gl.pokemon_id "
        f"WHERE {where} ORDER BY gl.created_at DESC LIMIT {_p(limit)}"
    )
    p = await pool()
    rows = await p.fetch(query, *params)
    return [dict(r) for r in rows]


async def get_pokemon_batch(pokemon_ids: list[int]) -> dict[int, dict]:
    if not pokemon_ids:
        return {}
    p = await pool()
    rows = await p.fetch("SELECT * FROM pokemon_owned WHERE id = ANY($1::bigint[])", list(pokemon_ids))
    return {r["id"]: dict(r) for r in rows}


async def get_user_gts_listings(user_id: int) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT * FROM pokemon_gts_listings WHERE lister_id=$1 AND status='active' ORDER BY created_at DESC",
        user_id
    )
    return [dict(r) for r in rows]


async def close_gts_listing(listing_id: int, status: str, fulfilled_by: int | None = None) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_gts_listings SET status=$1, fulfilled_by=$2, fulfilled_at=$3 WHERE id=$4",
        status, fulfilled_by, datetime.now().isoformat() if fulfilled_by else None, listing_id
    )


async def get_hunt_cooldown(user_id: int) -> float | None:
    p = await pool()
    row = await p.fetchrow("SELECT ready_at FROM pokemon_hunt_cooldowns WHERE user_id=$1", user_id)
    return datetime.fromisoformat(row["ready_at"]).timestamp() if row else None


async def set_hunt_cooldown(user_id: int, ready_at_ts: float) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_hunt_cooldowns(user_id, ready_at) VALUES($1,$2) "
        "ON CONFLICT (user_id) DO UPDATE SET ready_at=excluded.ready_at",
        user_id, datetime.fromtimestamp(ready_at_ts).isoformat()
    )


async def get_all_hunt_cooldowns() -> list[tuple[int, float]]:
    p = await pool()
    rows = await p.fetch("SELECT user_id, ready_at FROM pokemon_hunt_cooldowns")
    return [(r["user_id"], datetime.fromisoformat(r["ready_at"]).timestamp()) for r in rows]


async def get_breed_cooldown(pokemon_id: int) -> float | None:
    p = await pool()
    row = await p.fetchrow("SELECT ready_at FROM pokemon_breed_cooldowns WHERE pokemon_id=$1", pokemon_id)
    return datetime.fromisoformat(row["ready_at"]).timestamp() if row else None


async def set_breed_cooldown(pokemon_id: int, ready_at_ts: float) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_breed_cooldowns(pokemon_id, ready_at) VALUES($1,$2) "
        "ON CONFLICT (pokemon_id) DO UPDATE SET ready_at=excluded.ready_at",
        pokemon_id, datetime.fromtimestamp(ready_at_ts).isoformat()
    )


async def get_all_breed_cooldowns() -> list[tuple[int, int, float]]:
    p = await pool()
    rows = await p.fetch(
        "SELECT pc.pokemon_id, po.owner_id, pc.ready_at "
        "FROM pokemon_breed_cooldowns pc JOIN pokemon_owned po ON po.id = pc.pokemon_id"
    )
    return [(r["pokemon_id"], r["owner_id"], datetime.fromisoformat(r["ready_at"]).timestamp()) for r in rows]


async def get_boss_config(user_id: int) -> dict | None:
    p = await pool()
    row = await p.fetchrow("SELECT * FROM pokemon_boss_configs WHERE user_id=$1", user_id)
    return dict(row) if row else None


async def get_all_boss_user_ids() -> list[int]:
    p = await pool()
    rows = await p.fetch("SELECT user_id FROM pokemon_boss_configs")
    return [r["user_id"] for r in rows]


async def upsert_boss_config(
    user_id: int, *, display_name: str, accept_label: str, decline_label: str, challenge_line: str,
    configured_by: int, ai_goodness: float | None = None, ai_personality: str | None = None
) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_boss_configs"
        "(user_id, display_name, accept_label, decline_label, challenge_line, configured_by, configured_at, ai_goodness, ai_personality) "
        "VALUES($1,$2,$3,$4,$5,$6,$7,COALESCE($8::double precision, 1.0),COALESCE($9::text, 'balanced')) "
        "ON CONFLICT (user_id) DO UPDATE SET "
        "display_name=excluded.display_name, accept_label=excluded.accept_label, "
        "decline_label=excluded.decline_label, challenge_line=excluded.challenge_line, "
        "ai_goodness=COALESCE($8::double precision, pokemon_boss_configs.ai_goodness), "
        "ai_personality=COALESCE($9::text, pokemon_boss_configs.ai_personality)",
        user_id, display_name, accept_label, decline_label, challenge_line, configured_by,
        datetime.now().isoformat(), ai_goodness, ai_personality
    )


async def set_boss_ai(user_id: int, *, goodness: float | None, personality: str | None) -> bool:
    p = await pool()
    status = await p.execute(
        "UPDATE pokemon_boss_configs SET ai_goodness=COALESCE($2::double precision, ai_goodness), "
        "ai_personality=COALESCE($3::text, ai_personality) WHERE user_id=$1", user_id, goodness, personality
    )
    return affected(status) > 0


async def delete_boss_config(user_id: int) -> bool:
    p = await pool()
    status = await p.execute("DELETE FROM pokemon_boss_configs WHERE user_id=$1", user_id)
    return affected(status) > 0


async def get_boss_team_slots(user_id: int, generation: int = 0) -> list[dict]:
    p = await pool()
    rows = await p.fetch(
        "SELECT * FROM pokemon_boss_team_slots WHERE boss_user_id=$1 AND generation=$2 ORDER BY slot",
        user_id, generation
    )
    return [dict(r) for r in rows]


async def get_boss_team_generations(user_id: int) -> list[int]:
    p = await pool()
    rows = await p.fetch("SELECT DISTINCT generation FROM pokemon_boss_team_slots WHERE boss_user_id=$1 ORDER BY generation", user_id)
    return sorted({0, *(r["generation"] for r in rows)})


async def get_boss_team_slots_for_generation(user_id: int, server_generation: int | None) -> list[dict]:
    if server_generation:
        candidates = [g for g in await get_boss_team_generations(user_id) if 0 < g <= server_generation]
        if candidates:
            return await get_boss_team_slots(user_id, max(candidates))
    return await get_boss_team_slots(user_id, 0)


async def add_boss_team_slot(
    user_id: int, *, species_id: int, level: int, nickname: str | None, gender: str, moves: list[dict],
    held_item: str | None, nature: str, ability: str | None, evs: dict, ivs: dict, shiny: bool,
    tera_type: str | None = None, dynamax_level: int = 10, gigantamax: bool = False, generation: int = 0
) -> int:
    p = await pool()
    next_slot = await p.fetchval(
        "SELECT COALESCE(MAX(slot), -1) + 1 FROM pokemon_boss_team_slots WHERE boss_user_id=$1 AND generation=$2",
        user_id, generation
    )
    if next_slot >= 6:
        raise ValueError("A boss team can only have 6 Pokémon.")
    await p.execute(
        "INSERT INTO pokemon_boss_team_slots"
        "(boss_user_id, generation, slot, species_id, level, nickname, gender, moves, held_item, nature, ability,"
        " evs, ivs, shiny, tera_type, dynamax_level, gigantamax) "
        "VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17)",
        user_id, generation, next_slot, species_id, level, nickname, gender, dumps(moves), held_item, nature, ability,
        dumps(evs), dumps(ivs), shiny, tera_type, dynamax_level, int(gigantamax)
    )
    return next_slot


_BOSS_SLOT_COLUMNS = frozenset({
    "species_id", "level", "nickname", "gender", "moves", "held_item", "nature", "ability", "evs", "ivs", "shiny",
    "tera_type", "dynamax_level", "gigantamax"
})
_BOSS_SLOT_JSON_COLUMNS = frozenset({"moves", "evs", "ivs"})


async def update_boss_team_slot(user_id: int, slot: int, fields: dict, generation: int = 0) -> bool:
    unknown = fields.keys() - _BOSS_SLOT_COLUMNS
    if unknown or not fields:
        raise ValueError(f"Can't update boss slot columns: {sorted(unknown) or 'nothing to update'}")
    values = [dumps(v) if k in _BOSS_SLOT_JSON_COLUMNS else int(v) if k == "gigantamax" else v for k, v in fields.items()]
    assignments = ", ".join(f"{column}=${i}" for i, column in enumerate(fields, 1))
    n = len(fields)
    p = await pool()
    status = await p.execute(
        f"UPDATE pokemon_boss_team_slots SET {assignments} WHERE boss_user_id=${n + 1} AND generation=${n + 2} AND slot=${n + 3}",
        *values, user_id, generation, slot
    )
    return affected(status) > 0


async def remove_boss_team_slot(user_id: int, slot: int, generation: int = 0) -> bool:
    p = await pool()
    async with p.acquire() as conn, conn.transaction():
        status = await conn.execute(
            "DELETE FROM pokemon_boss_team_slots WHERE boss_user_id=$1 AND generation=$2 AND slot=$3",
            user_id, generation, slot
        )
        if affected(status) <= 0:
            return False
        remaining = await conn.fetch(
            "SELECT slot FROM pokemon_boss_team_slots WHERE boss_user_id=$1 AND generation=$2 ORDER BY slot",
            user_id, generation
        )
        for new_slot, row in enumerate(remaining):
            if row["slot"] != new_slot:
                await conn.execute(
                    "UPDATE pokemon_boss_team_slots SET slot=$1 WHERE boss_user_id=$2 AND generation=$3 AND slot=$4",
                    new_slot, user_id, generation, row["slot"]
                )
    return True


async def clear_boss_team(user_id: int, generation: int | None = None) -> None:
    p = await pool()
    if generation is None:
        await p.execute("DELETE FROM pokemon_boss_team_slots WHERE boss_user_id=$1", user_id)
    else:
        await p.execute("DELETE FROM pokemon_boss_team_slots WHERE boss_user_id=$1 AND generation=$2", user_id, generation)


async def get_boss_rewards_doc(boss_user_id: int) -> str:
    p = await pool()
    row = await p.fetchrow("SELECT rewards FROM pokemon_boss_configs WHERE user_id=$1", boss_user_id)
    return row["rewards"] if row and row["rewards"] else '{"rules": []}'


async def set_boss_rewards_doc(boss_user_id: int, doc: str) -> bool:
    p = await pool()
    status = await p.execute("UPDATE pokemon_boss_configs SET rewards=$1 WHERE user_id=$2", doc, boss_user_id)
    return affected(status) > 0


async def count_boss_results(boss_user_id: int, *, outcome: str | None = None, trainer_id: int | None = None) -> int:
    p = await pool()
    clauses, args = ["boss_user_id=$1"], [boss_user_id]
    if outcome is not None:
        args.append(outcome)
        clauses.append(f"outcome=${len(args)}")
    if trainer_id is not None:
        args.append(trainer_id)
        clauses.append(f"trainer_id=${len(args)}")
    return await p.fetchval(f"SELECT COUNT(*) FROM pokemon_boss_results WHERE {' AND '.join(clauses)}", *args)


async def record_boss_result(boss_user_id: int, trainer_id: int, outcome: str, turns: int) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_boss_results(boss_user_id, trainer_id, outcome, turns, fought_at) VALUES($1,$2,$3,$4,$5)",
        boss_user_id, trainer_id, outcome, turns, datetime.now().isoformat()
    )


async def claim_boss_reward(
    boss_user_id: int, rule_id: str, claimer_id: int, *, scope: str, max_claims: int | None, per_days: float | None
) -> bool:
    p = await pool()
    now = datetime.now()
    async with p.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"bossclaim:{boss_user_id}:{rule_id}")
        if scope == "trainer":
            row = await conn.fetchrow(
                "SELECT claims AS total, last_claimed_at AS last FROM pokemon_boss_reward_claims "
                "WHERE boss_user_id=$1 AND rule_id=$2 AND claimer_id=$3", boss_user_id, rule_id, claimer_id
            )
        else:
            row = await conn.fetchrow(
                "SELECT COALESCE(SUM(claims), 0) AS total, MAX(last_claimed_at) AS last FROM pokemon_boss_reward_claims "
                "WHERE boss_user_id=$1 AND rule_id=$2", boss_user_id, rule_id
            )
        total = int(row["total"]) if row and row["total"] else 0
        last = row["last"] if row else None
        if max_claims is not None and total >= max_claims:
            return False
        if per_days is not None and last and now - datetime.fromisoformat(last) < timedelta(days=per_days):
            return False
        await conn.execute(
            "INSERT INTO pokemon_boss_reward_claims(boss_user_id, rule_id, claimer_id, claims, first_claimed_at, last_claimed_at) "
            "VALUES($1,$2,$3,1,$4,$4) ON CONFLICT (boss_user_id, rule_id, claimer_id) "
            "DO UPDATE SET claims = pokemon_boss_reward_claims.claims + 1, last_claimed_at = excluded.last_claimed_at",
            boss_user_id, rule_id, claimer_id, now.isoformat()
        )
        return True


async def release_boss_reward_claim(boss_user_id: int, rule_id: str, claimer_id: int) -> None:
    p = await pool()
    await p.execute(
        "UPDATE pokemon_boss_reward_claims SET claims = GREATEST(0, claims - 1) "
        "WHERE boss_user_id=$1 AND rule_id=$2 AND claimer_id=$3", boss_user_id, rule_id, claimer_id
    )


async def list_boss_claims(boss_user_id: int, rule_id: str | None = None) -> list[dict]:
    p = await pool()
    if rule_id is None:
        rows = await p.fetch("SELECT * FROM pokemon_boss_reward_claims WHERE boss_user_id=$1 ORDER BY rule_id, first_claimed_at", boss_user_id)
    else:
        rows = await p.fetch(
            "SELECT * FROM pokemon_boss_reward_claims WHERE boss_user_id=$1 AND rule_id=$2 ORDER BY first_claimed_at",
            boss_user_id, rule_id
        )
    return [dict(r) for r in rows]


async def reset_boss_claims(boss_user_id: int, rule_id: str, claimer_id: int | None = None) -> int:
    p = await pool()
    if claimer_id is None:
        status = await p.execute("DELETE FROM pokemon_boss_reward_claims WHERE boss_user_id=$1 AND rule_id=$2", boss_user_id, rule_id)
    else:
        status = await p.execute(
            "DELETE FROM pokemon_boss_reward_claims WHERE boss_user_id=$1 AND rule_id=$2 AND claimer_id=$3",
            boss_user_id, rule_id, claimer_id
        )
    return affected(status)


async def add_pending_boss_reward(boss_user_id: int, trainer_id: int, rule_id: str, channel_id: int | None, spec: dict) -> int:
    p = await pool()
    return await p.fetchval(
        "INSERT INTO pokemon_boss_pending_rewards(boss_user_id, trainer_id, rule_id, channel_id, spec, created_at) "
        "VALUES($1,$2,$3,$4,$5,$6) RETURNING id",
        boss_user_id, trainer_id, rule_id, channel_id, dumps(spec), datetime.now().isoformat()
    )


async def get_pending_boss_rewards() -> list[dict]:
    p = await pool()
    return [dict(r) for r in await p.fetch("SELECT * FROM pokemon_boss_pending_rewards ORDER BY id")]


async def take_pending_boss_reward(pending_id: int) -> dict | None:
    p = await pool()
    row = await p.fetchrow("DELETE FROM pokemon_boss_pending_rewards WHERE id=$1 RETURNING *", pending_id)
    return dict(row) if row else None


_EGG_EXPORT_FIELDS = ("id", "owner_id", "parent_a", "parent_b", "ball_type", "created_at", "hatch_at", "hatch_guild_id")


def redact_egg_for_export(egg: dict) -> dict:
    return {k: egg[k] for k in _EGG_EXPORT_FIELDS if k in egg}


async def pokemon_export(user_id: int) -> dict:
    wins, losses = await get_duel_record(user_id)
    return {
        "owned": await get_user_pokemon(user_id),
        "eggs": [redact_egg_for_export(e) for e in await get_user_eggs(user_id)],
        "items": await get_item_qties(user_id),
        "pokedollars": await get_pokedollars(user_id),
        "pokedex_seen": sorted(await get_pokedex_seen(user_id)),
        "pokedex_milestones": sorted(await get_dex_milestones(user_id)),
        "team_slots": await get_team_slots(user_id),
        "team_presets": await get_team_presets(user_id),
        "trainer_flags": await get_pokemon_trainer_flags(user_id),
        "duel_record": {"wins": wins, "losses": losses},
        "notify_preferences": await get_notify_prefs(user_id),
        "gts_listings_created": await get_gts_listings_by_lister(user_id),
        "gts_listings_fulfilled": await get_gts_listings_fulfilled_by(user_id)
    }


async def sync_achievement_progress(bot, guild_id: int, user_id: int) -> None:
    p = await pool()
    owned = await p.fetch(
        "SELECT species_id, shiny, original_trainer_id FROM pokemon_owned WHERE owner_id=$1", user_id)
    caught = len(owned)
    shinies = sum(1 for r in owned if r["shiny"])

    species_repo = get_species_repo()
    legendaries = mythicals = 0
    for r in owned:
        sp = species_repo.get(r["species_id"])
        if sp and sp.rarity == "legendary":
            legendaries += 1
        elif sp and sp.rarity == "mythical":
            mythicals += 1

    seen_count = len(await get_pokedex_seen(user_id))
    trainer_row = await p.fetchrow("SELECT duel_wins FROM pokemon_trainer WHERE user_id=$1", user_id)
    battles_won = trainer_row["duel_wins"] if trainer_row else 0

    progress = {
        "pokemon_caught": caught, "shinies_caught": shinies, "legendaries_caught": legendaries,
        "mythicals_caught": mythicals, "pokedex_seen_count": seen_count, "eggs_hatched": 0,
        "battles_won": battles_won,
    }

    for metric, value in progress.items():
        await db_set_progress(guild_id, user_id, metric, value)
    await check_automated_achievements(bot, guild_id, user_id)


async def record_duel_win(user_id: int) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_trainer(user_id, duel_wins) VALUES($1, 1) "
        "ON CONFLICT (user_id) DO UPDATE SET duel_wins = pokemon_trainer.duel_wins + 1", user_id
    )


async def record_duel_loss(user_id: int) -> None:
    p = await pool()
    await p.execute(
        "INSERT INTO pokemon_trainer(user_id, duel_losses) VALUES($1, 1) "
        "ON CONFLICT (user_id) DO UPDATE SET duel_losses = pokemon_trainer.duel_losses + 1", user_id
    )
