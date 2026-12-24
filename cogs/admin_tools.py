from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from re import sub
from psutil import NoSuchProcess, AccessDenied, TimeoutExpired, process_iter
from logging import getLogger
from datetime import datetime
from typing import Awaitable, Callable

from discord import Attachment, Embed, File, Forbidden, Guild, HTTPException, Interaction, NotFound
from discord.app_commands import Choice, allowed_contexts, autocomplete, command, default_permissions, describe, guilds
from discord.ext import commands

from config import DATABASE_URL, HOME_GUILD_ID, OWNER_ID, PERMS

import core.db as db
from cogs.levelling import clear_voice_tracking
from core import i18n
from core.migration import MigrationPlan, apply_plan, build_plan
from core.permissions import is_owner
from core.views import Yes


log = getLogger(__name__)

SHUTDOWN_HOOKS: list[Callable[[], Awaitable[None]]] = []

_GREEN, _ORANGE, _RED = 0x24AB38, 0xFFA500, 0xFF0000

_ACTIVE: set[int] = set()


async def _run(*args: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="ignore"), err.decode(errors="ignore")


async def _run_git_update(lang: str) -> tuple[bool, str]:
    rc, _, err = await _run("git", "fetch", "--quiet")
    if rc != 0:
        return False, i18n.tr(lang, "admin.git.fetch_failed", error=err[:1500])

    rc, branch_out, err = await _run("git", "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        return False, i18n.tr(lang, "admin.git.no_branch", error=err[:1500])
    branch = branch_out.strip()

    rc, log_out, _ = await _run("git", "log", f"HEAD..origin/{branch}", "--oneline")
    up_to_date = rc == 0 and not log_out.strip()

    rc, _, err = await _run("git", "reset", "--hard", f"origin/{branch}")
    if rc != 0:
        return False, i18n.tr(lang, "admin.git.reset_failed", error=err[:1500])

    if up_to_date:
        return True, i18n.tr(lang, "admin.git.up_to_date", branch=branch)
    summary = log_out.strip()[:1500]
    return True, i18n.tr(lang, "admin.git.updated", branch=branch, summary=summary)


async def _graceful_shutdown(bot: commands.Bot):
    await clear_voice_tracking(bot)
    await bot.close()
    for hook in SHUTDOWN_HOOKS:
        try:
            await hook()
        except Exception as e:
            print(f"[AdminTools] shutdown hook {hook!r} failed: {e}")
    await db.db_close()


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


class AdminToolsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @command(name="data", description="Retrieve Contore's database")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def get_database(self, ctx: Interaction):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.defer(ephemeral=True)
        lang = await i18n.get_user_language(ctx.user.id)

        dump_path = f"/tmp/contore_backup_{int(time.time())}.sql"
        try:
            rc, _, err = await _run("pg_dump", DATABASE_URL, "-f", dump_path, "--no-owner", "--no-privileges")
            if rc != 0 or not os.path.isfile(dump_path) or os.path.getsize(dump_path) == 0:
                await ctx.followup.send(i18n.tr(lang, "admin.backup.failed", error=err[:1500]), ephemeral=True)
                return
            await ctx.followup.send(
                i18n.tr(lang, "admin.backup.done"),
                file=File(dump_path, filename=f"contore_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sql"),
                ephemeral=True)
        except FileNotFoundError:
            await ctx.followup.send(i18n.tr(lang, "admin.backup.no_pg_dump"), ephemeral=True)
        finally:
            try:
                os.remove(dump_path)
            except OSError:
                pass

    @command(name="sql", description="Execute a raw SQL query against Contore's database")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def sql_execute(self, ctx: Interaction, query: str):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        lang = await i18n.get_user_language(ctx.user.id)
        is_select = query.strip().lower().startswith(("select", "with", "show", "explain"))
        try:
            if is_select:
                rows = await db.get_pool().fetch(query)
                if not rows:
                    await ctx.response.send_message(i18n.tr(lang, "admin.sql.no_rows"), ephemeral=True)
                    return
                cols = list(rows[0].keys())
                header = " | ".join(cols)
                body = "\n".join(" | ".join(str(row[c])[:25] if row[c] is not None else "NULL" for c in cols)
                                  for row in rows[:15])
                result = f"{header}\n{'-' * min(len(header), 60)}\n{body}"
                if len(rows) > 15:
                    result += "\n" + i18n.tr(lang, "admin.sql.total_rows", count=len(rows))
                await ctx.response.send_message(f"```\n{result[:1900]}\n```", ephemeral=True)
            else:
                status = await db.get_pool().execute(query)
                await ctx.response.send_message(i18n.tr(lang, "admin.sql.executed", status=status), ephemeral=True)
        except Exception as e:
            await ctx.response.send_message(i18n.tr(lang, "admin.sql.error", error=e), ephemeral=True)

    @command(name="update", description="Pull the latest code from git and restart")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def update(self, ctx: Interaction):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.defer(ephemeral=True)
        lang = await i18n.get_user_language(ctx.user.id)

        ok, message = await _run_git_update(lang)
        if not ok:
            await ctx.followup.send(i18n.tr(lang, "admin.update.failed", message=message))
            return

        await ctx.followup.send(i18n.tr(lang, "admin.update.restarting", message=message))
        await _graceful_shutdown(self.bot)
        os.execv(sys.executable, [sys.executable] + sys.argv)

    @command(name="open", description="Download and run an arbitrary Python file")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def open_python(self, ctx: Interaction, program: Attachment):
        if ctx.user.id != OWNER_ID or not program.filename.endswith(".py"):
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.open.starting", filename=program.filename), ephemeral=True)
        await program.save(program.filename)
        if sys.platform.startswith("win"):
            subprocess.Popen(
                f"start python -c \"from time import sleep; from subprocess import run; "
                f"sleep(5); run('python \\\"{program.filename}\\\"')\"", shell=True)
        else:
            os.system(f"lxterminal --title=\"{program.filename}\" -e \"source venv/bin/activate; python './{program.filename}'\"")

    @command(name="install", description="Install a Python package")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def install(self, ctx: Interaction, package: str):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.defer(ephemeral=True)
        lang = await i18n.get_user_language(ctx.user.id)
        try:
            rc, out, err = await _run(sys.executable, "-m", "pip", "install", package)
            if rc == 0:
                await ctx.followup.send(i18n.tr(lang, "admin.install.done", package=package))
            else:
                await ctx.followup.send(i18n.tr(lang, "admin.install.failed", error=err[:1500]))
        except Exception as e:
            await ctx.followup.send(i18n.tr(lang, "admin.install.error", error=e))

    @command(name="stop", description="Kill Contore")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def stop(self, ctx: Interaction):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.stop.exiting"), ephemeral=True)
        await _graceful_shutdown(self.bot)
        sys.exit()

    @command(name="terminate", description="Stop all other bots")
    @guilds(HOME_GUILD_ID)
    @default_permissions(PERMS)
    @is_owner()
    async def terminate(self, ctx: Interaction):
        if ctx.user.id != OWNER_ID:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.not_allowed"), ephemeral=True)
            return
        await ctx.response.send_message(await i18n.t(ctx.user.id, "admin.terminate.starting"))
        try:
            current_pid = os.getpid()
            terminal_names = (
                ["cmd.exe", "powershell.exe", "pwsh.exe"] if os.name == "nt"
                else ["python", "bash", "sh", "zsh", "fish", "xterm", "gnome-terminal-server", "konsole"]
            )
            for process in process_iter(attrs=["pid", "name"]):
                try:
                    pid, name = process.info["pid"], process.info["name"]
                    if pid != current_pid and name in terminal_names:
                        process.terminate()
                        process.wait(timeout=5)
                except (NoSuchProcess, AccessDenied, TimeoutExpired):
                    continue
        except Exception as e:
            await ctx.channel.send(str(e))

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

    @command(name="migrate", description="Copy Contore's data from another server into this one")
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

        digits = sub(r"\D", "", source)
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
                    description=i18n.tr(lang, "migrate.failed.description", error=f"{e.__class__.__name__}: {str(e)[:500]}")
                )
            )
        finally:
            _ACTIVE.difference_update((src.id, dest.id))

    async def _run(self, ctx: Interaction, src: Guild, dest: Guild, lang: str):
        plan = await build_plan(src, dest, lang)
        if plan.row_count == 0:
            if plan.warnings:
                await ctx.followup.send(i18n.tr(lang, "migrate.nothing_migrated", source=src.name)+ "\n" + _bullets(plan.warnings, 1800, lang))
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

        embed = Embed(colour=_GREEN, title=i18n.tr(lang, "migrate.done.title"), description=i18n.tr(lang, "migrate.done.description", source=src.name, dest=dest.name))
        embed.add_field(name=i18n.tr(lang, "migrate.done.copied"), value=_bullets(plan.summary_lines(lang), 1000, lang), inline=False)
        embed.add_field(name=i18n.tr(lang, "migrate.done.notes"), value=_bullets(notes, 1000, lang), inline=False)
        await ctx.edit_original_response(content=None, embed=embed, view=None)

    async def _confirm(self, ctx: Interaction, plan: MigrationPlan, lang: str) -> bool:
        embed = Embed(
            colour=_ORANGE, title=i18n.tr(lang, "migrate.confirm.title"),
            description=(
                i18n.tr(lang, "migrate.confirm.intro", source=plan.source_name, dest=plan.dest_name)
                + "\n\n" + _bullets(plan.warnings, 3300, lang)
                + "\n\n" + i18n.tr(lang, "migrate.confirm.question")
            )
        )
        embed.add_field(name=i18n.tr(lang, "migrate.confirm.copied"), value=_bullets(plan.summary_lines(lang), 1000, lang), inline=False)
        if plan.notes:
            embed.add_field(name=i18n.tr(lang, "migrate.done.notes"), value=_bullets(plan.notes, 600, lang), inline=False)

        view = Yes(
            users=[ctx.user.id], lang=lang,
            confirm={ "embed": Embed(colour=_ORANGE, description=i18n.tr(lang, "migrate.running", source=plan.source_name)) },
            deny={ "embed": Embed(colour=_RED, description=i18n.tr(lang, "migrate.confirm.cancelled")) },
            timeout=300
        )

        await ctx.followup.send(embed=embed, view=view)
        await view.wait()
        if view.value is None:
            await ctx.edit_original_response(
                content=None, view=None,
                embed=Embed(colour=_RED, description=i18n.tr(lang, "migrate.confirm.timeout"))
            )
        return bool(view.value)


async def setup(bot: commands.Bot):
    await bot.add_cog(AdminToolsCog(bot))
