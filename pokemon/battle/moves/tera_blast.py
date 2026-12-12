# TODO: this can probably be folded into some other file
from __future__ import annotations
from typing import TYPE_CHECKING

from ..basic_move import BasicMove
from ..context import MoveContext
from ..move_spec import MoveCategory
from ..registry import register_move

if TYPE_CHECKING:
    from ..battler import Battler


@register_move("tera-blast")
class TeraBlastMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target: Battler, type_name: str) -> str | None:
        user = ctx.user
        return user.tera_type if user.terastallized and user.tera_type else None

    async def on_modify_category(self, ctx: MoveContext, target: Battler, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        if not user.terastallized:
            return None
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL
