from __future__ import annotations
from ..ability import Ability
from typing import TYPE_CHECKING
from ..battler import Battler
from ..move_spec import MoveCategory
from ..ability_util import attacker_breaks_mold, set_ability, was_hit
from ..text import bt
from ..forms import effective_form_slug, set_battle_form
from ..status import inflict_status
from ..registry import register_ability

if TYPE_CHECKING:
    from ..context import BattleContext, Context, MoveContext


CRAMORANT, SILVALLY, MORPEKO, EISCUE, PALAFIN, TERAPAGOS = 845, 773, 877, 875, 964, 1024
_SNOWY = frozenset({ "hail", "snow", "snowscape" })


@register_ability("gulp-missile")
class GulpMissile(Ability):
    async def on_prepare_hit(self, ctx: MoveContext, owner: Battler) -> None:
        if ctx.move.slug in ("surf", "dive") and owner.identity.species_id == CRAMORANT and effective_form_slug(owner) is None:
            low = owner.vitals.hp <= owner.vitals.max_hp // 2
            set_battle_form(ctx, owner, "cramorant-gorging" if low else "cramorant-gulping")

    async def on_after_damaged(self, ctx: MoveContext, owner: Battler, damage: int) -> None:
        form, attacker = effective_form_slug(owner), ctx.user
        if form not in ("cramorant-gulping", "cramorant-gorging") or not was_hit(ctx, owner, damage) or attacker.fainted:
            return
        ctx.log(bt("abilities.modern.gulp_missile", owner=owner.name, target=attacker.name))
        loss = max(1, attacker.vitals.max_hp // 4)
        loss = int(await attacker.consult_reduce("on_indirect_damage", ctx, loss, "gulp-missile"))
        attacker.vitals.hp = max(0, attacker.vitals.hp - loss)
        if not attacker.fainted:
            if form == "cramorant-gulping":
                msg = await attacker.clamp_stage(ctx, "def", -1, from_foe=True)
                if msg:
                    ctx.log(msg)
            else:
                await inflict_status(ctx, attacker, "paralysis")
        set_battle_form(ctx, owner, None)


@register_ability("hunger-switch")
class HungerSwitch(Ability):
    async def on_end_turn(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.identity.species_id == MORPEKO and not owner.fainted and not owner.terastallized:
            set_battle_form(ctx, owner, None if effective_form_slug(owner) else "morpeko-hangry")


@register_ability("ice-face")
class IceFace(Ability):
    def _intact(self, ctx: MoveContext, owner: Battler) -> bool:
        return (
            owner.identity.species_id == EISCUE and effective_form_slug(owner) is None and owner in ctx.targets
            and ctx.move.category is MoveCategory.PHYSICAL and not attacker_breaks_mold(ctx)
        )

    async def on_check_crit_immune(self, ctx: MoveContext, owner: Battler) -> bool | None:
        return True if self._intact(ctx, owner) else None

    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if not self._intact(ctx, owner) or ctx.hit_substitute:
            return None
        ctx.damage_absorbed = True
        set_battle_form(ctx, owner, "eiscue-noice")
        return 0

    def _restore_if_snow_began(self, ctx: Context, owner: Battler, fresh: bool) -> None:
        snowy = ctx.field.get_weather() in _SNOWY
        if snowy and (fresh or not owner.ice_face_saw_snow) and effective_form_slug(owner) == "eiscue-noice":
            set_battle_form(ctx, owner, None)
        owner.ice_face_saw_snow = snowy

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        self._restore_if_snow_began(ctx, owner, True)

    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        self._restore_if_snow_began(ctx, owner, False)


@register_ability("tera-shift")
class TeraShift(Ability):
    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.identity.species_id == TERAPAGOS and effective_form_slug(owner) is None:
            if set_battle_form(ctx, owner, "terapagos-terastal"):
                owner.permanent_form = True
                set_ability(ctx, owner, "tera-shell")
                await owner.consult("on_switch_in", ctx)


@register_ability("zero-to-hero")
class ZeroToHero(Ability):
    async def on_switch_out(self, ctx: BattleContext, owner: Battler) -> None:
        if owner.identity.species_id == PALAFIN and effective_form_slug(owner) is None:
            if set_battle_form(ctx, owner, "palafin-hero"):
                owner.permanent_form = True


@register_ability("rks-system")
class RKSSystem(Ability):
    def _sync(self, owner: Battler) -> None:
        item = owner.identity.held_item or ""
        if owner.identity.species_id == SILVALLY:
            owner.type_override = [item.split()[0]] if item.endswith(" Memory") else None

    async def on_switch_in(self, ctx: BattleContext, owner: Battler) -> None:
        self._sync(owner)

    async def on_update(self, ctx: BattleContext, owner: Battler) -> None:
        self._sync(owner)


@register_ability("forecast")
class Forecast(Ability):
    pass


@register_ability("zen-mode")
class ZenMode(Ability):
    pass
