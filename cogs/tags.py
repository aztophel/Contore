from __future__ import annotations

import json
import re

from discord import AllowedMentions, Attachment, Embed, Guild, Interaction, Member, Message
from discord.app_commands import Choice, Group, checks, autocomplete, default_permissions, describe, guild_only
from discord.ext import commands

import core.db as db
from core import i18n
from core.attachments import persist_attachment
from core.discord_utils import GUILD, GUILD_INSTALL
from core.text import cmd_mention

_TAG_TRIGGER_CACHE: dict[int, dict[str, str]] = {}


async def _get_guild_tag_triggers(guild_id: int) -> dict[str, str]:
    cached = _TAG_TRIGGER_CACHE.get(guild_id)
    if cached is None:
        rows = await db.get_pool().fetch(
            "SELECT name, trigger_phrase FROM tags WHERE guild_id=$1 AND trigger_phrase IS NOT NULL", guild_id)
        cached = {r["trigger_phrase"]: r["name"] for r in rows}
        _TAG_TRIGGER_CACHE[guild_id] = cached
    return cached


async def _handle_tag_trigger(message: Message) -> bool:
    triggers = await _get_guild_tag_triggers(message.guild.id)
    trig_name = triggers.get(message.content.strip().lower())
    if not trig_name:
        return False
    tag = await db.db_get_tag(message.guild.id, trig_name)
    if not tag:
        return False
    await db.db_bump_tag_uses(message.guild.id, trig_name)
    content, embed = _render_tag(tag)
    try:
        await message.channel.send(content=content, embed=embed, allowed_mentions=AllowedMentions.none())
    except Exception:
        pass
    return True


def _invalidate_tag_cache(guild_id: int):
    _TAG_TRIGGER_CACHE.pop(guild_id, None)


def _render_tag(tag: dict) -> tuple[str | None, Embed | None]:
    embed = None
    if tag.get("embed_data"):
        d = json.loads(tag["embed_data"])
        embed = Embed(
            title=d.get("title") or None, description=d.get("description") or None,
            color=d.get("color", 0x5865F2)
        )
        if d.get("image"):
            embed.set_image(url=d["image"])
        if d.get("thumbnail"):
            embed.set_thumbnail(url=d["thumbnail"])
    elif tag.get("image_url"):
        embed = Embed(color=0x2B2D31)
        embed.set_image(url=tag["image_url"])
    return tag["content"] or None, embed


async def _check_tag_automod_violation(guild: Guild, member: Member, content: str) -> str | None:
    try:
        rules = await guild.fetch_automod_rules()
    except Exception:
        return None
    lowered = content.lower()
    member_role_ids = {r.id for r in member.roles}
    for rule in rules:
        try:
            if not rule.enabled:
                continue
            if not any("block" in a.type.name.lower() for a in rule.actions):
                continue
            if member_role_ids & {r.id for r in rule.exempt_roles}:
                continue
            meta = rule.trigger
            for kw in meta.keyword_filter:
                body = re.escape(kw.strip("*"))
                if kw.startswith("*") and kw.endswith("*"):
                    rx = re.compile(body, re.IGNORECASE)
                elif kw.startswith("*"):
                    rx = re.compile(body + r"$", re.IGNORECASE)
                elif kw.endswith("*"):
                    rx = re.compile(r"^" + body, re.IGNORECASE)
                else:
                    rx = re.compile(r"\b" + body + r"\b", re.IGNORECASE)
                if rx.search(lowered):
                    return rule.name
            for pat in meta.regex_patterns:
                try:
                    if re.search(pat, content, re.IGNORECASE):
                        return rule.name
                except re.error:
                    continue
        except Exception:
            continue
    return None


async def _tag_content_passes_automod(ctx: Interaction, content: str) -> bool:
    if not content or not ctx.guild:
        return True
    violated = await _check_tag_automod_violation(ctx.guild, ctx.user, content)
    if violated:
        send = ctx.followup.send if ctx.response.is_done() else ctx.response.send_message
        await send(await i18n.t(ctx.user.id, "tags.automod", rule=violated), ephemeral=True)
        return False
    return True


class TagsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    tag_group = Group(name="tag", description=".", allowed_contexts=GUILD, allowed_installs=GUILD_INSTALL)

    async def _tag_name_autocomplete(self, ctx: Interaction, current: str) -> list[Choice[str]]:
        if not ctx.guild_id:
            return []
        tags = await db.db_get_all_tags(ctx.guild_id)
        return [Choice(name=t["name"], value=t["name"]) for t in tags if current.lower() in t["name"]][:25]

    @tag_group.command(name="add", description="Save a new tag (canned response)")
    @describe(content="The tag's text content (leave blank for an image-only tag)", image="An image to attach to the tag")
    async def tag_add(self, ctx: Interaction, name: str, content: str = None, image: Attachment = None):
        if len(name) > 32 or not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.bad_name_long"), ephemeral=True)
            return
        if not content and not image:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.needs_content"), ephemeral=True)
            return
        if await db.db_get_tag(ctx.guild_id, name):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.exists", name=name.lower(), command=cmd_mention("tag edit")), ephemeral=True)
            return
        if await db.db_get_tag_restrict(ctx.guild_id) and not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.creation_restricted"), ephemeral=True)
            return
        if content and not await _tag_content_passes_automod(ctx, content):
            return

        await ctx.response.defer(ephemeral=True)
        image_url = await persist_attachment(self.bot, image) if image else None
        await db.db_save_tag(ctx.guild_id, name, content or "", ctx.user.id, image_url)
        _invalidate_tag_cache(ctx.guild_id)
        await ctx.followup.send(await i18n.t(ctx.user.id, "tags.saved", name=name.lower(), command=cmd_mention("tag get")))

    @tag_group.command(name="embed", description="Create or update a rich embed tag")
    @describe(
        title="Embed title", description="Embed description", color="Hex color, e.g. #FF0000",
        image="Image to embed (attachment, takes priority over image_url)", image_url="Image to embed (URL)",
        thumbnail="Thumbnail (attachment, takes priority over thumbnail_url)", thumbnail_url="Thumbnail (URL)",
        plain_content="Plain text sent alongside the embed"
    )
    @autocomplete(name=_tag_name_autocomplete)
    async def tag_embed(
        self, ctx: Interaction, name: str, title: str = None, description: str = None,
        color: str = None, image: Attachment = None, image_url: str = None,
        thumbnail: Attachment = None, thumbnail_url: str = None, plain_content: str = None
    ):
        if len(name) > 32 or not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.bad_name"), ephemeral=True)
            return
        existing = await db.db_get_tag(ctx.guild_id, name)
        if not existing and await db.db_get_tag_restrict(ctx.guild_id) and not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.creation_restricted"), ephemeral=True)
            return
        if existing and existing["creator_id"] != ctx.user.id and not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.edit_forbidden"), ephemeral=True)
            return
        check_text = " ".join(filter(None, [title, description, plain_content]))
        if check_text and not await _tag_content_passes_automod(ctx, check_text):
            return

        await ctx.response.defer(ephemeral=True)
        embed_data = json.loads(existing["embed_data"]) if existing and existing.get("embed_data") else {}
        if title is not None:
            embed_data["title"] = title
        if description is not None:
            embed_data["description"] = description
        if color is not None:
            try:
                embed_data["color"] = int(color.lstrip("#"), 16)
                if not 0 <= embed_data["color"] <= 0xFFFFFF:
                    raise ValueError(color)
            except ValueError:
                await ctx.followup.send(await i18n.t(ctx.user.id, "tags.bad_color"))
                return
        if image is not None:
            embed_data["image"] = await persist_attachment(self.bot, image)
        elif image_url is not None:
            embed_data["image"] = image_url
        if thumbnail is not None:
            embed_data["thumbnail"] = await persist_attachment(self.bot, thumbnail)
        elif thumbnail_url is not None:
            embed_data["thumbnail"] = thumbnail_url

        if not embed_data.get("title") and not embed_data.get("description") and not embed_data.get("image"):
            await ctx.followup.send(await i18n.t(ctx.user.id, "tags.embed_needs_content"))
            return

        content = plain_content if plain_content is not None else (existing["content"] if existing else "")
        if existing:
            await db.db_update_tag_embed(ctx.guild_id, name, embed_data, content)
        else:
            await db.db_save_tag(ctx.guild_id, name, content, ctx.user.id)
            await db.db_update_tag_embed(ctx.guild_id, name, embed_data)
        _invalidate_tag_cache(ctx.guild_id)
        await ctx.followup.send(await i18n.t(ctx.user.id, "tags.embed_saved", name=name.lower()))

    @tag_group.command(name="get", description="Fetch a saved tag")
    @autocomplete(name=_tag_name_autocomplete)
    async def tag_get(self, ctx: Interaction, name: str):
        tag = await db.db_get_tag(ctx.guild_id, name)
        if not tag:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.not_found", name=name.lower()), ephemeral=True)
            return
        await db.db_bump_tag_uses(ctx.guild_id, name)
        content, embed = _render_tag(tag)
        await ctx.response.send_message(content=content, embed=embed, allowed_mentions=AllowedMentions.none())

    @tag_group.command(name="edit", description="Edit a tag's plain content")
    @autocomplete(name=_tag_name_autocomplete)
    async def tag_edit(self, ctx: Interaction, name: str, content: str):
        tag = await db.db_get_tag(ctx.guild_id, name)
        if not tag:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.not_found", name=name.lower()), ephemeral=True)
            return
        if tag["creator_id"] != ctx.user.id and not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.edit_forbidden"), ephemeral=True)
            return
        if not await _tag_content_passes_automod(ctx, content):
            return
        await db.db_bump_tag_uses(ctx.guild_id, name)
        await db.db_update_tag_content(ctx.guild_id, name, content)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.updated", name=name.lower()), ephemeral=True)

    @tag_group.command(name="delete", description="Delete a tag")
    @autocomplete(name=_tag_name_autocomplete)
    async def tag_delete(self, ctx: Interaction, name: str):
        tag = await db.db_get_tag(ctx.guild_id, name)
        if not tag:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.not_found", name=name.lower()), ephemeral=True)
            return
        if tag["creator_id"] != ctx.user.id and not ctx.user.guild_permissions.manage_guild:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.delete_forbidden"), ephemeral=True)
            return
        await db.db_delete_tag(ctx.guild_id, name)
        _invalidate_tag_cache(ctx.guild_id)
        await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.deleted", name=name.lower()), ephemeral=True)

    @tag_group.command(name="list", description="List every saved tag in this server")
    async def tag_list(self, ctx: Interaction):
        lang = await i18n.get_user_language(ctx.user.id)
        tags = await db.db_get_all_tags(ctx.guild_id)
        if not tags:
            await ctx.response.send_message(i18n.tr(lang, "tags.list_empty"), ephemeral=True)
            return
        lines = []
        for t in tags:
            flags = []
            if t.get("embed_data") or t.get("image_url"):
                flags.append(i18n.tr(lang, "tags.flag_media"))
            if t.get("trigger_phrase"):
                flags.append(i18n.tr(lang, "tags.flag_trigger", phrase=t["trigger_phrase"]))
            flag_str = f" ({', '.join(flags)})" if flags else ""
            lines.append(i18n.tr(lang, "tags.list_line", name=t["name"], uses=f"{t['uses']:,}", creator=t["creator_id"], flags=flag_str))
        embed = Embed(title=i18n.tr(lang, "tags.list_title", guild=ctx.guild.name, count=f"{len(tags):,}"), description="\n".join(lines)[:4000], color=0x5865F2)
        await ctx.response.send_message(embed=embed, ephemeral=True, allowed_mentions=AllowedMentions.none())

    @tag_group.command(name="trigger", description="Set the exact message that fires a tag (Manage Server)")
    @default_permissions(manage_guild=True)
    @guild_only()
    @describe(phrase="The exact message that should trigger this tag (leave blank to clear)")
    @autocomplete(name=_tag_name_autocomplete)
    @checks.has_permissions(manage_guild=True)
    async def tag_trigger(self, ctx: Interaction, name: str, phrase: str = None):
        if not ctx.permissions.manage_guild:
            return
        tag = await db.db_get_tag(ctx.guild_id, name)
        if not tag:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.not_found", name=name.lower()), ephemeral=True)
            return
        if phrase and len(phrase) > 64:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.trigger_too_long"), ephemeral=True)
            return
        if not await db.db_set_tag_trigger(ctx.guild_id, name, phrase):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "tags.trigger_taken"), ephemeral=True)
            return
        _invalidate_tag_cache(ctx.guild_id)
        key = "tags.trigger_set" if phrase else "tags.trigger_removed"
        await ctx.response.send_message(await i18n.t(ctx.user.id, key, name=name.lower(), phrase=phrase), ephemeral=True)

    @tag_group.command(name="config", description="Restrict tag creation to server managers only")
    @default_permissions(manage_guild=True)
    @guild_only()
    @checks.has_permissions(manage_guild=True)
    async def tag_config(self, ctx: Interaction, restrict_creation: bool):
        if not ctx.permissions.manage_guild:
            return
        await db.db_set_tag_restrict(ctx.guild_id, restrict_creation)
        key = "tags.config_restricted" if restrict_creation else "tags.config_open"
        await ctx.response.send_message(await i18n.t(ctx.user.id, key), ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message: Message):
        if message.author.id == self.bot.user.id or message.guild is None:
            return
        await _handle_tag_trigger(message)


async def setup(bot: commands.Bot):
    await bot.add_cog(TagsCog(bot))
