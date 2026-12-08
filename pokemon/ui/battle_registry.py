from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .battle_view import BattleView

ACTIVE_BATTLES: set[int] = set()
CHANNEL_BATTLES: defaultdict[int, set[BattleView]] = defaultdict(set)
