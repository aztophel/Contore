from __future__ import annotations

from ..ability import Ability
from ..registry import register_ability


def _reactive_boost(slug: str, stat: str, display: str, label: str):
    @register_ability(slug)
    class _Reactive(Ability):
        async def on_stat_lowered(self, ctx, owner, lowered: str, diff: int) -> None:
            msg = await owner.clamp_stage(ctx, stat, 2)
            ctx.log(msg if msg else f"**{owner.name}**'s {display} raised its {label}!")
    _Reactive.__name__ = display + "Ability"
    return _Reactive


Defiant = _reactive_boost("defiant", "atk", "Defiant", "Attack")
Competitive = _reactive_boost("competitive", "spa", "Competitive", "Sp. Atk")


@register_ability("liquid-ooze")
class LiquidOoze(Ability):
    async def on_modify_drain(self, ctx, owner, amount: int) -> int | None:
        targets = getattr(ctx, "targets", None)
        if targets is not None and owner not in targets:
            return None
        move = getattr(ctx, "move", None)
        if ctx.ruleset.number <= 4 and move is not None and move.spec.slug == "dream-eater":
            return None
        return -amount
