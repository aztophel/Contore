from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

import discord

from core.emoji import EMOJI_SERVER_PREFIX, emoji_server_guild_ids

from .plan import APP, APP_EMOJI_LIMIT, Allocator, Plan, Target
from .spec import Source

MAX_EMOJIS_ERROR_CODES = { 30008, 30018 }
MAX_RATELIMIT_WAIT = 60.0


@dataclass
class ServerInfo:
    guild: discord.Guild
    static_used: int
    animated_used: int

    @property
    def static_free(self) -> int:
        return max(0, self.guild.emoji_limit - self.static_used)

    @property
    def animated_free(self) -> int:
        return max(0, self.guild.emoji_limit - self.animated_used)


@dataclass
class Inventory:
    app_emojis: list[discord.Emoji]
    servers: list[ServerInfo]
    unreachable: list[int]

    def by_name(self) -> dict[str, tuple[str | int, discord.Emoji]]:
        found: dict[str, tuple[str | int, discord.Emoji]] = {}
        for info in self.servers:
            for emoji in info.guild.emojis:
                found[emoji.name] = (info.guild.id, emoji)
        for emoji in self.app_emojis:
            found[emoji.name] = (APP, emoji)
        return found

    def targets(self) -> list[Target]:
        out = [Target(APP, max(0, APP_EMOJI_LIMIT - len(self.app_emojis)), label="application emojis")]
        out += [Target(s.guild.id, s.static_free, s.animated_free, s.guild.name) for s in self.servers]
        return out


def make_client() -> discord.Client:
    return discord.Client(intents=discord.Intents(emojis_and_stickers=True), max_ratelimit_timeout=MAX_RATELIMIT_WAIT)


def fmt_wait(seconds: float) -> str:
    seconds = max(0, round(seconds))
    if seconds < 90:
        return f"{seconds}s"
    minutes = -(-seconds // 60)
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60}h {minutes % 60:02d}m"


async def connect(token: str) -> discord.Client:
    discord.utils.setup_logging(level=logging.WARNING)
    client = make_client()
    await client.login(token)
    return client


async def read_inventory(client: discord.Client, prefix: str = EMOJI_SERVER_PREFIX) -> Inventory:
    app_emojis = await client.fetch_application_emojis()
    servers, unreachable = [], []
    for gid in await emoji_server_guild_ids(client, prefix):
        try:
            guild = await client.fetch_guild(gid)
        except discord.HTTPException:
            unreachable.append(gid)
            continue
        animated = sum(1 for e in guild.emojis if e.animated)
        servers.append(ServerInfo(guild, len(guild.emojis) - animated, animated))
    return Inventory(app_emojis, servers, unreachable)


@dataclass
class UploadResult:
    uploaded: list[tuple[str, discord.Emoji, str | int]] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    stranded: list[str] = field(default_factory=list)
    retry_in: float | None = None


async def upload(
    client: discord.Client, inventory: Inventory, plan: Plan,
    load: Callable[[Source], tuple[bytes, bool]],
    log: Callable[[str], None] = print
) -> UploadResult:
    result = UploadResult()
    guilds = {s.guild.id: s.guild for s in inventory.servers}
    alloc = Allocator(inventory.targets())
    total, consecutive_failures = len(plan.uploads), 0

    for n, (spec, source, _planned) in enumerate(plan.uploads, 1):
        try:
            data, animated = load(source)
        except Exception as exc:
            result.failed.append((spec.name, f"image: {exc}"))
            log(f"[{n}/{total}] SKIP   {spec.name}: {exc}")
            continue
        while True:
            target = alloc.next_target(animated)
            if target is None:
                wait = alloc.retry_in(animated)
                if wait is not None:
                    result.retry_in = wait
                    result.stranded.extend(s.name for s, _, _ in plan.uploads[n - 1:])
                    log(f"Discord is rate limiting every server that has room; stopping. Try again in about {fmt_wait(wait)} "
                        f"(re-running resumes where it left off)")
                    return result
                result.stranded.append(spec.name)
                break
            try:
                if target.key == APP:
                    emoji = await client.create_application_emoji(name=spec.name, image=data)
                else:
                    emoji = await guilds[target.key].create_custom_emoji(name=spec.name, image=data, reason="contore emoji sync")
            except discord.RateLimited as exc:
                alloc.block(target, exc.retry_after)
                log(f"[{n}/{total}] RATE LIMITED on {target.label or target.key}: Discord says wait {fmt_wait(exc.retry_after)}")
                continue
            except discord.HTTPException as exc:
                if exc.code in MAX_EMOJIS_ERROR_CODES or (target.key == APP and "maximum" in str(exc).lower()):
                    target.exhaust(animated)
                    continue
                result.failed.append((spec.name, f"{exc.status} {exc.text}"))
                log(f"[{n}/{total}] FAIL   {spec.name}: {exc.status} {exc.text}")
                consecutive_failures += 1
                break
            target.take(animated)
            consecutive_failures = 0
            result.uploaded.append((spec.name, emoji, target.key))
            log(f"[{n}/{total}] OK     {spec.name} -> {target.label or target.key}")
            break
        if consecutive_failures >= 10:
            log("10 uploads failed in a row; stopping (fix the cause and re-run, it resumes where it left off)")
            result.stranded.extend(s.name for s, _, _ in plan.uploads[n:])
            break
    return result
