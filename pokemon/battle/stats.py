from __future__ import annotations

from pokemon.dex.stat_keys import STAGE_ALIASES

from .battler import Battler
from .context import MoveContext
from .side_conditions import Mist


async def apply_stat_change(
    ctx: MoveContext, recipient: Battler, stat: str, delta: int,
    *, silent_subject: bool = False,
) -> str:
    key = STAGE_ALIASES.get(stat, stat)
    user = getattr(ctx, "user", None)
    from_foe = delta < 0 and user is not None and recipient is not user

    if from_foe:
        side = ctx.target_side(recipient)
        if side.has(Mist):
            msg = f"**{recipient.name}** is protected by Mist!"
            ctx.log(msg)
            return msg

    msg = await recipient.clamp_stage(ctx, key, delta, from_foe=from_foe, silent_subject=silent_subject)
    if msg:
        ctx.log(msg)
    return msg
