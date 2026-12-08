from __future__ import annotations

import asyncio
import sys
import traceback
from datetime import datetime, timedelta
from typing import Coroutine

_background_tasks: set[asyncio.Task] = set()


def _report_task_result(task: asyncio.Task) -> None:
    _background_tasks.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        print(f"[task] {task.get_name()} failed:", file=sys.stderr)
        traceback.print_exception(type(exc), exc, exc.__traceback__)


def spawn_task(coro: Coroutine, *, name: str | None = None) -> asyncio.Task:
    """Fire-and-forget asyncio.create_task that keeps a strong reference (the loop only keeps a
    weak one, so a bare create_task can be garbage-collected mid-flight) and always reports
    exceptions instead of leaving them as 'Task exception was never retrieved'."""
    task = asyncio.create_task(coro, name=name)
    _background_tasks.add(task)
    task.add_done_callback(_report_task_result)
    return task


async def sleep_until_next_hour() -> None:
    now = datetime.now()
    next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    await asyncio.sleep((next_hour - now).total_seconds())


async def sleep_until_next_half_hour() -> None:
    now = datetime.now()
    next_half_hour = now.replace(second=0, microsecond=0) + timedelta(minutes=30 - now.minute % 30)
    await asyncio.sleep((next_half_hour - now).total_seconds())


async def sleep_until_next_quarter_hour() -> None:
    now = datetime.now()
    next_quarter = now.replace(minute=now.minute - (now.minute % 15), second=0, microsecond=0) + timedelta(minutes=15)
    await asyncio.sleep((next_quarter - now).total_seconds())
