from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice, randint

from pokemon.dex.natures import NATURE_MODS
from pokemon.dex.stat_keys import STAGE_KEYS, CORE_STAGE_KEYS

from ..ability_util import ABILITY_STATUS_IMMUNITY, lose_held_item, makes_contact
from ..items import HeldItem, _item_classes, register_item
from ..volatile_base import Confusion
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
        healed = owner.heal(max(1, owner.vitals.max_hp // 16))
        if healed:
            ctx.log(bt("held_items.end_of_turn.owner_restored_little_hp", owner=owner.name, heal=healed))


@register_item("Black Sludge")
class BlackSludge(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        if "Poison" in owner.identity.types:
            if owner.vitals.hp >= owner.vitals.max_hp:
                return
            healed = owner.heal(max(1, owner.vitals.max_hp // 16))
            if healed:
                ctx.log(bt("held_items.end_of_turn.owner_restored_little_hp_2", owner=owner.name, heal=healed))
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
        if owner.fainted or owner.berry_used or owner.heal_prevented():
            return
        if not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
            return
        heal = 30 if ctx.ruleset.number == 3 else max(1, owner.vitals.max_hp // 4)
        if owner.identity.ability_slug == "cheek-pouch":
            heal += max(1, owner.vitals.max_hp // 3)
        healed = owner.heal(heal)
        _consume(owner, ctx)
        if healed:
            ctx.log(bt("held_items.end_of_turn.owner_sitrus_berry_restored", owner=owner.name, heal=healed))


@register_item("Oran Berry")
class OranBerry(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used or owner.heal_prevented():
            return
        if not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
            return
        heal = min(10, owner.vitals.max_hp - owner.vitals.hp)
        healed = owner.heal(heal)
        _consume(owner, ctx)
        if healed:
            ctx.log(bt("held_items.end_of_turn.owner_oran_berry_restored", owner=owner.name, heal=healed))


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
    "Figy Berry": ("atk", "spicy"),
    "Wiki Berry": ("spa", "dry"),
    "Mago Berry": ("spe", "sweet"),
    "Aguav Berry": ("spd", "bitter"),
    "Iapapa Berry": ("def", "sour")
}
_PINCH_HP_BERRIES = tuple(PINCH_BERRY_NATURE_CONFLICT)


def pinch_limit(ctx: Context, owner: Battler) -> int:
    div = 2 if ctx.ruleset.number >= 4 and owner.effective_ability() == "gluttony" else 4
    return owner.vitals.max_hp // div


def _pinch_hp_berry(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _PinchHPBerry(HeldItem):
        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.berry_used or owner.heal_prevented():
                return
            gen, max_hp = ctx.ruleset.number, owner.vitals.max_hp
            limit = max_hp // 2 if gen <= 6 else pinch_limit(ctx, owner)
            if not (0 < owner.vitals.hp <= limit):
                return
            heal = max(1, max_hp // 8 if gen <= 6 else (max_hp // 2 if gen == 7 else max_hp // 3))
            healed = owner.heal(heal)
            if healed:
                ctx.log(bt("held_items.end_of_turn.owner_item_name_restored", owner=owner.name, item_name=item_name, heal=healed))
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


@register_item("Sticky Barb")
class StickyBarb(HeldItem):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.effective_ability() == "magic-guard":
            return
        dmg = max(1, owner.vitals.max_hp // 8)
        owner.vitals.hp = max(0, owner.vitals.hp - dmg)
        ctx.log(bt("held_items.gap_fill.sticky_barb_hurt", owner=owner.name, dmg=dmg))

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        attacker = ctx.user
        if (owner in ctx.targets and makes_contact(ctx) and not attacker.fainted and not attacker.identity.held_item
                and attacker is not owner):
            attacker.identity.held_item = owner.identity.held_item
            owner.identity.held_item = None
            ctx.engine.sync_ability_and_item(attacker)
            ctx.engine.sync_ability_and_item(owner)
            ctx.log(bt("held_items.gap_fill.sticky_barb_moved", attacker=attacker.name, owner=owner.name))


@register_item("Enigma Berry")
class EnigmaBerry(HeldItem):
    consumable = True

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.result.effectiveness <= 1.0 or owner.fainted or owner.vitals.hp >= owner.vitals.max_hp or owner.heal_prevented():
            return
        heal = max(1, owner.vitals.max_hp // 4)
        owner.heal(heal)
        _consume(owner, ctx)
        ctx.log(bt("held_items.gap_fill.berry_restored", owner=owner.name, berry="Enigma Berry", heal=heal))


@register_item("Leppa Berry")
class LeppaBerry(HeldItem):
    consumable = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        slot = next((s for s in owner.moves.slots if s.pp <= 0 < s.max_pp), None)
        if slot is None:
            return
        slot.pp = min(slot.max_pp, 10)
        _consume(owner, ctx)
        ctx.log(bt("held_items.gap_fill.leppa", owner=owner.name, move=ctx.engine.moves.spec(slot.move_slug).display_name))


@register_item("Micle Berry")
class MicleBerry(HeldItem):
    consumable = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used or owner.vitals.hp > owner.vitals.max_hp // 4 or owner.vitals.hp <= 0:
            return
        owner.micle_ready = True
        _consume(owner, ctx)
        ctx.log(bt("held_items.gap_fill.micle", owner=owner.name))

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, accuracy: float) -> float | None:
        if owner is ctx.user and owner.micle_ready:
            owner.micle_ready = False
            return accuracy * 1.2
        return None


@register_item("Berry Juice")
class BerryJuice(HeldItem):
    consumable = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.heal_prevented() or not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
            return
        heal = owner.heal(20)
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.gap_fill.berry_restored", owner=owner.name, berry="Berry Juice", heal=heal))


def _heal_berry_gen2(name: str, amount: int):
    @register_item(name)
    class _OldBerry(HeldItem):
        consumable = True

        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
                return
            heal = owner.heal(amount)
            _consume(owner, ctx)
            ctx.log(bt("held_items.gap_fill.berry_restored", owner=owner.name, berry=name, heal=heal))
    return _OldBerry


_heal_berry_gen2("Berry", 10)
_heal_berry_gen2("Gold Berry", 30)


def _cure_berry_gen2(name: str, statuses: tuple[str, ...], confusion: bool = False):
    @register_item(name)
    class _OldCure(HeldItem):
        consumable = True

        async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
            if owner.fainted or owner.berry_used:
                return
            cured = False
            if owner.vitals.status in statuses:
                owner.vitals.status, owner.vitals.status_turns, owner.vitals.toxic_counter = None, 0, 0
                cured = True
            if confusion and owner.has(Confusion):
                owner.remove(Confusion, ctx.engine.events)
                cured = True
            if cured:
                _consume(owner, ctx)
                ctx.log(bt("held_items.gap_fill.berry_cured", owner=owner.name, berry=name))
    return _OldCure


_cure_berry_gen2("Burnt Berry", ("freeze",))
_cure_berry_gen2("Ice Berry", ("burn",))
_cure_berry_gen2("Mint Berry", ("sleep",))
_cure_berry_gen2("PRZ Cure Berry", ("paralysis",))
_cure_berry_gen2("PSN Cure Berry", ("poison", "bad_poison"))
_cure_berry_gen2("Bitter Berry", (), confusion=True)
_cure_berry_gen2("Miracle Berry", ("burn", "freeze", "paralysis", "poison", "bad_poison", "sleep"), confusion=True)


@register_item("Mystery Berry")
class MysteryBerry(HeldItem):
    consumable = True

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted or owner.berry_used:
            return
        slot = next((s for s in owner.moves.slots if s.pp <= 0 < s.max_pp), None)
        if slot is None:
            return
        slot.pp = min(slot.max_pp, 5)
        _consume(owner, ctx)
        ctx.log(bt("held_items.gap_fill.leppa", owner=owner.name, move=ctx.engine.moves.spec(slot.move_slug).display_name))


_CURES = {
    "Cheri Berry": ("paralysis",), "Chesto Berry": ("sleep",), "Pecha Berry": ("poison", "bad_poison"), "Rawst Berry": ("burn",),
    "Aspear Berry": ("freeze",), "Lum Berry": ("paralysis", "sleep", "poison", "bad_poison", "burn", "freeze")
}


async def eat_stolen_berry(ctx: MoveContext, eater: Battler, berry: str, *, message: str = "held_items.gap_fill.ate_stolen_berry") -> None:
    eater.ate_berry = True
    ctx.log(bt(message, owner=eater.name, berry=berry))
    if berry in ("Sitrus Berry", "Enigma Berry"):
        eater.heal(max(1, eater.vitals.max_hp // 4))
    elif berry in ("Oran Berry", "Berry"):
        eater.heal(10)
    elif berry == "Gold Berry":
        eater.heal(30)
    elif berry in _PINCH_HP_BERRIES:
        eater.heal(max(1, eater.vitals.max_hp // 3))
    elif berry in _PINCH_STAT_BERRIES:
        msg = await eater.clamp_stage(ctx, _PINCH_STAT_BERRIES[berry], 1)
        if msg:
            ctx.log(msg)
    elif berry == "Starf Berry":
        stat = choice([s for s in CORE_STAGE_KEYS if eater.stages.get(s, 0) < 6] or ["atk"])
        msg = await eater.clamp_stage(ctx, stat, 2)
        if msg:
            ctx.log(msg)
    elif berry in _CURES:
        if eater.vitals.status in _CURES[berry]:
            eater.vitals.status, eater.vitals.status_turns, eater.vitals.toxic_counter = None, 0, 0
        if berry == "Lum Berry" and eater.has(Confusion):
            eater.remove(Confusion, ctx.engine.events)
    elif berry == "Persim Berry" and eater.has(Confusion):
        eater.remove(Confusion, ctx.engine.events)
