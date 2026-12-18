from __future__ import annotations

from discord import Embed, Interaction, SelectOption, app_commands
from discord.app_commands import Choice, allowed_contexts, allowed_installs, choices, default_permissions, describe, guild_only
from discord.ext import commands
from discord.ui import Select, View

from core import i18n

EMBED_COLOR = 0x5865F2

LANGUAGE_CHOICES = [
    Choice(name=f"{l.flag} {l.label}"[:100], value=l.code)
    for l in i18n.available_languages()
]


def _language_list() -> str:
    return "\n".join(f"{l.flag} **{l.name}**" + (f" · {l.native}" if l.native != l.name else "")
                     for l in i18n.available_languages())


async def _apply(interaction: Interaction, code: str) -> Embed:
    await i18n.set_user_language(interaction.user.id, code)
    lang = i18n.get_language(code)
    note = i18n.tr(code, "language.note_default" if code == i18n.DEFAULT_LANGUAGE else "language.note")
    return Embed(title=i18n.tr(code, "language.set", flag=lang.flag, name=lang.name), description=note, color=EMBED_COLOR)


async def _apply_guild(interaction: Interaction, code: str) -> Embed:
    await i18n.set_guild_language(interaction.guild_id, code)
    lang = i18n.get_language(code)
    return Embed(
        title=i18n.tr(code, "language.server.set", flag=lang.flag, name=lang.name),
        description=i18n.tr(code, "language.server.note"), color=EMBED_COLOR
    )


def _is_server_owner(interaction: Interaction) -> bool:
    return interaction.guild is not None and interaction.user.id == interaction.guild.owner_id


class LanguageSelect(Select):
    def __init__(self, current: str, *, server: bool = False, ui_lang: str | None = None):
        self.server = server
        super().__init__(
            placeholder=i18n.tr(ui_lang or current, "language.choose"),
            options=[SelectOption(
                label=l.name, value=l.code, description=l.native if l.native != l.name else None,
                emoji=l.flag, default=l.code == current
            ) for l in i18n.available_languages()]
        )

    async def callback(self, interaction: Interaction):
        if self.server:
            if not _is_server_owner(interaction):
                await interaction.response.send_message(await i18n.t(interaction.user.id, "language.server.owner_only"), ephemeral=True)
                return
            embed = await _apply_guild(interaction, self.values[0])
        else:
            embed = await _apply(interaction, self.values[0])
        await interaction.response.edit_message(embed=embed, view=None)


class LanguageCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="language", description="Choose the language Contore uses with you")
    @describe(language="The language to use. Leave empty to pick from a list")
    @choices(language=LANGUAGE_CHOICES)
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    @allowed_installs(guilds=True, users=True)
    async def language(self, ctx: Interaction, language: Choice[str] | None = None):
        current = await i18n.get_user_language(ctx.user.id)
        if language is None:
            view = View(timeout=120)
            view.add_item(LanguageSelect(current))
            embed = Embed(title="🌐 " + i18n.tr(current, "language.title"), description=_language_list(), color=EMBED_COLOR)
            embed.set_footer(text=i18n.tr(current, "language.current", language=i18n.get_language(current).label))
            await ctx.response.send_message(embed=embed, view=view, ephemeral=True)
            return
        await ctx.response.send_message(embed=await _apply(ctx, language.value), ephemeral=True)

    @app_commands.command(name="serverlanguage", description="Choose the language Contore uses for messages everyone in this server reads")
    @describe(language="The language to use. Leave empty to pick from a list")
    @choices(language=LANGUAGE_CHOICES)
    @default_permissions(administrator=True)
    @guild_only()
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    @allowed_installs(guilds=True, users=False)
    async def server_language(self, ctx: Interaction, language: Choice[str] | None = None):
        mine = await i18n.get_user_language(ctx.user.id)
        if not _is_server_owner(ctx):
            await ctx.response.send_message(i18n.tr(mine, "language.server.owner_only"), ephemeral=True)
            return
        current = await i18n.get_guild_language(ctx.guild_id)
        if language is None:
            view = View(timeout=120)
            view.add_item(LanguageSelect(current, server=True, ui_lang=mine))
            embed = Embed(title="🌐 " + i18n.tr(mine, "language.server.title"), description=_language_list(), color=EMBED_COLOR)
            embed.set_footer(text=i18n.tr(mine, "language.server.current", language=i18n.get_language(current).label))
            await ctx.response.send_message(embed=embed, view=view, ephemeral=True)
            return
        await ctx.response.send_message(embed=await _apply_guild(ctx, language.value), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(LanguageCog(bot))
