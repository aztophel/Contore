from __future__ import annotations

import asyncio
import importlib
import sys
from traceback import print_exception

import discord
from discord.ext import commands

import config
from core.db import db_init
from core.db_bootstrap import ensure_postgres_ready
from core.imaging import close_http_session
from core.mentions import register_synced_commands
from pokemon.battle import bootstrap as battle_bootstrap
from pokemon.commands import groups
from pokemon.commands._db import ensure_schema
from pokemon.commands.auto_heal import start_auto_heal_loops
from pokemon.commands.breeding import start_egg_hatch_loop
from pokemon.commands.display import load_pokemon_emojis
from pokemon.generations import overlays
from pokemon.integrations import register_integrations
from pokemon.ui.battle_render import close_sprite_session

INTENTS = discord.Intents.all()


class ContoreBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=commands.when_mentioned, intents=INTENTS)
        self._synced = False
        self.pokemon_registries: battle_bootstrap.BattleRegistries | None = None

    async def setup_hook(self):
        await db_init()

        for extension in config.EXTENSIONS:
            await self._load_cog_module(extension)
            print(f"[bot] loaded {extension}")

        await self._load_pokemon_subsystem()
        self.tree.on_error = self._on_app_command_error

    async def _on_app_command_error(self, interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
        original = getattr(error, "original", error)
        if isinstance(error, discord.app_commands.CheckFailure):
            text = "You can't use that command here."
        else:
            print_exception(type(original), original, original.__traceback__)
            text = "Something went wrong running that command. Please try again."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            pass

    async def _load_cog_module(self, name: str) -> None:
        module = importlib.import_module(name)
        await module.setup(self)

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            await close_http_session()
            await close_sprite_session()

    def _print_command_sizes(self):
        def size(d) -> int:
            if isinstance(d, list):
                return sum(size(i) for i in d if isinstance(i, (dict, list)))
            total = 0
            for k, v in d.items():
                if k in ("name", "description", "value") and isinstance(v, str):
                    total += len(v)
                elif k.endswith("_localizations") and v:
                    total += sum(len(x) for x in v.values())
                elif isinstance(v, (dict, list)):
                    total += size(v)
            return total

        cmds = self.tree.get_commands()
        print(f"[size] {len(cmds)} global top-level commands")
        rows = []
        for cmd in cmds:
            try:
                rows.append((size(cmd.to_dict(self.tree)), cmd))
            except Exception as e:
                print(f"[size] /{cmd.name}: FAILED ({e.__class__.__name__}: {e})")

        for total, cmd in sorted(rows, key=lambda r: -r[0]):
            flag = "  <-- OVER 8000" if total > 8000 else ""
            print(f"[size] /{cmd.name}: {total}{flag}")
            if isinstance(cmd, discord.app_commands.Group) and total > 5000:
                for sub in cmd.commands:
                    print(f"         {sub.name}: {size(sub.to_dict(self.tree))}")

    async def _load_pokemon_subsystem(self) -> None:
        await ensure_schema()

        for module_name in config.POKEMON_COMMAND_MODULES:
            importlib.import_module(module_name)
        groups.register(self)

        for extension in config.POKEMON_EVENT_EXTENSIONS:
            await self._load_cog_module(extension)

        register_integrations()
        await load_pokemon_emojis(self)
        overlays.ensure_loaded()
        self.pokemon_registries = battle_bootstrap.load_registries(config.DATA_DIR)
        print(f"[bot] pokemon: {len(config.POKEMON_COMMAND_MODULES)} command modules, "
              f"{len(self.pokemon_registries.moves)} moves, "
              f"{len(self.pokemon_registries.abilities)} abilities, "
              f"{len(self.pokemon_registries.items)} items")

        start_auto_heal_loops()
        start_egg_hatch_loop(self)

    async def on_ready(self):
        if self._synced:
            print(f"{self.user.display_name} has reconnected to Discord.")
            return

        try:
            global_cmds = await self.tree.sync()
            guild_cmds = await self.tree.sync(guild=discord.Object(config.HOME_GUILD_ID))
        except discord.app_commands.CommandSyncFailure:
            self._print_command_sizes()
            raise
        register_synced_commands(global_cmds + guild_cmds)

        self._synced = True
        print(f"{self.user.display_name} has connected to Discord! "
              f"({len(global_cmds)} global, {len(guild_cmds)} guild-scoped commands synced)")


async def main():
    if not ensure_postgres_ready(config.DATABASE_URL):
        print("Could not automatically prepare Postgres.")
        sys.exit(1)

    if not config.DISCORD_TOKEN:
        print("DISCORD_TOKEN isn't set. Put it in your environment (or a .env "
              "file config.py loads) before running the bot.")
        sys.exit(1)

    bot = ContoreBot()
    async with bot:
        await bot.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
