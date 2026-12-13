from __future__ import annotations

from pokemon.dex.stat_keys import STAGE_ALIASES

from .text import bt
from .battler import Battler
from .context import MoveContext
from .side_conditions import Mist


async def apply_stat_change(
    ctx: MoveContext, recipient: Battler, stat: str, delta: int,
    *, silent_subject: bool = False,
) -> str:
    key = STAGE_ALIASES.get(stat, stat)
    user = ctx.user
    from_foe = delta < 0 and recipient is not user

    if from_foe:
        side = ctx.target_side(recipient)
        if side.has(Mist):
            msg = bt("stats.protected_by_mist", recipient=recipient.name)
            ctx.log(msg)
            return msg

    msg = await recipient.clamp_stage(ctx, key, delta, from_foe=from_foe, silent_subject=silent_subject)
    if msg:
        ctx.log(msg)
    return msg
