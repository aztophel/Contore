from __future__ import annotations
from typing import TYPE_CHECKING

import math

from ..ability_util import lose_held_item
from ..fixed import modify_raw
from ..items import HeldItem, register_item
from ..move_spec import MoveFlag, COPYING_BOOST
from ..text import bt

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


@register_item("Big Root")
class BigRoot(HeldItem):
    async def on_modify_incoming_drain(self, ctx: MoveContext, owner: Battler, amount: int) -> int | None:
        if ctx.ruleset.number <= 4:
            return math.floor(amount * 1.3)
        return modify_raw(amount, 5324)


@register_item("Power Herb")
class PowerHerb(HeldItem):
    pass


@register_item("Covert Cloak")
class CovertCloak(HeldItem):
    async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
        if owner not in ctx.targets or ctx.secondary_on_user:
            return None
        return 0


@register_item("Clear Amulet")
class ClearAmulet(HeldItem):
    async def on_stat_drop_immunity(self, ctx: Context, owner: Battler, stat_key: str) -> bool | None:
        ctx.log(bt("held_items.misc_items.owner_clear_amulet_prevents", owner=owner.name))
        return True


@register_item("Throat Spray")
class ThroatSpray(HeldItem):
    async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
        if owner is not ctx.user or owner.fainted or not ctx.move.has_flag(MoveFlag.SOUND):
            return
        msg = await owner.clamp_stage(ctx, "spa", 1)
        if msg:
            ctx.log(msg)
        lose_held_item(owner, ctx)


def _terrain_seed(item_name: str, terrain: str, stat: str) -> type[HeldItem]:
    @register_item(item_name)
    class _Seed(HeldItem):
        async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or ctx.field.terrain != terrain:
                return
            msg = await owner.clamp_stage(ctx, stat, 1)
            ctx.log(msg or bt("held_items.misc_items.owner_used_item_name", owner=owner.name, item_name=item_name))
            lose_held_item(owner, ctx)
    _Seed.__name__ = item_name.replace(" ", "") + "Item"
    return _Seed


for _n, _t, _s in (("Electric Seed", "electric", "def"), ("Grassy Seed", "grassy", "def"), ("Misty Seed", "misty", "spd"), ("Psychic Seed", "psychic", "spd")):
    _terrain_seed(_n, _t, _s)


def _hit_booster(item_name: str, move_type: str, stat: str) -> type[HeldItem]:
    @register_item(item_name)
    class _HitBooster(HeldItem):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if owner not in ctx.targets or owner.fainted or damage <= 0 or ctx.move.spec.type_name != move_type:
                return
            msg = await owner.clamp_stage(ctx, stat, 1)
            ctx.log(msg or bt("held_items.misc_items.owner_used_item_name", owner=owner.name, item_name=item_name))
            lose_held_item(owner, ctx)
    _HitBooster.__name__ = item_name.replace(" ", "") + "Item"
    return _HitBooster


for _n, _ty, _s in (("Absorb Bulb", "Water", "spa"), ("Luminous Moss", "Water", "spd"), ("Cell Battery", "Electric", "atk"), ("Snowball", "Ice", "atk")):
    _hit_booster(_n, _ty, _s)


@register_item("Ability Shield")
class AbilityShield(HeldItem):
    pass


@register_item("Room Service")
class RoomService(HeldItem):
    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or not ctx.field.trick_room or owner.stages.get("spe", 0) <= -6:
            return
        msg = await owner.clamp_stage(ctx, "spe", -1)
        lose_held_item(owner, ctx)
        if msg:
            ctx.log(msg)


@register_item("Mirror Herb")
class MirrorHerb(HeldItem):
    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        pending, owner.mirror_boosts = owner.mirror_boosts, {}
        if not pending or owner.fainted:
            return
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_mirror_herb", owner=owner.name))
        token = COPYING_BOOST.set(True)
        try:
            for stat, amount in pending.items():
                msg = await owner.clamp_stage(ctx, stat, amount)
                if msg:
                    ctx.log(msg)
        finally:
            COPYING_BOOST.reset(token)


@register_item("Float Stone")
class FloatStone(HeldItem):
    async def on_modify_weight(self, ctx, owner: Battler, weight_kg: float) -> float | None:
        return weight_kg / 2.0


@register_item("Shed Shell")
class ShedShell(HeldItem):
    pass


@register_item("Loaded Dice")
class LoadedDice(HeldItem):
    async def on_modify_hits(self, ctx: MoveContext, owner: Battler, min_hits: int, max_hits: int) -> tuple[int, int] | None:
        if owner is ctx.user and max_hits == 5 and min_hits == 2:
            return 4, 5
        return None


@register_item("Adrenaline Orb")
class AdrenalineOrb(HeldItem):
    consumable = True

    async def on_stat_lowered(self, ctx, owner: Battler, key: str, diff: int) -> None:
        if key == "atk" and not hasattr(ctx, "move") and not owner.fainted:
            msg = await owner.clamp_stage(ctx, "spe", 1)
            lose_held_item(owner, ctx)
            if msg:
                ctx.log(msg)
