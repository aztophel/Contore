from __future__ import annotations

import logging
import asyncio
from collections import defaultdict
from random import random

from discord import ButtonStyle, Embed, Interaction, Message
from discord.ext import commands
from discord.ui import Button, View, button
from discord.utils import MISSING

from core import i18n
from core.imaging import make_silhouette
from core.text import cmd_mention
from core.scheduling import spawn_task

from pokemon.commands import repository
from pokemon.commands.spawn_state import active_spawns
from pokemon.commands.spawning import WildEncounter, roll_wild_encounter
from pokemon.commands.team import get_battle_team
from pokemon.dex.sprites import sprite_url
from pokemon.generations.ruleset import dex_ruleset_for
from pokemon.ui.battle_registry import ACTIVE_BATTLES, CHANNEL_BATTLES
from pokemon.ui.battle_view import start_wild_encounter

log = logging.getLogger(__name__)

_message_count_by_guild: dict[int, int] = defaultdict(int)


async def _make_silhouette(url: str):
    try:
        return await make_silhouette(url), None
    except Exception:
        return None, url


def _notify_channel_battles(channel_id: int, author_id: int, message_id: int | None = None) -> None:
    for bv in list(CHANNEL_BATTLES.get(channel_id, ())):
        bv.on_channel_message(author_id, message_id)


class WildSpawnView(View):
    def __init__(self, channel_id: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=3600)
        self.lang = lang
        self.battle_btn.label = i18n.tr(lang, "pokemon.spawn_message_hook.battle")
        self.channel_id = channel_id
        self.message: Message | None = None

    @button(label="Battle!", style=ButtonStyle.green, emoji="⚔️", custom_id="wildmon:battle")
    async def battle_btn(self, ctx: Interaction, _: Button):
        lang = await i18n.get_user_language(ctx.user.id)
        spawn = active_spawns.get((self.channel_id, self.message.id))
        if not spawn or spawn["claimed"]:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.spawn_message_hook.gone"), ephemeral=True)
            return
        if ctx.user.id in ACTIVE_BATTLES:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.spawn_message_hook.in_battle"), ephemeral=True)
            return
        if not await repository.has_starter(ctx.user.id):
            await ctx.response.send_message(i18n.tr(lang, "pokemon.spawn_message_hook.need_starter", command=cmd_mention('pokemon starter')), ephemeral=True)
            return
        if spawn["in_battle"]:
            await ctx.response.send_message(i18n.tr(lang, "pokemon.spawn_message_hook.already_fighting"), ephemeral=True)
            return
        spawn["in_battle"] = True
        
        try:
            full_team = await get_battle_team(ctx.user.id)
            usable = [p for p in full_team if not p["fainted_at"]]
            if not usable:
                spawn["in_battle"] = False
                await ctx.response.send_message(i18n.tr(lang, "pokemon.spawn_message_hook.team_fainted"), ephemeral=True)
                return

            await ctx.response.defer()
            embed, file, view = await start_wild_encounter(
                ctx.client, ctx.user, full_team, spawn["encounter"],
                channel_id=self.channel_id, guild_id=ctx.guild_id if ctx.guild else None, spawn=spawn
            )
            kwargs = {"embed": embed, "view": view, "wait": True}
            if file is not None:
                kwargs["file"] = file
            view.message = await ctx.followup.send(**kwargs)
        except Exception:
            spawn["in_battle"] = False
            log.exception("Starting a wild battle from a spawn failed")
            msg = i18n.tr(lang, "pokemon.spawn_message_hook.start_failed")
            if ctx.response.is_done():
                await ctx.followup.send(msg, ephemeral=True)
            else:
                await ctx.response.send_message(msg, ephemeral=True)

    async def on_timeout(self) -> None:
        spawn = active_spawns.get((self.channel_id, self.message.id))
        if not spawn or spawn["claimed"]:
            return
        for item in self.children:
            item.disabled = True
        embed = self.message.embeds[0]
        embed.color = 0x888888
        embed.description = i18n.tr(self.lang, "pokemon.spawn_message_hook.wandered_off")
        try:
            await self.message.edit(embed=embed, view=self, attachments=[])
        except Exception:
            pass


async def _expire_spawn(channel_id: int, message_id: int, ospawn: dict, timeout: float = 3600) -> None:
    await asyncio.sleep(timeout)
    spawn = active_spawns.get((channel_id, message_id))
    if spawn and spawn["message_id"] == ospawn["message_id"] and not spawn["claimed"]:
        del active_spawns[(channel_id, message_id)]
        view = ospawn["view"]
        for item in view.children:
            item.disabled = True
        message = ospawn["view"].message
        try:
            embed = message.embeds[0]
            embed.color = 0x888888
            embed.description = i18n.tr(view.lang, "pokemon.spawn_message_hook.wandered_off")
            await message.edit(embed=embed, view=view, attachments=[])
        except Exception:
            pass


async def spawn_pokemon(channel, ruleset, rules_generation: int | None = None) -> None:
    encounter: WildEncounter = roll_wild_encounter(ruleset, cr_neutral_legendary=True, rules_generation=rules_generation)

    file, fallback_url = await _make_silhouette(sprite_url(encounter.species.id, encounter.shiny, form_slug=encounter.form_slug, female=encounter.gender == "female"))

    lang = await i18n.get_guild_language(channel.guild.id)
    embed = Embed(
        title=i18n.tr(lang, "pokemon.spawn_message_hook.appeared"),
        description=i18n.tr(lang, "pokemon.spawn_message_hook.press_battle", fuzzy_level_label=encounter.fuzzy_level_label()),
        color=0xFFD700 if encounter.shiny else 0x2ECC71
    )
    if file:
        embed.set_image(url="attachment://silhouette.png")
    elif fallback_url:
        embed.set_image(url=fallback_url)

    view = WildSpawnView(channel.id, lang)
    msg = await channel.send(embed=embed, file=file if file else MISSING, view=view)
    spawn_state = {
        "encounter": encounter, "message_id": msg.id, "view": view, "claimed": False, "in_battle": False,
    }
    active_spawns[(channel.id, msg.id)] = spawn_state
    view.message = msg
    spawn_task(_expire_spawn(channel.id, msg.id, spawn_state))


async def handle_pokemon_spawn(message: Message) -> None:
    if not message.guild or message.author.bot:
        return

    _notify_channel_battles(message.channel.id, message.author.id, message.id)

    cfg = await repository.get_pokemon_config(message.guild.id)
    if not cfg["enabled"]:
        return

    gid = message.guild.id
    _message_count_by_guild[gid] += 1
    if _message_count_by_guild[gid] < cfg["spawn_min"]:
        return
    if random() >= cfg["spawn_chance"]:
        return
    _message_count_by_guild[gid] = 0

    spawn_channel_id = cfg["spawn_channel"] or message.channel.id
    if (spawn_channel_id, message.id) in active_spawns:
        return

    channel = message.guild.get_channel_or_thread(spawn_channel_id) or message.channel
    await spawn_pokemon(channel, dex_ruleset_for(cfg), cfg.get("generation"))


def reset_guild_message_count(guild_id: int) -> None:
    _message_count_by_guild.pop(guild_id, None)


class SpawnHookCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: Message) -> None:
        await handle_pokemon_spawn(message)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload) -> None:
        for view in list(CHANNEL_BATTLES.get(payload.channel_id, ())):
            if view.message is not None and view.message.id == payload.message_id:
                await view.move_to_dms()

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload) -> None:
        for view in list(CHANNEL_BATTLES.get(payload.channel_id, ())):
            if view.message is not None and view.message.id in payload.message_ids:
                await view.move_to_dms()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel) -> None:
        for view in list(CHANNEL_BATTLES.get(channel.id, ())):
            await view.move_to_dms()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild) -> None:
        reset_guild_message_count(guild.id)


async def setup(bot) -> None:
    await bot.add_cog(SpawnHookCog(bot))
