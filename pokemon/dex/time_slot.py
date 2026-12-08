from __future__ import annotations

from datetime import datetime


def time_slot() -> str:
    hour = datetime.now().hour
    if 6 <= hour < 16:
        return "day"
    if 16 <= hour < 20:
        return "afternoon"
    return "night"
