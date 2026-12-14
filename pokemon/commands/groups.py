from __future__ import annotations

from discord import Permissions, app_commands
from discord.ext import commands

from config import HOME_GUILD_ID, PERMS

ALL_CONTEXTS = app_commands.AppCommandContext(guild=True, dm_channel=True, private_channel=True)
ALL_INSTALLS = app_commands.AppInstallationType(guild=True, user=True)
GUILD_CONTEXT = app_commands.AppCommandContext(guild=True)
GUILD_INSTALL = app_commands.AppInstallationType(guild=True)

pokemon_group = app_commands.Group(name="pokemon", description="Pokémon commands", allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
gts_group = app_commands.Group(name="gts", description="Global Trade Station", allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
boss_admin_group = app_commands.Group(name="pokeboss", description="Configure boss battles", guild_ids=[HOME_GUILD_ID], default_permissions=PERMS)

boss_reward_group = app_commands.Group(name="reward", description="Configure what a boss pays out", parent=boss_admin_group)
config_group = app_commands.Group(name="pokeconfig", description="Configure Pokémon spawning for this server", allowed_contexts=GUILD_CONTEXT, allowed_installs=GUILD_INSTALL, default_permissions=Permissions(manage_guild=True))
item_group = app_commands.Group(name="item", description="Use and manage items", parent=pokemon_group, allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
team_group = app_commands.Group(name="team", description="Manage your battle team", parent=pokemon_group, allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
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
    bot.tree.add_command(config_group)
    bot.tree.add_command(gts_group)
    bot.tree.add_command(boss_admin_group)
