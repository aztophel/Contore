from __future__ import annotations
from typing import TYPE_CHECKING

from random import randint, random

from ..ability import Ability
from ..ability_util import ABILITY_CANT_BE_OVERWRITTEN, ABILITY_STATUS_IMMUNITY, attacker_breaks_mold, lose_held_item, makes_contact, set_ability
from ..items import is_unstealable
from ..move_spec import MoveCategory
from ..registry import register_ability
from ..status import inflict_status
from ..volatile import Disable
from ..text import bt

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
            if attacker.vitals.status is not None or attacker.fainted or randint(1, 100) > chance:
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
            recoil = max(1, attacker.vitals.max_hp // fraction)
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
        if random() < 0.30:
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
        msg = await owner.clamp_stage(ctx, "atk", 6 - owner.stages.get("atk", 0))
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
