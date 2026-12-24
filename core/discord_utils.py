from __future__ import annotations

import re

from discord import AllowedMentions, Member, Object
from discord.app_commands import AppCommandContext, AppInstallationType

GUILD = AppCommandContext(guild=True)
GUILD_INSTALL = AppInstallationType(guild=True)
ALL = AppCommandContext(guild=True, dm_channel=True, private_channel=True)
ALL_INSTALLS = AppInstallationType(guild=True, user=True)

_THAI_COMBINING = r"\u0E00-\u0E7F"
_DEVANAGARI_COMBINING = r"\u0900-\u097F"
VALID_SLASH_COMMAND_NAME = re.compile(
    r"^[-_\w " + _THAI_COMBINING + _DEVANAGARI_COMBINING + r"]{1,32}$"
)


def get_highest_role(member: Member):
    return max(member.roles, key=lambda r: r.position)


def pings_in_template(template: str) -> AllowedMentions:
    return AllowedMentions(
        everyone="@everyone" in template or "@here" in template, users=True,
        roles=[Object(int(role_id)) for role_id in re.findall(r"<@&(\d+)>", template)]
    )
