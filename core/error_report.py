from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import traceback
from dataclasses import dataclass
from io import BytesIO
from types import TracebackType

from discord import Client, Embed, File, Interaction
from discord.utils import utcnow

import config

log = logging.getLogger(__name__)

DUPLICATE_WINDOW = 600
SEND_INTERVAL = 2.0
MAX_QUEUE = 50
EMBED_COLOR = 0xED4245

_ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None]


@dataclass
class _Report:
    exc_info: _ExcInfo
    where: str
    details: list[tuple[str, str]]


_client: Client | None = None
_loop: asyncio.AbstractEventLoop | None = None
_queue: asyncio.Queue[_Report] | None = None
_worker: asyncio.Task | None = None
_seen: dict[str, list] = {}


def install(client: Client) -> None:
    global _client, _loop, _queue, _worker
    _client = client
    _loop = asyncio.get_running_loop()
    _queue = asyncio.Queue(MAX_QUEUE)
    _worker = _loop.create_task(_run(), name="error-report-worker")
    logging.getLogger().addHandler(_LogHandler())


class _LogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)

    def emit(self, record: logging.LogRecord) -> None:
        if not record.exc_info or record.exc_info[0] is None or record.name == __name__:
            return
        where = f"log `{record.name}`: {record.getMessage()}"
        _enqueue(_Report(record.exc_info, where, []))


def report(error: BaseException, *, where: str, interaction: Interaction | None = None) -> None:
    details = _interaction_details(interaction) if interaction is not None else []
    _enqueue(_Report((type(error), error, error.__traceback__), where, details))


def _interaction_details(interaction: Interaction) -> list[tuple[str, str]]:
    command = interaction.command
    name = f"/{command.qualified_name}" if command is not None else f"{interaction.type.name} interaction"
    details = [("Command", name), ("User", f"{interaction.user} (`{interaction.user.id}`)")]
    if interaction.guild_id is not None:
        guild = interaction.guild.name if interaction.guild is not None else "unknown"
        details.append(("Server", f"{guild} (`{interaction.guild_id}`)"))
    else:
        details.append(("Server", "Direct messages"))
    if interaction.channel_id is not None:
        details.append(("Channel", f"<#{interaction.channel_id}>"))
    namespace = getattr(interaction, "namespace", None)
    if namespace is not None and command is not None:
        arguments = ", ".join(f"{key}={value!r}" for key, value in namespace.__dict__.items())
        if arguments:
            details.append(("Arguments", arguments[:1000]))
    return details


def _enqueue(item: _Report) -> None:
    if _loop is None or _queue is None:
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is _loop:
        _put(item)
    else:
        _loop.call_soon_threadsafe(_put, item)


def _put(item: _Report) -> None:
    try:
        _queue.put_nowait(item)
    except asyncio.QueueFull:
        pass


def _fingerprint(exc_info: _ExcInfo) -> str:
    frames = traceback.extract_tb(exc_info[2])
    last = frames[-1] if frames else None
    where = f"{last.filename}:{last.lineno}" if last else ""
    return hashlib.sha1(f"{exc_info[0].__qualname__}|{where}|{exc_info[1]}".encode()).hexdigest()


def _should_send(key: str) -> int | None:
    now = time.monotonic()
    entry = _seen.get(key)
    if entry is not None and now - entry[0] <= DUPLICATE_WINDOW:
        entry[1] += 1
        return None
    skipped = entry[1] if entry is not None else 0
    _seen[key] = [now, 0]
    for stale in [k for k, (at, count) in _seen.items() if now - at > DUPLICATE_WINDOW and not count]:
        del _seen[stale]
    return skipped


async def _run() -> None:
    while True:
        item = await _queue.get()
        try:
            await _send(item)
        except Exception:
            log.warning("couldn't upload an error report to Contore HQ", exc_info=True)
        await asyncio.sleep(SEND_INTERVAL)


async def _send(item: _Report) -> None:
    key = _fingerprint(item.exc_info)
    skipped = _should_send(key)
    if skipped is None:
        return
    channel = _client.get_channel(config.CONTORE_HQ) or await _client.fetch_channel(config.CONTORE_HQ)

    exc_type, exc, _ = item.exc_info
    embed = Embed(title=f"{exc_type.__name__}: {exc}"[:256], description=item.where[:4000], color=EMBED_COLOR, timestamp=utcnow())
    for name, value in item.details:
        embed.add_field(name=name, value=value[:1024], inline=name != "Arguments")
    footer = f"Error {key[:8]}"
    if skipped:
        footer += f" · {skipped} identical report{'s' if skipped != 1 else ''} skipped since the last one"
    embed.set_footer(text=footer)
    text = "".join(traceback.format_exception(*item.exc_info))
    await channel.send(embed=embed, file=File(BytesIO(text.encode()), filename="traceback.txt"))
