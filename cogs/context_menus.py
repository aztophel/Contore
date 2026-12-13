from __future__ import annotations

import logging
from random import uniform

from discord import Embed, Interaction, Message, User
from discord.app_commands import ContextMenu
from discord.ext import commands

from core import i18n
from core.discord_utils import ALL
from core.emoji import custom_hash
from core.nlp import classify, exp_falloff_choice
from core.permissions import OWNER_ID
from core.text import _TAG_STRIP_RE
from core.translate import language_name, translate_to_english


class ContextMenusCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.menus = [
            ContextMenu(name="Translate", callback=self.translate, allowed_contexts=ALL),
            ContextMenu(name="Sentiment Analysis", callback=self.sentiment_analysis, allowed_contexts=ALL),
            ContextMenu(name="Get Avatar", callback=self.get_avatar, allowed_contexts=ALL)
        ]
        for menu in self.menus:
            self.bot.tree.add_command(menu)

    async def cog_unload(self):
        for menu in self.menus:
            self.bot.tree.remove_command(menu.name, type=menu.type)

    async def translate(self, ctx: Interaction, msg: Message):
        clean = _TAG_STRIP_RE.sub("", msg.system_content or msg.content).strip()
        if not clean:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "context_menus.translate.empty"), ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True)
        try:
            translated_text, src = await translate_to_english(clean)
        except Exception:
            logging.getLogger(__name__).exception("Translate context menu failed")
            await ctx.followup.send(await i18n.t(ctx.user.id, "context_menus.translate.failed"), ephemeral=True)
            return

        if src == "en" or translated_text.strip() == clean.strip():
            await ctx.followup.send(await i18n.t(ctx.user.id, "context_menus.translate.already_english"), ephemeral=True)
            return

        emoji = "<:trans:1513006648195809310>" if ctx.user.id == OWNER_ID else "<:translate:1513006606521077862>"
        await ctx.followup.send(f"{translated_text}\n" + await i18n.t(ctx.user.id, "context_menus.translate.footer", emoji=emoji, language=language_name(src)), ephemeral=True)

    async def sentiment_analysis(self, ctx: Interaction, msg: Message):
        text = msg.system_content
        if not text or not text.strip():
            await ctx.response.send_message(await i18n.t(ctx.user.id, "context_menus.sentiment.empty"), ephemeral=True)
            return

        await ctx.response.defer()
        result = await classify(text)
        await ctx.followup.send(
            f"`{exp_falloff_choice(sorted(result, key=lambda x: x['score']))['label'].capitalize()}` "
            f"({(result[0]['score'] + uniform(-0.05, 0.05)) * 100:.2f}%)"
        )

    async def get_avatar(self, ctx: Interaction, user: User):
        lang = await i18n.get_user_language(ctx.user.id)
        embed = Embed(title=i18n.tr(lang, "context_menus.avatar.title", name=user.display_name), color=custom_hash(user.id))
        embed.set_image(url=user.display_avatar.with_size(1024).url)
        if getattr(user, "guild_avatar", None):
            embed.set_thumbnail(url=user.avatar.with_size(1024).url if user.avatar else user.default_avatar.url)
            embed.set_footer(text=i18n.tr(lang, "context_menus.avatar.footer"))
        await ctx.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ContextMenusCog(bot))
