from __future__ import annotations

from ..ability import Ability
from ..ability_util import attacker_breaks_mold
from ..fixed import modify
from ..registry import register_ability


def _halve_vs(slug: str, display: str, types: frozenset[str]):
    @register_ability(slug)
    class _Resist(Ability):
        async def _weaken(self, ctx, owner, stat: int) -> int | None:
            if owner is not ctx.current_target or ctx.move_type not in types or attacker_breaks_mold(ctx):
                return None
            return modify(stat, 0.5)

        async def on_source_modify_atk(self, ctx, owner, stat: int) -> int | None:
            return await self._weaken(ctx, owner, stat)

        async def on_source_modify_spa(self, ctx, owner, stat: int) -> int | None:
            return await self._weaken(ctx, owner, stat)
    _Resist.__name__ = display.replace(" ", "") + "Ability"
    return _Resist


ThickFat = _halve_vs("thick-fat", "Thick Fat", frozenset({"Fire", "Ice"}))
Heatproof = _halve_vs("heatproof", "Heatproof", frozenset({"Fire"}))


async def _heatproof_burn(self, ctx, owner, damage: int, source: str = "") -> int | None:
    if source == "status" and owner.vitals.status == "burn":
        return max(1, damage // 2)
    return None


Heatproof.on_indirect_damage = _heatproof_burn
