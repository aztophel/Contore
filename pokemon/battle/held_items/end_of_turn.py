from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice, randint

from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.stat_keys import STAGE_KEYS

from ..ability_util import ABILITY_STATUS_IMMUNITY, lose_held_item
from ..items import HeldItem, _item_classes, register_item
from ..volatile import Confusion
from ..text import bt, status_name

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


def _consume(owner: Battler, ctx: Context) -> None:
    owner.berry_used = True
    owner.last_consumed_berry = owner.identity.held_item
    lose_held_item(owner, ctx)


@register_item("Leftovers")
class Leftovers(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.vitals.hp >= owner.vitals.max_hp:
            return
        heal = max(1, owner.vitals.max_hp // 16)
        owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + heal)
        ctx.log(bt("held_items.end_of_turn.owner_restored_little_hp", owner=owner.name, heal=heal))


@register_item("Black Sludge")
class BlackSludge(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        if "Poison" in owner.identity.types:
            if owner.vitals.hp >= owner.vitals.max_hp:
                return
            heal = max(1, owner.vitals.max_hp // 16)
            owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + heal)
            ctx.log(bt("held_items.end_of_turn.owner_restored_little_hp_2", owner=owner.name, heal=heal))
        else:
            dmg = max(1, owner.vitals.max_hp // 8)
            dmg = await owner.consult_reduce("on_indirect_damage", ctx, dmg, "item")
            if dmg > 0:
                owner.vitals.hp = max(0, owner.vitals.hp - dmg)
                ctx.log(bt("held_items.end_of_turn.owner_hurt_black_sludge", owner=owner.name, dmg=dmg))


def _status_orb(item_name: str, status: str, display: str) -> type[HeldItem]:
    @register_item(item_name)
    class _StatusOrb(HeldItem):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.vitals.status:
                return
            immune = ABILITY_STATUS_IMMUNITY.get(owner.identity.ability_slug, frozenset())
            if status in immune:
                return
            owner.vitals.status = status
            ctx.log(bt("held_items.end_of_turn.owner_afflicted_display", owner=owner.name, display=display))
    _StatusOrb.__name__ = display.replace(" ", "") + "Item"
    return _StatusOrb


FlameOrb = _status_orb("Flame Orb", "burn", "Flame Orb")
ToxicOrb = _status_orb("Toxic Orb", "bad_poison", "Toxic Orb")


@register_item("Sitrus Berry")
class SitrusBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        if not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
            return
        heal = 30 if ctx.ruleset.number == 3 else max(1, owner.vitals.max_hp // 4)
        if owner.identity.ability_slug == "cheek-pouch":
            heal += max(1, owner.vitals.max_hp // 3)
        owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + heal)
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.owner_sitrus_berry_restored", owner=owner.name, heal=heal))


@register_item("Oran Berry")
class OranBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        if not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
            return
        heal = min(10, owner.vitals.max_hp - owner.vitals.hp)
        owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + heal)
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.owner_oran_berry_restored", owner=owner.name, heal=heal))


@register_item("Lum Berry")
class LumBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        has_confusion = owner.has(Confusion)
        if not (owner.vitals.status or has_confusion):
            return
        if owner.vitals.status:
            ctx.log(bt("held_items.end_of_turn.owner_lum_berry_cured", owner=owner.name, title=status_name(owner.vitals.status)))
            owner.vitals.status = None
        if has_confusion:
            owner.remove(Confusion, ctx.engine.events)
            ctx.log(bt("held_items.end_of_turn.owner_lum_berry_snapped", owner=owner.name))
        _consume(owner, ctx)


def _cure_status_berry(item_name: str, status: str, display: str) -> type[HeldItem]:
    @register_item(item_name)
    class _CureStatusBerry(HeldItem):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.berry_used or owner.vitals.status != status:
                return
            owner.vitals.status = None
            _consume(owner, ctx)
            ctx.log(bt(f"held_items.end_of_turn.cure_berry.{status}", owner=owner.name, display=display))
    _CureStatusBerry.__name__ = display.replace(" ", "") + "Item"
    return _CureStatusBerry


CheriBerry = _cure_status_berry("Cheri Berry", "paralysis", "Cheri Berry")
ChestoBerry = _cure_status_berry("Chesto Berry", "sleep", "Chesto Berry")
RawstBerry = _cure_status_berry("Rawst Berry", "burn", "Rawst Berry")
AspearBerry = _cure_status_berry("Aspear Berry", "freeze", "Aspear Berry")


@register_item("Pecha Berry")
class PechaBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used or owner.vitals.status not in ("poison", "bad_poison"):
            return
        owner.vitals.status = None
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.owner_pecha_berry_cured", owner=owner.name))


@register_item("Persim Berry")
class PersimBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used or not owner.has(Confusion):
            return
        owner.remove(Confusion, ctx.engine.events)
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.owner_persim_berry_snapped", owner=owner.name))


PINCH_BERRY_NATURE_CONFLICT = {
    "Figy Berry": ("attack", "spicy"),
    "Wiki Berry": ("special-attack", "dry"),
    "Mago Berry": ("speed", "sweet"),
    "Aguav Berry": ("special-defense", "bitter"),
    "Iapapa Berry": ("defense", "sour"),
}
_PINCH_HP_BERRIES = tuple(PINCH_BERRY_NATURE_CONFLICT)


def pinch_limit(ctx: Context, owner: Battler) -> int:
    div = 2 if ctx.ruleset.number >= 4 and owner.effective_ability() == "gluttony" else 4
    return owner.vitals.max_hp // div


def _pinch_hp_berry(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _PinchHPBerry(HeldItem):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.berry_used:
                return
            gen, max_hp = ctx.ruleset.number, owner.vitals.max_hp
            limit = max_hp // 2 if gen <= 6 else pinch_limit(ctx, owner)
            if not (0 < owner.vitals.hp <= limit):
                return
            heal = max(1, max_hp // 8 if gen <= 6 else (max_hp // 2 if gen == 7 else max_hp // 3))
            owner.vitals.hp = min(owner.vitals.max_hp, owner.vitals.hp + heal)
            ctx.log(bt("held_items.end_of_turn.owner_item_name_restored", owner=owner.name, item_name=item_name, heal=heal))
            disliked, taste = PINCH_BERRY_NATURE_CONFLICT[item_name]
            mod = NATURE_MODS.get(owner.identity.nature)
            if mod and mod[1] == disliked and not owner.has(Confusion):
                owner.add(Confusion(turns_remaining=randint(2, 5)), ctx.engine.events)
                ctx.log(bt("held_items.end_of_turn.confused_by_taste", owner=owner.name, item_name=item_name, taste=bt(f"tastes.{taste}")))
            _consume(owner, ctx)
    _PinchHPBerry.__name__ = item_name.replace(" ", "") + "Item"
    return _PinchHPBerry


for _name in _PINCH_HP_BERRIES:
    _pinch_hp_berry(_name)


_PINCH_STAT_BERRIES = {
    "Liechi Berry": "atk", "Ganlon Berry": "def", "Salac Berry": "spe",
    "Petaya Berry": "spa", "Apicot Berry": "spd"
}


def _pinch_stat_berry(item_name: str, stat: str) -> type[HeldItem]:
    @register_item(item_name)
    class _PinchStatBerry(HeldItem):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.berry_used:
                return
            if not (0 < owner.vitals.hp <= pinch_limit(ctx, owner)):
                return
            msg = await owner.clamp_stage(ctx, stat, 1)
            _consume(owner, ctx)
            ctx.log(bt("held_items.end_of_turn.item_activated_with_message", owner=owner.name, item_name=item_name, message=msg) if msg else
                     bt("held_items.end_of_turn.owner_item_name_activated", owner=owner.name, item_name=item_name))
    _PinchStatBerry.__name__ = item_name.replace(" ", "") + "Item"
    return _PinchStatBerry


for _name, _stat in _PINCH_STAT_BERRIES.items():
    _pinch_stat_berry(_name, _stat)


@register_item("Starf Berry")
class StarfBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        if not (0 < owner.vitals.hp <= pinch_limit(ctx, owner)):
            return
        eligible = [s for s in STAGE_KEYS if owner.stages.get(s, 0) < 6]
        if not eligible:
            return
        stat = choice(eligible)
        msg = await owner.clamp_stage(ctx, stat, 2)
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.starf_berry_activated_with_message", owner=owner.name, message=msg) if msg else
                 bt("held_items.end_of_turn.owner_starf_berry_activated", owner=owner.name))


@register_item("Lansat Berry")
class LansatBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used or owner.lansat_active:
            return
        if not (0 < owner.vitals.hp <= pinch_limit(ctx, owner)):
            return
        owner.lansat_active = True
        _consume(owner, ctx)
        ctx.log(bt("held_items.end_of_turn.owner_lansat_berry_heightened", owner=owner.name))

    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if owner is not ctx.user or not owner.lansat_active:
            return None
        return stage + 2


def _berries_answer_update() -> None:
    for name, cls in list(_item_classes.items()):
        if name.endswith(" Berry") and cls.__module__ == __name__ and hasattr(cls, "on_end_turn"):
            setattr(cls, "on_update", cls.on_end_turn)


_berries_answer_update()


Leftovers.residual_order = BlackSludge.residual_order = (5, 4)
Leftovers.residual_order_gen4 = BlackSludge.residual_order_gen4 = (10, 4)
