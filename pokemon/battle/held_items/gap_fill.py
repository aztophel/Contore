# TODO: move these into proper files

from __future__ import annotations
from typing import TYPE_CHECKING

import random

from pokemon.dex.stat_keys import CORE_STAGE_KEYS
from pokemon.dex.type_chart import TYPE_ORDER

from ..ability_util import lose_held_item, makes_contact
from ..fixed import modify_raw
from ..items import HeldItem, register_item
from ..move_spec import MoveCategory
from ..text import bt
from ..volatile import Confusion
from .end_of_turn import _PINCH_HP_BERRIES, _PINCH_STAT_BERRIES, _consume

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import BattleContext, MoveContext


def _mtype(ctx: MoveContext) -> str:
    return ctx.move_type or ctx.move.spec.type_name


def _gem(type_name: str):
    @register_item(f"{type_name} Gem")
    class _Gem(HeldItem):
        consumable = True

        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if (owner is not ctx.user or ctx.move.category is MoveCategory.STATUS or _mtype(ctx) != type_name
                    or getattr(ctx, "gem_used", False) or ctx.ruleset.number < 5 or ctx.future_hit):
                return None
            ctx.gem_used = True
            return modify_raw(power, 6144 if ctx.ruleset.number == 5 else 5325)

        async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
            if owner is ctx.user and getattr(ctx, "gem_used", False) and owner.identity.held_item == f"{type_name} Gem":
                lose_held_item(owner, ctx)
                ctx.log(bt("held_items.gap_fill.gem_strengthened", gem=f"{type_name} Gem", owner=owner.name, move=ctx.move.spec.display_name))
    _Gem.__name__ = type_name + "Gem"
    return _Gem


for _t in TYPE_ORDER:
    _gem(_t)


def _species_item(name: str, species: set[int], *, atk=None, def_=None, spa=None, spd=None, spe=None, crit=0, untransformed=False):
    @register_item(name)
    class _SpeciesItem(HeldItem):
        def _holds(self, owner: Battler) -> bool:
            return owner.identity.species_id in species and not (untransformed and owner._pre_transform_slots is not None)

        async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
            return stage + crit if crit and owner is ctx.user and self._holds(owner) else None

    def stat_hook(stat: str, mult):
        async def handler(self, ctx, owner: Battler, value: int) -> int | None:
            if not self._holds(owner):
                return None
            m = mult(ctx) if callable(mult) else mult
            return int(value * m)
        return handler
    for stat, mult in (("atk", atk), ("def", def_), ("spa", spa), ("spd", spd), ("spe", spe)):
        if mult is not None:
            setattr(_SpeciesItem, f"on_modify_{stat}", stat_hook(stat, mult))
    _SpeciesItem.__name__ = name.replace(" ", "")
    return _SpeciesItem


_species_item("Thick Club", { 104, 105 }, atk=2)
_species_item("Deep Sea Scale", { 366 }, spd=2)
_species_item("Deep Sea Tooth", { 366 }, spa=2)
_species_item("Metal Powder", { 132 }, def_=lambda ctx: 2 if ctx.ruleset.number >= 5 else 1.5, untransformed=True)
_species_item("Quick Powder", { 132 }, spe=2, untransformed=True)
_species_item("Leek", { 83, 865 }, crit=2)
_species_item("Stick", { 83, 865 }, crit=2)
_species_item("Lucky Punch", { 113 }, crit=2)


def _orb(name: str, species: set[int], types: tuple[str, str]):
    @register_item(name)
    class _Core(HeldItem):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is ctx.user and owner.identity.species_id in species and _mtype(ctx) in types:
                return modify_raw(power, 4915)
            return None
    _Core.__name__ = name.replace(" ", "")
    return _Core


_orb("Lustrous Globe", { 484 }, ("Water", "Dragon"))
_orb("Adamant Crystal", { 483 }, ("Steel", "Dragon"))
_orb("Griseous Core", { 487 }, ("Ghost", "Dragon"))


@register_item("Pink Bow")
@register_item("Polkadot Bow")
class PinkBow(HeldItem):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        return modify_raw(power, 4505) if owner is ctx.user and _mtype(ctx) == "Normal" else None


@register_item("Float Stone")
class FloatStone(HeldItem):
    async def on_modify_weight(self, ctx, owner: Battler, weight_kg: float) -> float | None:
        return weight_kg / 2.0


@register_item("Macho Brace")
class MachoBrace(HeldItem):
    async def on_modify_spe(self, ctx, owner: Battler, value: int) -> int | None:
        return value // 2


@register_item("Shed Shell")
class ShedShell(HeldItem):
    pass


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


@register_item("Loaded Dice")
class LoadedDice(HeldItem):
    async def on_modify_hits(self, ctx: MoveContext, owner: Battler, min_hits: int, max_hits: int) -> tuple[int, int] | None:
        if owner is ctx.user and max_hits == 5 and min_hits == 2:
            return 4, 5
        return None


def _hit_berry(name: str, category: MoveCategory, stat: str | None):
    @register_item(name)
    class _HitBerry(HeldItem):
        consumable = True

        async def _trigger(self, ctx: MoveContext, owner: Battler) -> None:
            if owner not in ctx.targets or ctx.move.category is not category or owner.fainted or ctx.result.total_damage <= 0:
                return
            _consume(owner, ctx)
            if stat is not None:
                msg = await owner.clamp_stage(ctx, stat, 1)
                if msg:
                    ctx.log(msg)
            else:
                attacker = ctx.user
                if not attacker.fainted and attacker.effective_ability() != "magic-guard":
                    hurt = max(1, attacker.vitals.max_hp // 8)
                    attacker.vitals.hp = max(0, attacker.vitals.hp - hurt)
                    ctx.log(bt("held_items.gap_fill.berry_hurt_attacker", attacker=attacker.name, owner=owner.name, dmg=hurt, berry=name))

        if stat is not None:
            async def on_after_move_secondary(self, ctx: MoveContext, owner: Battler) -> None:
                await self._trigger(ctx, owner)
        else:
            async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
                if damage > 0:
                    await self._trigger(ctx, owner)
    _HitBerry.__name__ = name.replace(" ", "")
    return _HitBerry


_hit_berry("Kee Berry", MoveCategory.PHYSICAL, "def")
_hit_berry("Maranga Berry", MoveCategory.SPECIAL, "spd")
_hit_berry("Jaboca Berry", MoveCategory.PHYSICAL, None)
_hit_berry("Rowap Berry", MoveCategory.SPECIAL, None)


@register_item("Enigma Berry")
class EnigmaBerry(HeldItem):
    consumable = True

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.result.effectiveness <= 1.0 or owner.fainted or owner.vitals.hp >= owner.vitals.max_hp:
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
        if owner.fainted or not (0 < owner.vitals.hp <= owner.vitals.max_hp // 2):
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
            from ..volatile import Confusion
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


@register_item("Adrenaline Orb")
class AdrenalineOrb(HeldItem):
    consumable = True

    async def on_stat_lowered(self, ctx, owner: Battler, key: str, diff: int) -> None:
        if key == "atk" and not hasattr(ctx, "move") and not owner.fainted:
            msg = await owner.clamp_stage(ctx, "spe", 1)
            lose_held_item(owner, ctx)
            if msg:
                ctx.log(msg)


_CURES = {
    "Cheri Berry": ("paralysis",), "Chesto Berry": ("sleep",), "Pecha Berry": ("poison", "bad_poison"), "Rawst Berry": ("burn",),
    "Aspear Berry": ("freeze",), "Lum Berry": ("paralysis", "sleep", "poison", "bad_poison", "burn", "freeze")
}


async def eat_stolen_berry(ctx: MoveContext, eater: Battler, berry: str) -> None:
    eater.ate_berry = True
    ctx.log(bt("held_items.gap_fill.ate_stolen_berry", owner=eater.name, berry=berry))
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
        stat = random.choice([s for s in CORE_STAGE_KEYS if eater.stages.get(s, 0) < 6] or ["atk"])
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
