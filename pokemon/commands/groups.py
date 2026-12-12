from __future__ import annotations

from discord import app_commands
from discord.ext import commands

from config import HOME_GUILD_ID, PERMS

pokemon_group = app_commands.Group(name="pokemon", description="Pokémon commands")
gts_group = app_commands.Group(name="gts", description="Global Trade Station")
boss_admin_group = app_commands.Group(name="pokeboss", description="Configure boss battles", guild_ids=[HOME_GUILD_ID], default_permissions=PERMS)

config_group = app_commands.Group(name="config", description="Configure Pokémon spawning for this server", parent=pokemon_group)
item_group = app_commands.Group(name="item", description="Use and manage items", parent=pokemon_group)
team_group = app_commands.Group(name="team", description="Manage your battle team", parent=pokemon_group)
profile_group = app_commands.Group(name="profile", description="Trainer summary, wallet, eggs, and notification settings", parent=pokemon_group)

_top_level_commands: list[app_commands.Command] = []


def top_level_command(*, name: str, description: str):
    def decorator(callback):
        command = app_commands.Command(name=name, description=description, callback=callback)
        _top_level_commands.append(command)
        return command
    return decorator


def register(bot: commands.Bot) -> None:
    for command in _top_level_commands:
        bot.tree.add_command(command)
    bot.tree.add_command(pokemon_group)
    bot.tree.add_command(gts_group)
    bot.tree.add_command(boss_admin_group)
