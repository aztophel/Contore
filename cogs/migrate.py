"""`/migrate`: copies Contore's per-server data (levelling, achievements, tags,
role automation, leave message, settings, ...) from another server into the
one the command is run in. All of the actual work lives in
`core/migration.py`; this cog is the Discord-facing half -- who's allowed to
run it, the "this can't transfer cleanly, continue?" prompt, and refreshing
the in-memory caches that would otherwise keep serving the new server's
pre-migration state.

Run it in the NEW server, naming the old one:

    /migrate source:<old server>

Both servers require Administrator: the new one because this overwrites
settings and XP there, the old one so nobody can copy another server's data
just by knowing its ID. Contore has to still be in the old server (that's how
roles and channels are matched up by name). Nothing in the old server is
changed.
"""
from __future__ import annotations
import re
import sys
import traceback

from discord import Embed, Forbidden, Guild, HTTPException, Interaction, NotFound, app_commands
from discord.app_commands import Choice, allowed_contexts, autocomplete, default_permissions, describe
from discord.ext import commands

import core.db as db
from config import OWNER_ID
from core.migration import MigrationPlan, apply_plan, build_plan
from core.views import Yes

_GREEN, _ORANGE, _RED = 0x24AB38, 0xFFA500, 0xFF0000

# Guild IDs currently being migrated from or into. Two overlapping runs
# touching the same server would interleave their plans and writes.
_ACTIVE: set[int] = set()


def _bullets(lines: list[str], limit: int) -> str:
    """`lines` as a bullet list, cut short (with a count of what's left out)
    to stay inside Discord's embed size limits."""
    out: list[str] = []
    used = 0
    for i, line in enumerate(lines):
        entry = f"• {line}"[:limit - 60]
        if used + len(entry) + 1 > limit - 40:
            out.append(f"…and {len(lines) - i} more")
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
    """Drops everything cached for the destination server, so the migrated
    data is what the next message sees rather than whatever was cached
    before. (Other modules are looked up in `sys.modules` instead of imported:
    if a cog failed to load there's nothing cached in it to refresh.)"""
    db.db_clear_levelling_guild_cache(dest_id)
    db.db_clear_achievement_guild_cache(dest_id)
    tags = sys.modules.get("cogs.tags")
    if tags is not None:
        tags._invalidate_tag_cache(dest_id)


async def _sync_submission_pool(dest_id: int) -> None:
    """Approved Truth/Dare/WYR questions are served from in-memory lists
    that are only built at startup, so questions that were just copied have
    to be added to them by hand."""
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
        if dest is None or not (ctx.permissions.administrator or ctx.user.id == OWNER_ID):
            await ctx.response.send_message("You need to be an administrator of this server to do that.", ephemeral=True)
            return
        await ctx.response.defer(ephemeral=True)

        # Same answer whether the server doesn't exist, Contore isn't in it, or
        # the caller isn't an admin there -- so this can't be used to probe
        # which servers the bot is in.
        digits = re.sub(r"\D", "", source)
        src = self.bot.get_guild(int(digits)) if digits else None
        if src is None or not await _is_admin_in(src, ctx.user.id):
            await ctx.followup.send(
                "I couldn't find a server with that ID that you're an administrator of. Contore needs to still "
                "be in the old server, and you need to be an administrator there as well as here.")
            return
        if src.id == dest.id:
            await ctx.followup.send("That's this server! Run this in the **new** server and pick the old one as the source.")
            return
        if src.id in _ACTIVE or dest.id in _ACTIVE:
            await ctx.followup.send("A migration involving one of those servers is already running. Give it a minute.")
            return

        _ACTIVE.update((src.id, dest.id))
        try:
            await self._run(ctx, src, dest)
        except Exception as e:
            traceback.print_exception(type(e), e, e.__traceback__)
            await ctx.edit_original_response(
                content=None, view=None, embed=Embed(
                    colour=_RED, title="Migration failed",
                    description=f"`{e.__class__.__name__}: {str(e)[:500]}`\n\nThe whole migration runs in a single "
                                f"transaction, so **nothing was changed**."))
        finally:
            _ACTIVE.difference_update((src.id, dest.id))

    async def _run(self, ctx: Interaction, src: Guild, dest: Guild):
        plan = await build_plan(src, dest)
        if plan.row_count == 0:
            if plan.warnings:       # there was data, but none of it could be matched up
                await ctx.followup.send(f"Nothing from **{src.name}** could be migrated:\n"
                                        + _bullets(plan.warnings, 1800))
            else:
                await ctx.followup.send(f"I couldn't find any Contore data for **{src.name}** to migrate.")
            return

        if plan.warnings:
            if not await self._confirm(ctx, plan):
                return
        else:
            await ctx.followup.send(embed=Embed(colour=_ORANGE, description=f"⏳ Migrating from **{src.name}**…"))

        await apply_plan(plan)
        _refresh_caches(dest.id)
        if plan.has("submissions"):
            await _sync_submission_pool(dest.id)

        notes = list(plan.notes)
        if plan.has("levelling_users") or plan.has("achievements_earned"):
            notes.append("Level and achievement reward **roles** aren't handed out retroactively. Members get them "
                         "the next time they level up or earn the achievement.")
        notes.append(f"Nothing in **{src.name}** was changed or removed.")

        embed = Embed(colour=_GREEN, title="✅ Migration complete",
                      description=f"Copied Contore's data from **{src.name}** into **{dest.name}**.")
        embed.add_field(name="Copied", value=_bullets(plan.summary_lines(), 1000), inline=False)
        embed.add_field(name="Notes", value=_bullets(notes, 1000), inline=False)
        await ctx.edit_original_response(content=None, embed=embed, view=None)

    async def _confirm(self, ctx: Interaction, plan: MigrationPlan) -> bool:
        """Shows everything that won't transfer cleanly and asks whether to
        go ahead anyway. Returns True only on an explicit yes."""
        embed = Embed(
            colour=_ORANGE, title="⚠️ Some data can't be carried over exactly",
            description=(f"Migrating **{plan.source_name}** → **{plan.dest_name}**.\n\n"
                         + _bullets(plan.warnings, 3300)
                         + "\n\n**Continue anyway?** Nothing has been changed yet."))
        embed.add_field(name="What will be copied", value=_bullets(plan.summary_lines(), 1000), inline=False)
        if plan.notes:
            embed.add_field(name="Notes", value=_bullets(plan.notes, 600), inline=False)

        view = Yes(users=[ctx.user.id],
                   confirm={"embed": Embed(colour=_ORANGE, description=f"⏳ Migrating from **{plan.source_name}**…")},
                   deny={"embed": Embed(colour=_RED, description="Migration cancelled. Nothing was changed.")},
                   timeout=300)
        await ctx.followup.send(embed=embed, view=view)
        await view.wait()
        if view.value is None:
            await ctx.edit_original_response(
                content=None, view=None,
                embed=Embed(colour=_RED, description="Timed out waiting for an answer. Nothing was changed."))
        return bool(view.value)


async def setup(bot: commands.Bot):
    await bot.add_cog(MigrateCog(bot))
