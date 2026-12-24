from __future__ import annotations

import time
from typing import Literal

from discord import Attachment, Embed, HTTPException, Interaction
from discord.app_commands import Group, checks, default_permissions, describe, guild_only
from discord.ext import commands

from core import i18n
from core.discord_utils import GUILD, GUILD_INSTALL

_IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
_MAX_BYTES = 10 * 1024 * 1024
_COOLDOWN_SECONDS = 30


class GuildProfileCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._last_change: dict[int, float] = {}

    profile_group = Group(
        name="botprofile", description=".",
        allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL
    )

    @staticmethod
    def _can_manage(ctx: Interaction) -> bool:
        return ctx.guild is not None and (ctx.permissions.manage_guild or ctx.user.id == ctx.guild.owner_id)

    @staticmethod
    async def _read_image(ctx: Interaction, image: Attachment) -> bytes | None:
        if image.content_type not in _IMAGE_TYPES:
            await ctx.followup.send(await i18n.t(ctx.user.id, "guild_profile.bad_type"), ephemeral=True)
            return None
        if image.size > _MAX_BYTES:
            await ctx.followup.send(await i18n.t(ctx.user.id, "guild_profile.too_large"), ephemeral=True)
            return None
        return await image.read()

    async def _apply(self, ctx: Interaction, field: Literal["avatar", "banner"], image: Attachment | None) -> None:
        if not self._can_manage(ctx):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "guild_profile.no_permission"), ephemeral=True)
            return
        wait = self._last_change.get(ctx.guild_id, 0) + _COOLDOWN_SECONDS - time.monotonic()
        if wait > 0:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "guild_profile.cooldown", seconds=int(wait) + 1), ephemeral=True)
            return
        self._last_change[ctx.guild_id] = time.monotonic()
        await ctx.response.defer(ephemeral=True)

        data = None
        if image is not None:
            data = await self._read_image(ctx, image)
            if data is None:
                return

        try:
            await ctx.guild.me.edit(**{field: data})
        except HTTPException as e:
            if e.status == 429:
                text = await i18n.t(ctx.user.id, "guild_profile.rate_limited")
            else:
                text = await i18n.t(ctx.user.id, "guild_profile.rejected", reason=e.text or await i18n.t(ctx.user.id, "guild_profile.unknown_error"))
            await ctx.followup.send(text, ephemeral=True)
            return

        outcome = "updated" if data is not None else "reset"
        await ctx.followup.send(await i18n.t(ctx.user.id, f"guild_profile.{field}_{outcome}"), ephemeral=True)

    @profile_group.command(name="avatar", description="Set Contore's avatar in this server (leave blank to reset)")
    @describe(image="The new avatar (PNG, JPEG, GIF, or WebP)")
    @default_permissions(manage_guild=True)
    @guild_only()
    @checks.has_permissions(manage_guild=True)
    async def botprofile_avatar(self, ctx: Interaction, image: Attachment | None = None):
        await self._apply(ctx, "avatar", image)

    @profile_group.command(name="banner", description="Set Contore's banner in this server (leave blank to reset)")
    @describe(image="The new banner (PNG, JPEG, GIF, or WebP)")
    @default_permissions(manage_guild=True)
    @guild_only()
    @checks.has_permissions(manage_guild=True)
    async def botprofile_banner(self, ctx: Interaction, image: Attachment | None = None):
        await self._apply(ctx, "banner", image)

    @profile_group.command(name="view", description="See Contore's current avatar and banner in this server")
    @guild_only()
    async def botprofile_view(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        me = ctx.guild.me
        embed = Embed(title=i18n.tr(lang, "guild_profile.view_title", name=me.display_name, guild=ctx.guild.name), color=0xF52754)
        avatar = me.guild_avatar
        banner = me.guild_banner
        embed.description = i18n.tr(
            lang, "guild_profile.view_body",
            avatar=i18n.tr(lang, "guild_profile.custom" if avatar else "guild_profile.default"),
            banner=i18n.tr(lang, "guild_profile.custom" if banner else "guild_profile.default")
        )
        embed.set_thumbnail(url=me.display_avatar.url)
        if me.display_banner:
            embed.set_image(url=me.display_banner.url)
        await ctx.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(GuildProfileCog(bot))
