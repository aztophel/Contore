from __future__ import annotations

import os
import re
from unicodedata import normalize

from discord import HTTPException


EMOJI_SERVER_PREFIX = "Contore Emojis"


def emoji_name(text: str) -> str:
    base = normalize("NFKD", text).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-zA-Z0-9_]+", "_", base.replace("-", "_").replace("'", "")).strip("_")
    name = re.sub(r"_+", "_", base.strip("_"))
    if len(name) < 2:
        name = (name + "_x")[:2]
    return name[:32].lower()


async def emoji_server_guild_ids(bot, prefix: str = EMOJI_SERVER_PREFIX) -> list[int]:
    ids = [int(raw) for raw in re.split(r"[,\s]+", os.environ.get("EMOJI_GUILD_IDS", "")) if raw.isdigit()]
    async for guild in bot.fetch_guilds(limit=None):
        if guild.name.startswith(prefix):
            ids.append(guild.id)
    return list(dict.fromkeys(ids))


async def fetch_emoji_server_emojis(bot) -> list:
    found: list = []
    for guild_id in await emoji_server_guild_ids(bot):
        try:
            guild = await bot.fetch_guild(guild_id)
        except HTTPException as exc:
            print(f"[emoji] cannot read emoji server {guild_id} ({exc.status}); is the bot in it?")
            continue
        found.extend(guild.emojis)
    return found


def descape(name: str) -> str:
    return (name.replace("\\", "\\\\")
                .replace("*", "\\*")
                .replace("`", "\\`")
                .replace("-", "\\-")
                .replace("_", "\\_")
                .replace("|", "\\|")
                .replace("~", "\\~")
                .replace("#", "\\#")
                .replace("[", "\\[")
                .replace("@everyone", "@\u200beveryone")
                .replace("@here", "@\u200bhere")
                .replace("<@", "\\<@"))


def custom_hash(user_id: int) -> int:
    x = (user_id + 0x8b9d2434e465e150) & 0xFFFFFFFFFFFFFFFF
    x ^= (x >> 33)
    x *= 0xff51afd7ed558ccd
    x &= 0xFFFFFFFFFFFFFFFF
    x ^= (x >> 33)

    hue = x % 360
    saturation = 0.65
    lightness = 0.85

    def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
        c = (1 - abs(2 * l - 1)) * s
        h_prime = h / 60
        xx = c * (1 - abs(h_prime % 2 - 1))

        if 0 <= h_prime < 1:
            r1, g1, b1 = c, xx, 0
        elif 1 <= h_prime < 2:
            r1, g1, b1 = xx, c, 0
        elif 2 <= h_prime < 3:
            r1, g1, b1 = 0, c, xx
        elif 3 <= h_prime < 4:
            r1, g1, b1 = 0, xx, c
        elif 4 <= h_prime < 5:
            r1, g1, b1 = xx, 0, c
        else:
            r1, g1, b1 = c, 0, xx

        m = l - c / 2
        return int((r1 + m) * 255), int((g1 + m) * 255), int((b1 + m) * 255)

    r, g, b = _hsl_to_rgb(hue, saturation, lightness)
    return (r << 16) | (g << 8) | b


def custom_hash_string(text: str) -> int:
    x = 0
    for char in text:
        x = (x * 69 + ord(char) * 0x69696969) & 0xFFFFFFFF
    return custom_hash(x)
