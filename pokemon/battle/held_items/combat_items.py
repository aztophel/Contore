from __future__ import annotations
from typing import TYPE_CHECKING

from random import random

from pokemon.dex.items_repo import PLATE_TYPES, TYPE_BOOST_ITEMS
from pokemon.dex.stat_keys import STAGE_KEYS
from pokemon.dex.type_chart import GEN3_PHYSICAL_TYPES, TYPE_ORDER

from ..ability_util import lose_held_item, makes_contact, move_type_of
from ..fixed import chain_mod, modify_raw
from ..items import DRIVE_NAMES, PLATE_NAMES, HeldItem, register_item
from ..move_spec import MoveCategory, MoveFlag
from ..text import bt
from ..volatile import Attract, Disable, Encore, Taunt, Torment
from .end_of_turn import _consume
from ..volatile_base import HealBlocked

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..battler import Battler
    from ..context import Context, BattleContext, MoveContext


def _choice_item(item_name: str, stat: str, hook_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _ChoiceItem(HeldItem):
        async def _boost(self, ctx: Context, owner: Battler, value: int) -> int | None:
            return int(value * 1.5)
    setattr(_ChoiceItem, hook_name, _ChoiceItem._boost)
    _ChoiceItem.__name__ = item_name.replace(" ", "") + "Item"
    return _ChoiceItem


ChoiceBand = _choice_item("Choice Band", "atk", "on_modify_atk")
ChoiceSpecs = _choice_item("Choice Specs", "spa", "on_modify_spa")
ChoiceScarf = _choice_item("Choice Scarf", "spe", "on_modify_spe")


@register_item("Life Orb")
class LifeOrb(HeldItem):
    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is not ctx.user or ctx.ruleset.number <= 4:
            return None
        return modify_raw(damage, 5324)

    async def on_modify_damage_phase2(self, ctx: MoveContext, owner: Battler, damage: float) -> float | None:
        if owner is not ctx.user or ctx.ruleset.number > 4 or ctx.future_hit:
            return None
        return damage * 1.3

    async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
        if (owner is not ctx.user or owner.fainted or owner.identity.ability_slug == "magic-guard"
                or ctx.move.category is MoveCategory.STATUS or (ctx.future_hit and ctx.ruleset.number < 5)
                or (ctx.fixed_damage and ctx.ruleset.number < 5)
                or (ctx.move.spec.is_ohko and ctx.ruleset.number <= 6)):
            return
        suppressed = await ctx.engine.events.first("on_suppress_secondary_effect", ctx)
        if suppressed:
            return
        recoil = max(1, owner.vitals.max_hp // 10)
        owner.vitals.hp = max(0, owner.vitals.hp - recoil)
        ctx.log(bt("held_items.combat_items.owner_hurt_life_orb", owner=owner.name, recoil=recoil))


@register_item("Shell Bell")
class ShellBell(HeldItem):
    async def on_after_move_self(self, ctx: MoveContext, owner: Battler) -> None:
        total = ctx.result.total_damage
        if owner is not ctx.user or owner.fainted or total <= 0:
            return
        healed = owner.heal(max(1, total // 8))
        if healed:
            ctx.log(bt("held_items.combat_items.owner_restored_little_hp", owner=owner.name, healed=healed))


@register_item("Rocky Helmet")
class RockyHelmet(HeldItem):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx):
            return
        attacker = ctx.user
        if attacker.identity.ability_slug == "magic-guard" or attacker.fainted:
            return
        recoil = max(1, attacker.vitals.max_hp // 6)
        attacker.vitals.hp = max(0, attacker.vitals.hp - recoil)
        ctx.log(bt("held_items.combat_items.attacker_hurt_owner_rocky", attacker=attacker.name, owner=owner.name, recoil=recoil))


@register_item("Focus Sash")
class FocusSash(HeldItem):
    consumable = True

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner not in ctx.targets or owner.vitals.hp != owner.vitals.max_hp or damage < owner.vitals.hp:
            return None
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_hung_using_focus", owner=owner.name))
        return owner.vitals.hp - 1


@register_item("Focus Band")
class FocusBand(HeldItem):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner not in ctx.targets or damage < owner.vitals.hp or random() >= 0.10:
            return None
        ctx.log(bt("held_items.combat_items.owner_hung_using_focus_2", owner=owner.name))
        return owner.vitals.hp - 1


@register_item("Weakness Policy")
class WeaknessPolicy(HeldItem):
    consumable = True

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.result.effectiveness <= 1.0:
            return
        lose_held_item(owner, ctx)
        atk_msg = await owner.clamp_stage(ctx, "atk", 2)
        spa_msg = await owner.clamp_stage(ctx, "spa", 2)
        ctx.log(bt("held_items.combat_items.owner_weakness_policy_activated", owner=owner.name))
        if atk_msg:
            ctx.log(atk_msg)
        if spa_msg:
            ctx.log(spa_msg)


@register_item("Expert Belt")
class ExpertBelt(HeldItem):
    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is not ctx.user or ctx.result.effectiveness <= 1.0:
            return None
        return modify_raw(damage, 4915)


@register_item("Air Balloon")
class AirBalloon(HeldItem):
    consumable = True

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets:
            return
        lose_held_item(owner, ctx, taken=True)
        ctx.log(bt("held_items.combat_items.owner_air_balloon_popped", owner=owner.name))


@register_item("Eviolite")
class Eviolite(HeldItem):
    async def on_modify_def(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if not owner.identity.can_evolve:
            return None
        return int(value * 1.5)

    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if not owner.identity.can_evolve:
            return None
        return int(value * 1.5)


@register_item("Assault Vest")
class AssaultVest(HeldItem):
    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return int(value * 1.5)


def _crit_stage_item(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _CritStageItem(HeldItem):
        async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
            if owner is not ctx.user:
                return None
            return stage + 1
    _CritStageItem.__name__ = item_name.replace(" ", "") + "Item"
    return _CritStageItem


ScopeLens = _crit_stage_item("Scope Lens")
RazorClaw = _crit_stage_item("Razor Claw")


def _accuracy_item(item_name: str, *, holder_is_target: bool, chain: int, legacy: float, legacy_gen3: float | None = None, needs_target_moved: bool = False) -> type[HeldItem]:
    @register_item(item_name)
    class _AccuracyItem(HeldItem):
        def _applies(self, ctx: MoveContext, owner: Battler) -> bool:
            if holder_is_target:
                return owner in ctx.targets
            if owner is not ctx.user:
                return False
            return not (needs_target_moved and any(ctx.engine.will_move(t) is not None for t in ctx.targets))

        async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
            if ctx.ruleset.number <= 4 or not self._applies(ctx, owner):
                return None
            return chain_mod(mod, chain)

        async def on_set_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
            if ctx.ruleset.number > 4 or not self._applies(ctx, owner):
                return None
            return value * (legacy_gen3 if legacy_gen3 is not None and ctx.ruleset.number == 3 else legacy)
    _AccuracyItem.__name__ = item_name.replace(" ", "") + "Item"
    return _AccuracyItem


BrightPowder = _accuracy_item("Bright Powder", holder_is_target=True, chain=3686, legacy=0.9)
LaxIncense = _accuracy_item("Lax Incense", holder_is_target=True, chain=3686, legacy=0.9, legacy_gen3=0.95)
WideLens = _accuracy_item("Wide Lens", holder_is_target=False, chain=4505, legacy=1.1)
ZoomLens = _accuracy_item("Zoom Lens", holder_is_target=False, chain=4915, legacy=1.2, needs_target_moved=True)


def _type_boost_item(item_name: str, move_type: str, gen3_stat: bool = True, gen3_mult: int = 4505) -> type[HeldItem]:
    @register_item(item_name)
    class _TypeBoostItem(HeldItem):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or ctx.move.spec.type_name != move_type or ctx.ruleset.number == 2 or (gen3_stat and ctx.ruleset.number == 3):
                return None
            return modify_raw(power, 4915)

        def _gen3(self, ctx: MoveContext, owner: Battler, physical: bool) -> bool:
            return (gen3_stat and ctx.ruleset.number == 3 and owner is ctx.user and ctx.move.spec.type_name == move_type
                    and (move_type in GEN3_PHYSICAL_TYPES) == physical)

        async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
            return modify_raw(value, gen3_mult) if self._gen3(ctx, owner, True) else None

        async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
            return modify_raw(value, gen3_mult) if self._gen3(ctx, owner, False) else None
    _TypeBoostItem.__name__ = item_name.replace(" ", "").replace("-", "") + "Item"
    return _TypeBoostItem


for _item_name, _move_type in TYPE_BOOST_ITEMS.items():
    _type_boost_item(_item_name, _move_type)

_type_boost_item("Sea Incense", "Water", gen3_stat=True, gen3_mult=4301)
for _item_name, _move_type in (("Wave Incense", "Water"), ("Odd Incense", "Psychic"), ("Rock Incense", "Rock"), ("Rose Incense", "Grass")):
    _type_boost_item(_item_name, _move_type, gen3_stat=False)


def _arceus_plate(item_name: str, move_type: str) -> type[HeldItem]:
    return _type_boost_item(item_name, move_type, gen3_stat=False)


for _item_name in PLATE_NAMES:
    _arceus_plate(_item_name, PLATE_TYPES[_item_name])


def _genesect_drive(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _GenesectDrive(HeldItem):
        pass
    _GenesectDrive.__name__ = item_name.replace(" ", "") + "Item"
    return _GenesectDrive


for _item_name in DRIVE_NAMES:
    _genesect_drive(_item_name)


def _power_item(item_name: str, applies: Callable[[MoveContext, Battler], bool], mult: int) -> type[HeldItem]:
    @register_item(item_name)
    class _PowerItem(HeldItem):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or not applies(ctx, owner):
                return None
            return modify_raw(power, mult)
    _PowerItem.__name__ = item_name.replace(" ", "") + "Item"
    return _PowerItem


def _is_category(name: str) -> Callable[[MoveContext, Battler], bool]:
    return lambda ctx, owner: ctx.move.spec.category.value == name


_power_item("Muscle Band", _is_category("physical"), 4505)
_power_item("Wise Glasses", _is_category("special"), 4505)


def _species_type_item(item_name: str, species_ids: frozenset[int], move_types: frozenset[str]) -> type[HeldItem]:
    return _power_item(item_name, lambda ctx, owner: owner.identity.species_id in species_ids and ctx.move.spec.type_name in move_types, 4915)


_species_type_item("Adamant Orb", frozenset({ 483 }), frozenset({ "Steel", "Dragon" }))
_species_type_item("Lustrous Orb", frozenset({ 484 }), frozenset({ "Water", "Dragon" }))
_species_type_item("Griseous Orb", frozenset({ 487 }), frozenset({ "Ghost", "Dragon" }))


@register_item("Soul Dew")
class SoulDew(HeldItem):
    _HOLDERS = frozenset({380, 381})

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if (ctx.engine.ruleset.number < 7 or owner is not ctx.user or owner.identity.species_id not in self._HOLDERS
                or ctx.move.spec.type_name not in ("Psychic", "Dragon")):
            return None
        return modify_raw(power, 4915)

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if ctx.engine.ruleset.number >= 7 or owner.identity.species_id not in self._HOLDERS:
            return None
        return int(value * 1.5)

    async def on_modify_spd(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return await self.on_modify_spa(ctx, owner, value)


@register_item("Punching Glove")
class PunchingGlove(HeldItem):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not ctx.move.has_flag(MoveFlag.PUNCH):
            return None
        return modify_raw(power, 4506)


@register_item("Light Ball")
class LightBall(HeldItem):
    @staticmethod
    def _is_pikachu(owner: Battler) -> bool:
        return owner.identity.species_name == "Pikachu"

    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return value * 2 if self._is_pikachu(owner) and ctx.ruleset.number != 3 else None

    async def on_modify_spa(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        return value * 2 if self._is_pikachu(owner) else None


def _speed_halving_item(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _SpeedHalver(HeldItem):
        async def on_modify_spe(self, ctx: Context, owner: Battler, value: int) -> int | None:
            return int(value * 0.5)
    _SpeedHalver.__name__ = item_name.replace(" ", "") + "Item"
    return _SpeedHalver


for _n in ("Iron Ball", "Power Anklet", "Power Band", "Power Belt", "Power Bracer", "Power Lens", "Power Weight"):
    _speed_halving_item(_n)


_RESIST_BERRIES = {
    "Occa Berry": "Fire", "Passho Berry": "Water", "Wacan Berry": "Electric", "Rindo Berry": "Grass", "Yache Berry": "Ice",
    "Chople Berry": "Fighting", "Kebia Berry": "Poison", "Shuca Berry": "Ground", "Coba Berry": "Flying", "Payapa Berry": "Psychic",
    "Tanga Berry": "Bug", "Charti Berry": "Rock", "Kasib Berry": "Ghost", "Haban Berry": "Dragon", "Colbur Berry": "Dark",
    "Babiri Berry": "Steel", "Roseli Berry": "Fairy", "Chilan Berry": "Normal"
}


def _resist_berry(item_name: str, move_type: str) -> type[HeldItem]:
    @register_item(item_name)
    class _ResistBerry(HeldItem):
        async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
            if owner is not ctx.current_target or ctx.move.spec.type_name != move_type or ctx.hit_substitute or ctx.fixed_damage:
                return None
            if move_type != "Normal" and ctx.result.effectiveness <= 1:
                return None
            _consume(owner, ctx)
            ctx.log(bt("held_items.combat_items.item_name_weakened_damage", item_name=item_name, owner=owner.name))
            return modify_raw(damage, 2048)
    _ResistBerry.__name__ = item_name.replace(" ", "") + "Item"
    return _ResistBerry


for _n, _t in _RESIST_BERRIES.items():
    _resist_berry(_n, _t)


def _flinch_chance_item(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _FlinchChanceItem(HeldItem):
        async def on_modify_secondary_chance(self, ctx: MoveContext, owner: Battler, chance: int) -> int | None:
            if owner is not ctx.user or chance or ctx.move.category is MoveCategory.STATUS:
                return None
            return 10
    _FlinchChanceItem.__name__ = item_name.replace(" ", "").replace("'", "") + "Item"
    return _FlinchChanceItem


KingsRock = _flinch_chance_item("King's Rock")
RazorFang = _flinch_chance_item("Razor Fang")


@register_item("Mental Herb")
class MentalHerb(HeldItem):
    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.fainted:
            return
        volatiles = [Attract]
        if ctx.ruleset.number >= 5:
            volatiles += [Taunt, Encore, Torment, Disable, HealBlocked]
        held = [v for v in volatiles if owner.has(v)]
        if not held and not owner.infatuated:
            return
        for volatile in held:
            owner.remove(volatile, ctx.engine.events)
        owner.infatuated = False
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_mental_herb_cured", owner=owner.name))


@register_item("White Herb")
class WhiteHerb(HeldItem):
    def _restore(self, ctx: BattleContext, owner: Battler) -> None:
        lowered = [s for s in STAGE_KEYS if owner.stages.get(s, 0) < 0]
        if not lowered or owner.fainted:
            return
        for s in lowered:
            owner.stages[s] = 0
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_white_herb_restored", owner=owner.name))

    async def on_eject_pack_check(self, ctx: BattleContext, owner: Battler) -> None:
        self._restore(ctx, owner)

    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        self._restore(ctx, owner)


@register_item("Ring Target")
class RingTarget(HeldItem):
    async def on_modify_type_effectiveness(self, ctx: MoveContext, owner: Battler, effectiveness: float) -> float | None:
        if owner not in ctx.targets or effectiveness != 0.0:
            return None
        return 1.0


@register_item("Red Card")
class RedCard(HeldItem):
    consumable = True
    async def on_after_move_secondary(self, ctx: MoveContext, owner: Battler) -> None:
        attacker = ctx.user
        if (owner not in ctx.targets or owner.fainted or attacker.fainted or attacker.side is None or ctx.move.category is MoveCategory.STATUS
                or ctx.hit_substitute or not attacker.side.alive_bench()):
            return
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_held_up_red", owner=owner.name, attacker=attacker.name))
        await ctx.engine._force_switch(ctx, ctx.move, owner, attacker)


@register_item("Destiny Knot")
class DestinyKnot(HeldItem):
    async def on_attract(self, ctx: MoveContext, owner: Battler, source: Battler) -> None:
        if source is None or source is owner or source.has(Attract) or source.effective_ability() == "oblivious":
            return
        source.add(Attract(source_id=owner.id), ctx.events)
        ctx.log(bt("held_items.combat_items.source_fell_love_owner", source=source.name, owner=owner.name))


@register_item("Eject Pack")
class EjectPack(HeldItem):
    consumable = True

    async def on_stat_drop_landed(self, ctx: MoveContext, owner: Battler, stat: str, diff: int) -> None:
        move = getattr(ctx, "move", None)
        if move is not None and move.spec.slug == "parting-shot":
            return
        owner.eject_pack_pending = True

    async def on_eject_pack_check(self, ctx: MoveContext, owner: Battler) -> None:
        eng = ctx.engine
        if not owner.eject_pack_pending or owner.fainted or owner.side is None or not owner.side.alive_bench():
            return
        if eng._pending_pivot is not None:
            return
        owner.eject_pack_pending = False
        lose_held_item(owner, ctx)
        eng.log.append(bt("held_items.combat_items.owner_switched_out_eject", owner=owner.name))
        eng._pending_pivot = { "user": owner, "kind": "switch" }


@register_item("Eject Button")
class EjectButton(HeldItem):
    consumable = True
    async def on_after_move_secondary(self, ctx: MoveContext, owner: Battler) -> None:
        eng = ctx.engine
        if (owner not in ctx.targets or owner.fainted or owner.side is None or ctx.move.category is MoveCategory.STATUS or ctx.hit_substitute
                or not owner.side.alive_bench()):
            return
        lose_held_item(owner, ctx)
        ctx.log(bt("held_items.combat_items.owner_switched_out_eject_2", owner=owner.name))
        eng._pending_pivot = {"user": owner, "kind": "switch"}


def _crit_boost_item(item_name: str) -> type[HeldItem]:
    @register_item(item_name)
    class _CritBoostItem(HeldItem):
        async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
            if owner is not ctx.user:
                return None
            return stage + 1
    _CritBoostItem.__name__ = item_name.replace(" ", "") + "Item"
    return _CritBoostItem


ScopeLens = _crit_boost_item("Scope Lens")
RazorClaw = _crit_boost_item("Razor Claw")


@register_item("Safety Goggles")
class SafetyGoggles(HeldItem):
    async def on_try_hit(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner not in ctx.targets or ctx.user is owner:
            return None
        if not ctx.move.has_flag(MoveFlag.POWDER):
            return None
        ctx.log(bt("held_items.combat_items.owner_safety_goggles_protected", owner=owner.name, move=ctx.move.spec.display_name))
        return True


OGERPON = 1017


def _mask(name: str) -> None:
    @register_item(name)
    class _Mask(HeldItem):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or owner.identity.species_id != OGERPON:
                return None
            return modify_raw(power, 4915)


for _name in ("Wellspring Mask", "Hearthflame Mask", "Cornerstone Mask"):
    _mask(_name)


def _gem(type_name: str):
    @register_item(f"{type_name} Gem")
    class _Gem(HeldItem):
        consumable = True

        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if (owner is not ctx.user or ctx.move.category is MoveCategory.STATUS or move_type_of(ctx) != type_name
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
            if owner is ctx.user and owner.identity.species_id in species and move_type_of(ctx) in types:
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
        return modify_raw(power, 4505) if owner is ctx.user and move_type_of(ctx) == "Normal" else None


@register_item("Macho Brace")
class MachoBrace(HeldItem):
    async def on_modify_spe(self, ctx, owner: Battler, value: int) -> int | None:
        return value // 2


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
