from __future__ import annotations

import asyncio
import random

from discord import Interaction, Message
from discord.app_commands import ContextMenu
from discord.ext import commands

from core.discord_utils import ALL
from core.nlp import TOKENIZER_KWARGS, exp_falloff_choice, get_classifier
from core.permissions import OWNER_ID
from core.text import _TAG_STRIP_RE
from core.translate import language_name, translate_to_english


def _classify(text: str) -> list[dict]:
    # get_classifier() loads the model on first use, which is slow, so it has to run off the event loop too
    return get_classifier()(text, **TOKENIZER_KWARGS)[0]


class ContextMenusCog(commands.Cog):
    """Right-click / long-press message actions: Translate and Sentiment Analysis."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.menus = [
            ContextMenu(name="Translate", callback=self.translate, allowed_contexts=ALL),
            ContextMenu(name="Sentiment Analysis", callback=self.sentiment_analysis, allowed_contexts=ALL),
        ]
        for menu in self.menus:
            self.bot.tree.add_command(menu)

    async def cog_unload(self):
        for menu in self.menus:
            self.bot.tree.remove_command(menu.name, type=menu.type)

    async def translate(self, ctx: Interaction, msg: Message):
        clean = _TAG_STRIP_RE.sub("", msg.system_content or msg.content).strip()
        if not clean:
            await ctx.response.send_message("Nothing translatable in that message.", ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)
        try:
            translated_text, src = await translate_to_english(clean)
        except Exception:
            await ctx.followup.send("Translation failed. Try again in a moment.", ephemeral=True)
            return

        if src == "en" or translated_text.strip() == clean.strip():
            await ctx.followup.send("That message already appears to be in English.", ephemeral=True)
            return

        emoji = "<:trans:1513006648195809310>" if ctx.user.id == OWNER_ID else "<:translate:1513006606521077862>"
        await ctx.followup.send(
            f"{translated_text}\n-# {emoji} *Translated from {language_name(src)}.*",
            ephemeral=True)

    async def sentiment_analysis(self, ctx: Interaction, msg: Message):
        text = msg.system_content
        if not text or not text.strip():
            await ctx.response.send_message("Nothing to analyze in that message.", ephemeral=True)
            return

        await ctx.response.defer()
        result = await asyncio.to_thread(_classify, text)
        await ctx.followup.send(
            f"`{exp_falloff_choice(sorted(result, key=lambda x: x['score']))['label'].capitalize()}` "
            f"({(result[0]['score'] + random.uniform(-0.05, 0.05)) * 100:.2f}%)")


async def setup(bot: commands.Bot):
    await bot.add_cog(ContextMenusCog(bot))
