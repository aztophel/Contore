from __future__ import annotations
from typing import TYPE_CHECKING

from random import randint, random

from ..ability import Ability
from ..ability_util import ABILITY_CANT_BE_OVERWRITTEN, ABILITY_STATUS_IMMUNITY, attacker_breaks_mold, lose_held_item, makes_contact, set_ability, is_hit_target, was_hit
from ..items import is_unstealable
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..status import inflict_status
from ..volatile import Disable, PerishSong
from ..text import bt
from ..moves.volatile_moves import Charge
from ..side_conditions import ToxicSpikes
from ..moves.ability_moves import _give_ability

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext


def _defender_ability_suppressed(ctx: Context) -> bool:
    return attacker_breaks_mold(ctx)


_CONTACT_STATUS = {
    "static": ("paralysis", 30),
    "flame-body": ("burn", 30),
    "poison-point": ("poison", 30)
}


def _contact_status_proc(slug: str) -> type[Ability]:
    status, chance = _CONTACT_STATUS[slug]

    @register_ability(slug)
    class _ContactStatusProc(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if owner not in ctx.targets or not makes_contact(ctx) or _defender_ability_suppressed(ctx):
                return
            attacker = ctx.user
            if attacker.vitals.status is not None or attacker.fainted:
                return
            if (randint(1, 3) != 1) if ctx.ruleset.number == 3 else (randint(1, 100) > chance):
                return
            await inflict_status(ctx, attacker, status, from_foe=True)
    _ContactStatusProc.__name__ = slug.title().replace("-", "") + "Ability"
    return _ContactStatusProc


Static = _contact_status_proc("static")
FlameBody = _contact_status_proc("flame-body")
PoisonPoint = _contact_status_proc("poison-point")


@register_ability("effect-spore")
class EffectSpore(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx) or _defender_ability_suppressed(ctx):
            return
        attacker = ctx.user
        if attacker.vitals.status is not None or attacker.fainted:
            return
        if ((ctx.ruleset.number >= 6 and "Grass" in attacker.effective_types()) or attacker.effective_ability() == "overcoat" or attacker.effective_item() == "Safety Goggles"):
            return
        gen = ctx.ruleset.number
        if gen <= 4:
            if randint(1, 10) > (1 if gen == 3 else 3):
                return
            status = ("sleep", "poison", "paralysis")[randint(0, 2)]
        else:
            r = randint(0, 99)
            status = "sleep" if r < 11 else "paralysis" if r < 21 else "poison" if r < 30 else None
            if status is None:
                return

        await inflict_status(ctx, attacker, status, from_foe=True)


def _contact_recoil(slug: str, display: str, fraction: int) -> type[Ability]:
    @register_ability(slug)
    class _ContactRecoil(Ability):
        async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
            if owner not in ctx.targets or not makes_contact(ctx) or _defender_ability_suppressed(ctx):
                return
            attacker = ctx.user
            if attacker.identity.ability_slug == "magic-guard" or attacker.fainted:
                return
            recoil = max(1, attacker.vitals.max_hp // (16 if slug == "rough-skin" and ctx.ruleset.number == 3 else fraction))
            attacker.vitals.hp = max(0, attacker.vitals.hp - recoil)
            ctx.log(bt("abilities.contact_abilities.hurt_display_recoil_hp", display=display, recoil=recoil))
    _ContactRecoil.__name__ = display.replace(" ", "") + "Ability"
    return _ContactRecoil


RoughSkin = _contact_recoil("rough-skin", "Rough Skin", 8)
IronBarbs = _contact_recoil("iron-barbs", "Iron Barbs", 8)


@register_ability("aftermath")
class Aftermath(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not owner.fainted or not makes_contact(ctx):
            return
        attacker = ctx.user
        if attacker.identity.ability_slug in ("damp", "magic-guard") or attacker.fainted:
            return
        recoil = max(1, attacker.vitals.max_hp // 4)
        attacker.vitals.hp = max(0, attacker.vitals.hp - recoil)
        ctx.log(bt("abilities.contact_abilities.owner_aftermath_caused_attacker", owner=owner.name, attacker=attacker.name, recoil=recoil))


@register_ability("innards-out")
class InnardsOut(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not owner.fainted or damage <= 0 or _defender_ability_suppressed(ctx):
            return
        attacker = ctx.user
        if attacker.fainted:
            return
        hurt = await attacker.consult_reduce("on_indirect_damage", ctx, damage, "ability")
        if hurt > 0:
            attacker.vitals.hp = max(0, attacker.vitals.hp - hurt)
            ctx.log(bt("abilities.contact_abilities.owner_innards_out_hurt", owner=owner.name, attacker=attacker.name, hurt=hurt))


@register_ability("cursed-body")
class CursedBody(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or damage <= 0 or _defender_ability_suppressed(ctx):
            return

        attacker = ctx.user
        if attacker.has(Disable) or ctx.move.slug == "struggle" or random() >= 0.3:
            return
        attacker.add(Disable(move_slug=ctx.move.slug), ctx.engine.events)
        ctx.log(bt("abilities.contact_abilities.owner_cursed_body_disabled", owner=owner.name, move=ctx.move.spec.display_name))


@register_ability("mummy")
class Mummy(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx):
            return
        attacker = ctx.user
        if attacker.identity.ability_slug in (ABILITY_CANT_BE_OVERWRITTEN | {"mummy"}):
            return
        set_ability(ctx, attacker, "mummy")
        ctx.log(bt("abilities.contact_abilities.owner_mummy_turned_attacker", owner=owner.name, attacker=attacker.name))


@register_ability("gooey")
class Gooey(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx):
            return
        attacker = ctx.user
        msg = await attacker.clamp_stage(ctx, "spe", -1, from_foe=True)
        if msg:
            ctx.log(msg)


@register_ability("cute-charm")
class CuteCharm(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx):
            return
        attacker = ctx.user
        ag, dg = attacker.identity.gender, owner.identity.gender
        if attacker.infatuated or ag == "genderless" or dg == "genderless" or ag == dg:
            return
        if random() < (1 / 3 if ctx.ruleset.number == 3 else 0.30):
            attacker.infatuated = True
            ctx.log(bt("abilities.contact_abilities.owner_cute_charm_caused", owner=owner.name))


@register_ability("pickpocket")
class Pickpocket(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not makes_contact(ctx):
            return
        attacker = ctx.user
        if owner.identity.held_item or not attacker.identity.held_item:
            return

        if is_unstealable(attacker.identity.held_item) or attacker.identity.ability_slug == "sticky-hold":
            return
        stolen = attacker.identity.held_item
        lose_held_item(attacker, ctx, taken=True)
        owner.identity.held_item = stolen
        ctx.engine.sync_ability_and_item(owner)
        ctx.log(bt("abilities.contact_abilities.owner_pickpocket_stole_attacker", owner=owner.name, attacker=attacker.name))


@register_ability("color-change")
class ColorChange(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        move_type = ctx.move.spec.type_name
        if owner not in ctx.targets or owner.fainted or move_type in owner.effective_types():
            return
        owner.type_override = [move_type]
        ctx.log(bt("abilities.contact_abilities.owner_transformed_into_move", owner=owner.name, move_type=move_type))


@register_ability("poison-touch")
class PoisonTouch(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner is not ctx.user or not makes_contact(ctx):
            return
        for target in ctx.targets:
            if target.vitals.status is not None or target.fainted:
                continue
            immune = ABILITY_STATUS_IMMUNITY.get(target.identity.ability_slug, frozenset())
            if "poison" in immune or _defender_ability_suppressed(ctx):
                continue
            if random() < 0.30:
                target.vitals.status = "poison"
                ctx.log(bt("abilities.contact_abilities.owner_poison_touch_poisoned", owner=owner.name, target=target.name))


@register_ability("justified")
class Justified(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.move.spec.type_name != "Dark":
            return
        msg = await owner.clamp_stage(ctx, "atk", 1)
        if msg:
            ctx.log(msg)


@register_ability("rattled")
class Rattled(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.move.spec.type_name not in ("Bug", "Ghost", "Dark"):
            return
        msg = await owner.clamp_stage(ctx, "spe", 1)
        if msg:
            ctx.log(msg)


@register_ability("weak-armor")
class WeakArmor(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or ctx.move.category is not MoveCategory.PHYSICAL:
            return
        def_msg = await owner.clamp_stage(ctx, "def", -1)
        spe_msg = await owner.clamp_stage(ctx, "spe", 2 if ctx.ruleset.number >= 7 else 1)
        if def_msg:
            ctx.log(def_msg)
        if spe_msg:
            ctx.log(spe_msg)


@register_ability("anger-point")
class AngerPoint(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner not in ctx.targets or not ctx.result.critical or _defender_ability_suppressed(ctx):
            return
        msg = await owner.clamp_stage(ctx, "atk", 6 - owner.stages["atk"])
        ctx.log(msg if msg else bt("abilities.contact_abilities.owner_anger_point_maxed", owner=owner.name))


@register_ability("moxie")
class Moxie(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner is not ctx.user:
            return
        if any(t.fainted for t in ctx.targets):
            msg = await owner.clamp_stage(ctx, "atk", 1)
            if msg:
                ctx.log(msg)


@register_ability("magician")
class Magician(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner is not ctx.user or owner.identity.held_item:
            return
        for target in ctx.targets:
            if not target.identity.held_item:
                continue

            if is_unstealable(target.identity.held_item) or target.identity.ability_slug == "sticky-hold":
                continue
            stolen = target.identity.held_item
            lose_held_item(target, ctx, taken=True)
            owner.identity.held_item = stolen
            ctx.engine.sync_ability_and_item(owner)
            ctx.log(bt("abilities.contact_abilities.owner_magician_stole_target", owner=owner.name, target=target.name))
            return


@register_ability("electromorphosis")
class Electromorphosis(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and damage > 0 and not owner.has(Charge):
            owner.add(Charge(), ctx.engine.events)
            ctx.log(bt("abilities.gap_fill.charged", owner=owner.name))


@register_ability("wind-power")
class WindPower(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if is_hit_target(ctx, owner) and MoveFlag.WIND in ctx.move.spec.flags and not owner.has(Charge):
            owner.add(Charge(), ctx.engine.events)
            ctx.log(bt("abilities.gap_fill.charged", owner=owner.name))


@register_ability("toxic-chain")
class ToxicChain(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if owner is not ctx.user or ctx.move.category is MoveCategory.STATUS or random.random() >= 0.3:
            return
        for target in ctx.targets:
            if target is not owner and not target.fainted and target.vitals.hp > 0:
                await inflict_status(ctx, target, "bad_poison")


@register_ability("toxic-debris")
class ToxicDebris(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if not (is_hit_target(ctx, owner) and damage > 0 and ctx.move.category is MoveCategory.PHYSICAL):
            return
        side = ctx.field.other_side(ctx.field.side_of(owner))
        existing = side.get(ToxicSpikes)
        if existing is None:
            side.add(ToxicSpikes(layers=1), ctx.engine.events)
        elif existing.layers < 2:
            existing.layers += 1
        else:
            return
        ctx.log(bt("abilities.gap_fill.toxic_debris", owner=owner.name))


@register_ability("perish-body")
class PerishBody(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        user = ctx.user
        if not (is_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx)) or owner.has(PerishSong) and user.has(PerishSong):
            return
        ctx.log(bt("abilities.gap_fill.perish_body", owner=owner.name))
        for mon in (owner, user):
            if not mon.has(PerishSong):
                mon.add(PerishSong(), ctx.engine.events)


@register_ability("wandering-spirit")
class WanderingSpirit(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        user = ctx.user
        if not (is_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx)):
            return
        mine, theirs = owner.identity.ability_slug, user.identity.ability_slug
        if mine == theirs or theirs in ("wonder-guard", "illusion", "multitype", "stance-change", "zen-mode", "schooling", "disguise"):
            return
        await _give_ability(ctx, owner, theirs)
        await _give_ability(ctx, user, mine)
        ctx.log(bt("abilities.gap_fill.wandering_spirit", owner=owner.name, user=user.name))


@register_ability("lingering-aroma")
class LingeringAroma(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        user = ctx.user
        if (is_hit_target(ctx, owner) and damage > 0 and makes_contact(ctx) and user.identity.ability_slug not in ("lingering-aroma", "wonder-guard", "multitype")):
            await _give_ability(ctx, user, "lingering-aroma")


@register_ability("spicy-spray")
class SpicySpray(Ability):
    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        if was_hit(ctx, owner, damage) and not ctx.user.fainted:
            await inflict_status(ctx, ctx.user, "burn")
