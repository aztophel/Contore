from __future__ import annotations

from discord import Permissions
from discord.app_commands import AppCommandContext, AppInstallationType, Command, Group
from discord.ext import commands

from config import HOME_GUILD_ID, PERMS

ALL_CONTEXTS = AppCommandContext(guild=True, dm_channel=True, private_channel=True)
ALL_INSTALLS = AppInstallationType(guild=True, user=True)
GUILD_CONTEXT = AppCommandContext(guild=True)
GUILD_INSTALL = AppInstallationType(guild=True)

pokemon_group = Group(name="pokemon", description=".", allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
gts_group = Group(name="gts", description=".", allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)

boss_admin_group = Group(name="pokeboss", description=".", guild_ids=[HOME_GUILD_ID], default_permissions=PERMS)
boss_reward_group = Group(name="reward", description=".", parent=boss_admin_group)

config_group = Group(name="pokeconfig", description=".", allowed_contexts=GUILD_CONTEXT, allowed_installs=GUILD_INSTALL, default_permissions=Permissions(manage_guild=True))
item_group = Group(name="item", description=".", parent=pokemon_group, allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
team_group = Group(name="team", description=".", parent=pokemon_group, allowed_contexts=ALL_CONTEXTS, allowed_installs=ALL_INSTALLS)
profile_group = Group(name="profile", description=".", parent=pokemon_group)
boss_group = Group(name="boss", description=".", parent=pokemon_group)

_top_level_commands: list[Command] = []


def top_level_command(*, name: str, description: str):
    def decorator(callback):
        command = Command(name=name, description=description, callback=callback)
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
