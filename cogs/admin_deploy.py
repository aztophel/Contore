from __future__ import annotations

import io

from discord import File, Interaction, app_commands
from discord.ext import commands

from core import i18n
from core.permissions import is_owner
from deploy.update_command import DeployOutcome, check_for_updates, deploy, rollback

_MESSAGE_LIMIT = 2000
_FENCE_OVERHEAD = len("\n```\n\n```")


def _fit_error(summary: str, error_log: str, lang: str = i18n.DEFAULT_LANGUAGE) -> tuple[str, File | None]:
    error_log = error_log.strip()
    if not error_log:
        return summary[:_MESSAGE_LIMIT], None
    error_log = error_log.replace("```", "'''")
    budget = _MESSAGE_LIMIT - len(summary) - _FENCE_OVERHEAD
    if len(error_log) <= budget:
        return f"{summary}\n```\n{error_log}\n```", None
    note = "\n" + i18n.tr(lang, "deploy.error_attached")
    budget -= len(note) + 2
    tail = error_log[-budget:] if budget > 40 else ""
    text = f"{summary}{note}" + (f"\n```\n…{tail}\n```" if tail else "")
    return text[:_MESSAGE_LIMIT], File(io.BytesIO(error_log.encode()), filename="deploy-error.txt")


class DeployCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    deploy_group = app_commands.Group(name="deploy", description=".")

    async def _report(self, ctx: Interaction, outcome: DeployOutcome) -> None:
        if outcome.ok:
            await ctx.followup.send(outcome.summary[:_MESSAGE_LIMIT], ephemeral=True)
        else:
            text, file = _fit_error(outcome.summary, outcome.error_log, await i18n.get_user_language(ctx.user.id))
            if file is not None:
                await ctx.followup.send(text, file=file, ephemeral=True)
            else:
                await ctx.followup.send(text, ephemeral=True)
        if outcome.restart:
            await self.bot.close()

    @deploy_group.command(name="check", description="Check whether the remote repo has unpulled commits")
    @is_owner()
    async def deploy_check(self, ctx: Interaction):
        await ctx.response.defer(ephemeral=True)
        _, msg = await check_for_updates(lang=await i18n.get_user_language(ctx.user.id))
        await ctx.followup.send(msg)

    @deploy_group.command(
        name="pull",
        description="Pull a branch, restart onto it, and automatically roll back if it fails to start"
    )
    @app_commands.describe(branch="Branch to deploy", force="Restart even if already up to date")
    @is_owner()
    async def deploy_pull(self, ctx: Interaction, branch: str = "master", force: bool = False):
        await ctx.response.defer(ephemeral=True)
        await self._report(ctx, await deploy(branch, force=force, lang=await i18n.get_user_language(ctx.user.id)))

    @deploy_group.command(name="rollback", description="Hard-reset to a specific commit and restart")
    @app_commands.describe(commit="Commit hash to roll back to")
    @is_owner()
    async def deploy_rollback(self, ctx: Interaction, commit: str):
        await ctx.response.defer(ephemeral=True)
        await self._report(ctx, await rollback(commit, lang=await i18n.get_user_language(ctx.user.id)))


async def setup(bot: commands.Bot):
    await bot.add_cog(DeployCog(bot))
