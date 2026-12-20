from __future__ import annotations

import asyncpg
from json import dumps, loads

from core.db import get_pool

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pokemon_config (
    guild_id           BIGINT PRIMARY KEY,
    enabled            INTEGER NOT NULL DEFAULT 0,
    spawn_channel      BIGINT,
    spawn_min          INTEGER NOT NULL DEFAULT 15,
    spawn_chance       DOUBLE PRECISION NOT NULL DEFAULT 0.005,
    catch_xp           INTEGER NOT NULL DEFAULT 25,
    generation INTEGER NOT NULL DEFAULT 6,
    dex_cap_generation INTEGER,
    restrict_mode TEXT NOT NULL DEFAULT 'spawn_only'
);

CREATE TABLE IF NOT EXISTS pokemon_owned (
    id                  BIGSERIAL PRIMARY KEY,
    owner_id            BIGINT NOT NULL,
    original_trainer_id BIGINT NOT NULL,
    species_id          INTEGER NOT NULL,
    form                TEXT,
    nickname            TEXT,
    gender              TEXT DEFAULT 'genderless',
    level               INTEGER NOT NULL DEFAULT 1,
    xp                  DOUBLE PRECISION NOT NULL DEFAULT 0,
    current_hp          INTEGER,
    fainted_at          TEXT,
    hurt_at             TEXT,
    pp_reset_at         TEXT,
    ivs                 TEXT NOT NULL DEFAULT '{}',
    evs                 TEXT DEFAULT '{}',
    nature              TEXT NOT NULL,
    ability             TEXT,
    ability_before_form TEXT,
    shiny               INTEGER NOT NULL DEFAULT 0,
    cosmetic_species_id INTEGER DEFAULT NULL,
    cosmetic_form       TEXT DEFAULT NULL,
    caught_at           TEXT NOT NULL,
    caught_guild_id     BIGINT,
    ball_type           TEXT DEFAULT 'Poké Ball',
    held_item           TEXT,
    moves               TEXT DEFAULT '[]',
    friendship          INTEGER DEFAULT 70,
    status_cond         TEXT,
    favorite            INTEGER NOT NULL DEFAULT 0,
    team_left_at        TEXT,
    tera_type           TEXT,
    dynamax_level       INTEGER NOT NULL DEFAULT 0,
    gigantamax          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pokemon_trainer (
    user_id         BIGINT PRIMARY KEY,
    dex_seen        TEXT NOT NULL DEFAULT '[]',
    dex_milestones  TEXT NOT NULL DEFAULT '[]',
    has_legendary   INTEGER NOT NULL DEFAULT 0,
    has_mythical    INTEGER NOT NULL DEFAULT 0,
    has_traded_away INTEGER NOT NULL DEFAULT 0,
    beaten_contore  INTEGER NOT NULL DEFAULT 0,
    notify_hunt     INTEGER NOT NULL DEFAULT 0,
    notify_breed    INTEGER NOT NULL DEFAULT 0,
    duel_wins       INTEGER NOT NULL DEFAULT 0,
    duel_losses     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pokemon_items (
    user_id BIGINT NOT NULL, item TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, item)
);
CREATE TABLE IF NOT EXISTS pokemon_team_members (
    user_id    BIGINT  NOT NULL,
    pokemon_id BIGINT  NOT NULL,
    slot       INTEGER NOT NULL,
    PRIMARY KEY (user_id, slot)
);
CREATE TABLE IF NOT EXISTS pokemon_team_presets (
    user_id BIGINT NOT NULL,
    name    TEXT   NOT NULL,
    slots   TEXT   NOT NULL DEFAULT '[]',
    PRIMARY KEY (user_id, name)
);
CREATE TABLE IF NOT EXISTS pokemon_starters (
    user_id BIGINT PRIMARY KEY, species_id INTEGER NOT NULL, chosen_at TEXT
);
CREATE TABLE IF NOT EXISTS pokemon_gts_listings (
    id              BIGSERIAL PRIMARY KEY,
    lister_id       BIGINT NOT NULL,
    pokemon_id      BIGINT NOT NULL,
    want_conditions TEXT NOT NULL DEFAULT '[]',
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL,
    fulfilled_by    BIGINT,
    fulfilled_at    TEXT
);
CREATE TABLE IF NOT EXISTS pokemon_hunt_cooldowns (
    user_id  BIGINT PRIMARY KEY,
    ready_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pokemon_breed_cooldowns (
    pokemon_id BIGINT PRIMARY KEY,
    ready_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pokemon_eggs (
    id BIGSERIAL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    parent_a BIGINT, parent_b BIGINT,
    species_id INTEGER NOT NULL,
    ball_type TEXT NOT NULL DEFAULT 'Poké Ball',
    ivs TEXT NOT NULL DEFAULT '{}',
    moves TEXT NOT NULL DEFAULT '[]',
    form TEXT,
    nature TEXT,
    ability TEXT,
    created_at TEXT NOT NULL,
    hatch_at TEXT NOT NULL,
    hatch_guild_id BIGINT
);
CREATE TABLE IF NOT EXISTS pokemon_friendship_memory (
    pokemon_id  BIGINT NOT NULL,
    trainer_id  BIGINT NOT NULL,
    friendship  INTEGER NOT NULL,
    stored_at   TEXT    NOT NULL,
    PRIMARY KEY (pokemon_id, trainer_id)
);
CREATE TABLE IF NOT EXISTS pokedollars (
    user_id BIGINT PRIMARY KEY,
    amount  BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS legendary_catches (
    user_id    BIGINT NOT NULL,
    species_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, species_id)
);
CREATE TABLE IF NOT EXISTS pokemon_fused (
    kyurem_id  BIGINT PRIMARY KEY,
    partner_id BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS pokemon_boss_configs (
    user_id       BIGINT PRIMARY KEY,
    display_name  TEXT NOT NULL,
    accept_label  TEXT NOT NULL DEFAULT 'CHALLENGE',
    decline_label TEXT NOT NULL DEFAULT 'BACK DOWN',
    challenge_line TEXT NOT NULL DEFAULT 'Are you sure you wish to challenge this boss?',
    first_win_role_message TEXT,
    configured_by BIGINT NOT NULL,
    configured_at TEXT NOT NULL,
    ai_goodness DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    ai_personality TEXT NOT NULL DEFAULT 'balanced',
    rewards TEXT NOT NULL DEFAULT '{"rules": []}'
);
CREATE TABLE IF NOT EXISTS pokemon_boss_team_slots (
    boss_user_id BIGINT  NOT NULL REFERENCES pokemon_boss_configs(user_id) ON DELETE CASCADE,
    slot         INTEGER NOT NULL,
    species_id   INTEGER NOT NULL,
    level        INTEGER NOT NULL DEFAULT 100,
    nickname     TEXT,
    gender       TEXT NOT NULL DEFAULT 'genderless',
    moves        TEXT NOT NULL DEFAULT '[]',
    held_item    TEXT,
    nature       TEXT NOT NULL DEFAULT 'Hardy',
    ability      TEXT,
    evs          TEXT NOT NULL DEFAULT '{}',
    ivs          TEXT NOT NULL DEFAULT '{}',
    shiny        BOOLEAN NOT NULL DEFAULT FALSE,
    tera_type    TEXT,
    dynamax_level INTEGER NOT NULL DEFAULT 10,
    gigantamax   INTEGER NOT NULL DEFAULT 0,
    generation   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (boss_user_id, generation, slot)
);

CREATE TABLE IF NOT EXISTS pokemon_boss_reward_claims (
    boss_user_id BIGINT  NOT NULL,
    rule_id      TEXT    NOT NULL,
    claimer_id   BIGINT  NOT NULL,
    claims       INTEGER NOT NULL DEFAULT 1,
    first_claimed_at TEXT NOT NULL,
    last_claimed_at  TEXT NOT NULL,
    PRIMARY KEY (boss_user_id, rule_id, claimer_id)
);
CREATE TABLE IF NOT EXISTS pokemon_boss_results (
    id           BIGSERIAL PRIMARY KEY,
    boss_user_id BIGINT  NOT NULL,
    trainer_id   BIGINT  NOT NULL,
    outcome      TEXT    NOT NULL,
    turns        INTEGER NOT NULL DEFAULT 0,
    fought_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_boss_results_boss ON pokemon_boss_results(boss_user_id, outcome);
CREATE INDEX IF NOT EXISTS idx_boss_results_trainer ON pokemon_boss_results(boss_user_id, trainer_id, outcome);
CREATE TABLE IF NOT EXISTS pokemon_boss_pending_rewards (
    id           BIGSERIAL PRIMARY KEY,
    boss_user_id BIGINT NOT NULL,
    trainer_id   BIGINT NOT NULL,
    rule_id      TEXT   NOT NULL,
    channel_id   BIGINT,
    spec         TEXT   NOT NULL,
    created_at   TEXT   NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_contore_first_winner
    ON pokemon_trainer(beaten_contore) WHERE beaten_contore = 1;
CREATE INDEX IF NOT EXISTS idx_pokemon_owned_owner ON pokemon_owned(owner_id);
CREATE INDEX IF NOT EXISTS idx_team_members_pokemon ON pokemon_team_members(pokemon_id);
CREATE INDEX IF NOT EXISTS idx_pokemon_owned_hurt ON pokemon_owned(hurt_at) WHERE hurt_at IS NOT NULL AND fainted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_pokemon_owned_fainted ON pokemon_owned(fainted_at) WHERE fainted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_pokemon_owned_pp_reset ON pokemon_owned(pp_reset_at);
CREATE INDEX IF NOT EXISTS idx_gts_active_created ON pokemon_gts_listings(status, created_at DESC) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_gts_pokemon ON pokemon_gts_listings(pokemon_id);
CREATE INDEX IF NOT EXISTS idx_gts_lister_active ON pokemon_gts_listings(lister_id, status);
CREATE INDEX IF NOT EXISTS idx_pokemon_owned_team_scan ON pokemon_owned(id) WHERE fainted_at IS NULL;
"""

async def pool() -> asyncpg.Pool:
    return await get_pool()


_STAT_KEY_RENAMES = (
    ("attack", "atk"), ("defense", "def"), ("special-attack", "spa"), ("special-defense", "spd"), ("speed", "spe")
)
_STAT_DICT_KEYS = frozenset({"ivs", "evs", "min_ivs"})
_STAT_JSON_COLUMNS = (
    ("pokemon_owned", ("id",), "ivs", "ivs"),
    ("pokemon_owned", ("id",), "evs", "stats"),
    ("pokemon_eggs", ("id",), "ivs", "ivs"),
    ("pokemon_boss_team_slots", ("boss_user_id", "generation", "slot"), "ivs", "ivs"),
    ("pokemon_boss_team_slots", ("boss_user_id", "generation", "slot"), "evs", "stats"),
    ("pokemon_gts_listings", ("id",), "want_conditions", "nested"),
    ("pokemon_boss_pending_rewards", ("id",), "spec", "nested")
)
_NEW_STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


def _rename_stat_keys(value, kind: str):
    renames = dict(_STAT_KEY_RENAMES)
    if isinstance(value, list):
        return [_rename_stat_keys(v, "nested") for v in value]
    if not isinstance(value, dict):
        return value
    if kind == "ivs":
        return {k: 31 for k in _NEW_STAT_KEYS} | {renames.get(k, k): v for k, v in value.items()}
    if kind == "stats":
        return {renames.get(k, k): v for k, v in value.items()}
    return {k: _rename_stat_keys(v, "stats" if k in _STAT_DICT_KEYS else "nested") for k, v in value.items()}


async def _migrate_stat_keys() -> None:
    p = await pool()
    old = " OR ".join(f"{{c}} LIKE '%\"{old}\"%'" for old, _ in _STAT_KEY_RENAMES)
    missing = " OR ".join(f"{{c}} NOT LIKE '%\"{new}\"%'" for new in _NEW_STAT_KEYS)
    async with p.acquire() as con, con.transaction():
        for table, key_columns, column, kind in _STAT_JSON_COLUMNS:
            needs_work = (old + (" OR " + missing if kind == "ivs" else "")).format(c=column)
            rows = await con.fetch(f"SELECT {', '.join(key_columns)}, {column} AS raw FROM {table} WHERE {needs_work}")
            where = " AND ".join(f"{k}=${i}" for i, k in enumerate(key_columns, start=2))
            for row in rows:
                renamed = _rename_stat_keys(loads(row["raw"]), kind)
                await con.execute(f"UPDATE {table} SET {column}=$1 WHERE {where}", dumps(renamed), *(row[k] for k in key_columns))


_OLD_OPS = {"eq": "==", "ne": "!=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def _clean_boss_rule(value):
    if isinstance(value, list):
        return [_clean_boss_rule(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _clean_boss_rule(v) for k, v in value.items()}
    if "fact" in out and "op" in out:
        out["fact"] = str(out["fact"]).lower()
        op = str(out["op"]).strip().lower()
        out["op"] = _OLD_OPS.get(op, op)
    return out


async def _migrate_boss_rewards() -> None:
    p = await pool()
    async with p.acquire() as con, con.transaction():
        for row in await con.fetch("SELECT user_id, rewards FROM pokemon_boss_configs"):
            cleaned = dumps(_clean_boss_rule(loads(row["rewards"])))
            if cleaned != row["rewards"]:
                await con.execute("UPDATE pokemon_boss_configs SET rewards=$1 WHERE user_id=$2", cleaned, row["user_id"])


async def ensure_schema() -> None:
    p = await pool()
    await p.execute(_SCHEMA)
    await _migrate_stat_keys()
    await _migrate_boss_rewards()


def affected(status: str) -> int:
    try:
        return int(status.rsplit(" ", 1)[-1])
    except (ValueError, IndexError):
        return 0
