from __future__ import annotations

import asyncio
import logging
import os
import sys
from importlib import import_module
from traceback import print_exception

from discord import Intents, Interaction, HTTPException, Object
from discord.app_commands import AppCommandError, CheckFailure, CommandInvokeError, CommandSyncFailure, Group, TransformerError
from discord.ext.commands import Bot, when_mentioned

import config
from core import error_report, i18n
from core.command_i18n import HylTranslator, payload_size
from core.db import db_init
from core.db_bootstrap import ensure_postgres_ready
from core.imaging import close_http_session
from core.text import register_synced_commands
from core.nlp import start_warm_up

from pokemon.battle.bootstrap import BattleRegistries, load_registries
from pokemon.commands._db import ensure_schema
from pokemon.commands.auto_heal import start_auto_heal_loops
from pokemon.commands.breeding import start_egg_hatch_loop
from pokemon.commands.boss_rewards import restore_pending_boss_rewards
from pokemon.commands.reminders import restore_pending_reminders
from pokemon.commands.display import load_pokemon_emojis
from pokemon.commands.groups import register as register_group
from pokemon.generations.overlays import ensure_loaded as ensure_overlays_loaded
from pokemon.integrations import register_integrations
from pokemon.ui.battle_render import close_sprite_session

INTENTS = Intents.all()

log = logging.getLogger(__name__)


class ContoreBot(Bot):
    def __init__(self):
        super().__init__(command_prefix=when_mentioned, intents=INTENTS)
        self._synced = False
        self.pokemon_registries: BattleRegistries | None = None

    async def setup_hook(self):
        error_report.install(self)
        start_warm_up()

        await db_init()

        for extension in config.EXTENSIONS:
            await self._load_cog_module(extension)
            print(f"[bot] loaded {extension}")

        await self._load_pokemon_subsystem()
        self.tree.on_error = self._on_app_command_error
        await self.tree.set_translator(HylTranslator(self.tree, guild_ids=[config.HOME_GUILD_ID]))

    async def _on_app_command_error(self, interaction: Interaction, error: AppCommandError):
        original = getattr(error, "original", error)
        try:
            lang = await i18n.get_user_language(interaction.user.id)
        except Exception:
            lang = i18n.DEFAULT_LANGUAGE
        if isinstance(error, CheckFailure):
            text = i18n.tr(lang, "errors.check_failed")
        else:
            print_exception(type(original), original, original.__traceback__)
            if isinstance(error, (CommandInvokeError, TransformerError)):
                error_report.report(original, where="Unhandled error in an application command", interaction=interaction)
            text = i18n.tr(lang, "errors.generic")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except HTTPException:
            pass

    async def on_error(self, event_method: str, /, *args, **kwargs) -> None:
        log.exception("Unhandled exception in the %s event", event_method)

    async def _load_cog_module(self, name: str) -> None:
        module = import_module(name)
        await module.setup(self)

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            await close_http_session()
            await close_sprite_session()

    async def _print_command_sizes(self):
        translator = self.tree.translator

        async def size(cmd) -> int:
            return payload_size(await cmd.get_translated_payload(self.tree, translator) if translator else cmd.to_dict(self.tree))

        cmds = self.tree.get_commands()
        print(f"[size] {len(cmds)} global top-level commands")
        rows = []
        for cmd in cmds:
            try:
                rows.append((await size(cmd), cmd))
            except Exception as e:
                print(f"[size] /{cmd.name}: FAILED ({e.__class__.__name__}: {e})")

        for total, cmd in sorted(rows, key=lambda r: -r[0]):
            flag = "  <-- OVER 8000" if total > 8000 else ""
            print(f"[size] /{cmd.name}: {total}{flag}")
            if isinstance(cmd, Group) and total > 5000:
                for sub in cmd.commands:
                    print(f"         {sub.name}: {await size(sub)}")

    async def _load_pokemon_subsystem(self) -> None:
        await ensure_schema()

        for module_name in config.POKEMON_COMMAND_MODULES:
            import_module(module_name)
        register_group(self)

        for extension in config.POKEMON_EVENT_EXTENSIONS:
            await self._load_cog_module(extension)

        register_integrations()
        await load_pokemon_emojis(self)
        ensure_overlays_loaded()
        self.pokemon_registries = load_registries(config.DATA_DIR)
        print(
            f"[bot] pokemon: {len(config.POKEMON_COMMAND_MODULES)} command modules, "
            f"{len(self.pokemon_registries.moves)} moves, "
            f"{len(self.pokemon_registries.abilities)} abilities, "
            f"{len(self.pokemon_registries.items)} items"
        )

        start_auto_heal_loops()
        start_egg_hatch_loop(self)

    @staticmethod
    def _signal_deploy_ready() -> None:
        ready_file = os.environ.get("DEPLOY_READY_FILE")
        if ready_file:
            try:
                open(ready_file, "w").close()
            except OSError as exc:
                print(f"[bot] couldn't write the deploy ready marker: {exc}")

    async def on_ready(self):
        if self._synced:
            print(f"{self.user.display_name} has reconnected to Discord.")
            return

        try:
            global_cmds = await self.tree.sync()
            guild_cmds = await self.tree.sync(guild=Object(config.HOME_GUILD_ID))
        except CommandSyncFailure:
            await self._print_command_sizes()
            log.exception("Syncing application commands failed")
            if os.environ.get("DEPLOY_READY_FILE"):
                await self.close()
            raise
        register_synced_commands(global_cmds + guild_cmds)

        self._synced = True
        self._signal_deploy_ready()
        asyncio.create_task(restore_pending_reminders(self))
        asyncio.create_task(restore_pending_boss_rewards(self))
        print(f"{self.user.display_name} has connected to Discord! ({len(global_cmds)} global, {len(guild_cmds)} guild-scoped commands synced)")


async def main():
    if not ensure_postgres_ready(config.DATABASE_URL):
        print("Could not automatically prepare Postgres.")
        sys.exit(1)

    if not config.DISCORD_TOKEN:
        print("DISCORD_TOKEN isn't set. Put it in your environment (or a .env file config.py loads) before running the bot.")
        sys.exit(1)

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot = ContoreBot()
    async with bot:
        await bot.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
