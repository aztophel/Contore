from __future__ import annotations

from discord import Interaction, Member, app_commands

from config import OWNER_ID

__all__ = ["OWNER_ID", "is_owner", "is_admin"]


def is_owner():
    async def predicate(ctx: Interaction) -> bool:
        return ctx.user.id == OWNER_ID
    return app_commands.check(predicate)


def is_admin(ctx: Interaction) -> bool:
    if ctx.user.id == OWNER_ID:
        return True
    if not isinstance(ctx.user, Member):
        return False
    perms = ctx.user.guild_permissions
    return (
        perms.manage_guild and perms.manage_channels and perms.manage_nicknames
        and perms.manage_roles and perms.ban_members and perms.kick_members
    )
