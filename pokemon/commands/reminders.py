from __future__ import annotations

import asyncio
import logging
import time

from discord.ext.commands import Bot

from pokemon.commands import repository
from pokemon.commands.breeding import _schedule_breed_notification
from pokemon.commands.collection import notify_hunt_ready

log = logging.getLogger(__name__)

_hunt_notify_tasks: dict[int, asyncio.Task] = {}


def schedule_hunt_notification(bot, user_id: int, ready_at_ts: float) -> None:
    old = _hunt_notify_tasks.get(user_id)
    if old and not old.done():
        old.cancel()
    delay = max(0.0, ready_at_ts - time.time())
    _hunt_notify_tasks[user_id] = asyncio.create_task(notify_hunt_ready(bot, user_id, delay))


async def restore_pending_reminders(bot: Bot) -> None:
    await bot.wait_until_ready()
    now = time.time()
    hunts = breeds = 0
    try:
        for user_id, ready_at in await repository.get_all_hunt_cooldowns():
            if ready_at > now:
                schedule_hunt_notification(bot, user_id, ready_at)
                hunts += 1
        for pokemon_id, owner_id, ready_at in await repository.get_all_breed_cooldowns():
            if ready_at > now:
                _schedule_breed_notification(bot, owner_id, pokemon_id, ready_at)
                breeds += 1
    except Exception:
        log.exception("could not restore pending hunt/breed reminders")
        return
    print(f"[bot] pokemon: restored {hunts} hunt and {breeds} breed reminders")
