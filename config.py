from __future__ import annotations

import os
from pathlib import Path

from discord import Permissions
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"

load_dotenv(ROOT_DIR / ".env")

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://contore:contore@localhost:5432/contore")

ARCANE_MIGRATION_TOKEN = os.environ.get("ARCANE_MIGRATION_TOKEN", "")

OWNER_ID = int(os.environ.get("OWNER_ID", 657079914079715329))
HOME_GUILD_ID = int(os.environ.get("HOME_GUILD_ID", 1498064994208710847))
STORAGE_CHANNEL_ID = int(os.environ.get("STORAGE_CHANNEL_ID", 1498957290202464348))
SUBMISSION_REVIEW_CHANNEL_ID = int(os.environ.get("SUBMISSION_REVIEW_CHANNEL_ID", 1578867136955293776))

PERMS = Permissions(
    manage_messages=True, manage_threads=True, manage_expressions=True,
    view_audit_log=True, manage_guild=True, manage_nicknames=True,
    kick_members=True, ban_members=True, create_expressions=True,
    moderate_members=True, create_events=True, manage_events=True
)

EXTENSIONS: list[str] = [
    "cogs.admin_deploy",
    "cogs.admin_tools",
    "cogs.guild_profile",
    "cogs.language",
    "cogs.quotes",
    "cogs.roles",
    "cogs.birthdays",
    "cogs.family",
    "cogs.ship",
    "cogs.leave_messages",
    "cogs.achievements",
    "cogs.proxies",
    "cogs.text_filters",
    "cogs.fake_nitro",
    "cogs.truth_or_dare",
    "cogs.levelling",
    "cogs.haiku",
    "cogs.tags",
    "cogs.polls",
    "cogs.export",
    "cogs.migrate",
    "cogs.misc",
    "cogs.context_menus",
    "cogs.help"
]

POKEMON_COMMAND_MODULES: list[str] = [
    "pokemon.commands.boss",
    "pokemon.commands.breeding",
    "pokemon.commands.collection",
    "pokemon.commands.config",
    "pokemon.commands.cr",
    "pokemon.commands.dex_progress",
    "pokemon.commands.duel",
    "pokemon.commands.gts",
    "pokemon.commands.hunt",
    "pokemon.commands.item",
    "pokemon.commands.item_use",
    "pokemon.commands.move_lookup",
    "pokemon.commands.relearn",
    "pokemon.commands.species_info",
    "pokemon.commands.starter",
    "pokemon.commands.team",
    "pokemon.commands.trading"
]

POKEMON_EVENT_EXTENSIONS: list[str] = [
    "pokemon.commands.spawn_message_hook"
]