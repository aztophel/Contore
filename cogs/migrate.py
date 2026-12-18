from __future__ import annotations

import logging
import re
import sys

from discord import Embed, Forbidden, Guild, HTTPException, Interaction, NotFound, app_commands
from discord.app_commands import Choice, allowed_contexts, autocomplete, default_permissions, describe
from discord.ext import commands

import core.db as db
from config import OWNER_ID
from core import i18n
from core.migration import MigrationPlan, apply_plan, build_plan
from core.views import Yes

log = logging.getLogger(__name__)

_GREEN, _ORANGE, _RED = 0x24AB38, 0xFFA500, 0xFF0000

_ACTIVE: set[int] = set()


def _bullets(lines: list[str], limit: int, lang: str = i18n.DEFAULT_LANGUAGE) -> str:
    out: list[str] = []
    used = 0
    for i, line in enumerate(lines):
        entry = f"• {line}"[:limit - 60]
        if used + len(entry) + 1 > limit - 40:
            out.append(i18n.tr(lang, "migrate.more", count=len(lines) - i))
            break
        out.append(entry)
        used += len(entry) + 1
    return "\n".join(out)


async def _is_admin_in(guild: Guild, user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except (NotFound, Forbidden, HTTPException):
            return False
    return member.guild_permissions.administrator


def _refresh_caches(dest_id: int) -> None:
    db.db_clear_levelling_guild_cache(dest_id)
    db.db_clear_achievement_guild_cache(dest_id)
    tags = sys.modules.get("cogs.tags")
    if tags is not None:
        tags._invalidate_tag_cache(dest_id)


async def _sync_submission_pool(dest_id: int) -> None:
    tod = sys.modules.get("cogs.truth_or_dare")
    if tod is None:
        return
    known = {e.get("sub_id") for pool in tod._TYPE_LISTS.values() for e in pool if isinstance(e, dict)}
    for sub in (await db.db_get_all_submissions()).values():
        if sub["guild_id"] == dest_id and sub["status"] == "approved" and sub["sub_id"] not in known:
            tod._TYPE_LISTS[sub["type"]].append(tod.make_submission_entry(sub))


class MigrateCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _source_autocomplete(self, ctx: Interaction, current: str) -> list[Choice[str]]:
        needle = current.strip().lower()
        choices: list[Choice[str]] = []
        for g in self.bot.guilds:
            if g.id == ctx.guild_id:
                continue
            member = g.get_member(ctx.user.id)
            if ctx.user.id != OWNER_ID and not (member and member.guild_permissions.administrator):
                continue
            if needle and needle not in g.name.lower() and needle not in str(g.id):
                continue
            choices.append(Choice(name=f"{g.name} ({g.id})"[:100], value=str(g.id)))
            if len(choices) == 25:
                break
        return choices

    @app_commands.command(name="migrate", description="Copy Contore's data from another server into this one")
    @describe(source="The server to copy from (pick from the list, or paste its ID)")
    @autocomplete(source=_source_autocomplete)
    @allowed_contexts(guilds=True, dms=False, private_channels=False)
    @default_permissions(administrator=True)
    async def migrate(self, ctx: Interaction, source: str):
        dest = ctx.guild
        lang = await i18n.get_user_language(ctx.user.id)
        if dest is None or not (ctx.permissions.administrator or ctx.user.id == OWNER_ID):
            await ctx.response.send_message(i18n.tr(lang, "migrate.need_admin"), ephemeral=True)
            return
        await ctx.response.defer(ephemeral=True)

        digits = re.sub(r"\D", "", source)
        src = self.bot.get_guild(int(digits)) if digits else None
        if src is None or not await _is_admin_in(src, ctx.user.id):
            await ctx.followup.send(i18n.tr(lang, "migrate.source_not_found"))
            return
        if src.id == dest.id:
            await ctx.followup.send(i18n.tr(lang, "migrate.same_server"))
            return
        if src.id in _ACTIVE or dest.id in _ACTIVE:
            await ctx.followup.send(i18n.tr(lang, "migrate.already_running"))
            return

        _ACTIVE.update((src.id, dest.id))
        try:
            await self._run(ctx, src, dest, lang)
        except Exception as e:
            log.error("Migration failed", exc_info=e)
            await ctx.edit_original_response(
                content=None, view=None, embed=Embed(
                    colour=_RED, title=i18n.tr(lang, "migrate.failed.title"),
                    description=i18n.tr(lang, "migrate.failed.description", error=f"{e.__class__.__name__}: {str(e)[:500]}")))
        finally:
            _ACTIVE.difference_update((src.id, dest.id))

    async def _run(self, ctx: Interaction, src: Guild, dest: Guild, lang: str):
        plan = await build_plan(src, dest, lang)
        if plan.row_count == 0:
            if plan.warnings:
                await ctx.followup.send(i18n.tr(lang, "migrate.nothing_migrated", source=src.name)
                                        + "\n" + _bullets(plan.warnings, 1800, lang))
            else:
                await ctx.followup.send(i18n.tr(lang, "migrate.no_data", source=src.name))
            return

        if plan.warnings:
            if not await self._confirm(ctx, plan, lang):
                return
        else:
            await ctx.followup.send(embed=Embed(colour=_ORANGE, description=i18n.tr(lang, "migrate.running", source=src.name)))

        await apply_plan(plan)
        _refresh_caches(dest.id)
        if plan.has("submissions"):
            await _sync_submission_pool(dest.id)

        notes = list(plan.notes)
        if plan.has("levelling_users") or plan.has("achievements_earned"):
            notes.append(i18n.tr(lang, "migrate.note.roles"))
        notes.append(i18n.tr(lang, "migrate.note.untouched", source=src.name))

        embed = Embed(colour=_GREEN, title=i18n.tr(lang, "migrate.done.title"),
                      description=i18n.tr(lang, "migrate.done.description", source=src.name, dest=dest.name))
        embed.add_field(name=i18n.tr(lang, "migrate.done.copied"), value=_bullets(plan.summary_lines(lang), 1000, lang), inline=False)
        embed.add_field(name=i18n.tr(lang, "migrate.done.notes"), value=_bullets(notes, 1000, lang), inline=False)
        await ctx.edit_original_response(content=None, embed=embed, view=None)

    async def _confirm(self, ctx: Interaction, plan: MigrationPlan, lang: str) -> bool:
        embed = Embed(
            colour=_ORANGE, title=i18n.tr(lang, "migrate.confirm.title"),
            description=(i18n.tr(lang, "migrate.confirm.intro", source=plan.source_name, dest=plan.dest_name)
                         + "\n\n" + _bullets(plan.warnings, 3300, lang)
                         + "\n\n" + i18n.tr(lang, "migrate.confirm.question")))
        embed.add_field(name=i18n.tr(lang, "migrate.confirm.copied"), value=_bullets(plan.summary_lines(lang), 1000, lang), inline=False)
        if plan.notes:
            embed.add_field(name=i18n.tr(lang, "migrate.done.notes"), value=_bullets(plan.notes, 600, lang), inline=False)

        view = Yes(users=[ctx.user.id], lang=lang,
                   confirm={"embed": Embed(colour=_ORANGE, description=i18n.tr(lang, "migrate.running", source=plan.source_name))},
                   deny={"embed": Embed(colour=_RED, description=i18n.tr(lang, "migrate.confirm.cancelled"))},
                   timeout=300)
        await ctx.followup.send(embed=embed, view=view)
        await view.wait()
        if view.value is None:
            await ctx.edit_original_response(
                content=None, view=None,
                embed=Embed(colour=_RED, description=i18n.tr(lang, "migrate.confirm.timeout")))
        return bool(view.value)


async def setup(bot: commands.Bot):
    await bot.add_cog(MigrateCog(bot))
