from __future__ import annotations
from typing import TYPE_CHECKING

from json import loads

from config import DATA_DIR

from ..ability import Ability
from ..ability_util import attacker_breaks_mold, makes_contact
from ..fixed import chain_mod, modify, modify_raw
from ..move_spec import MoveCategory, MoveFlag
from ..registry import register_ability
from ..volatile import Confusion

if TYPE_CHECKING:
    from ..battler import Battler
    from ..context import Context, MoveContext

PINCH_ABILITY_TYPE = { "blaze": "Fire", "overgrow": "Grass", "torrent": "Water", "swarm": "Bug" }


@register_ability("adaptability")
class Adaptability(Ability):
    async def on_modify_stab(self, ctx: MoveContext, owner: Battler, stab: float) -> float | None:
        if owner is not ctx.user or stab <= 1.0:
            return None
        return 2.25 if stab >= 2.0 else 2.0


@register_ability("sharpness")
class Sharpness(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or MoveFlag.SLICING not in ctx.move.spec.flags:
            return None
        return modify(power, 1.5)


@register_ability("technician")
class Technician(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not (0 < power <= 60):
            return None
        return int(power * 1.5)


def _pinch_power(slug: str) -> type[Ability]:
    boosted_type = PINCH_ABILITY_TYPE[slug]

    @register_ability(slug)
    class _PinchPower(Ability):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if owner is not ctx.user or ctx.move.spec.type_name != boosted_type:
                return None
            if owner.vitals.hp > owner.vitals.max_hp // 3:
                return None
            return int(power * 1.5)
    _PinchPower.__name__ = slug.title() + "Ability"
    return _PinchPower


Blaze = _pinch_power("blaze")
Overgrow = _pinch_power("overgrow")
Torrent = _pinch_power("torrent")
Swarm = _pinch_power("swarm")


@register_ability("sheer-force")
class SheerForce(Ability):
    _MOVES: frozenset[str] | None = None

    @classmethod
    def _sheer_force_moves(cls) -> frozenset[str]:
        if cls._MOVES is None:
            path = DATA_DIR / "sheer_force_moves.json"
            cls._MOVES = frozenset(loads(path.read_text(encoding="utf-8")))
        return cls._MOVES

    def _has_secondary(self, ctx: MoveContext) -> bool:
        return ctx.move.spec.slug in self._sheer_force_moves()

    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not self._has_secondary(ctx):
            return None
        return modify_raw(power, 5325)

    async def on_suppress_secondary_effect(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is not ctx.user or not self._has_secondary(ctx):
            return None
        return True


@register_ability("iron-fist")
class IronFist(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not ctx.move.has_flag(MoveFlag.PUNCH):
            return None
        return modify_raw(power, 4915)


@register_ability("strong-jaw")
class StrongJaw(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not ctx.move.has_flag(MoveFlag.BITE):
            return None
        return int(power * 1.5)


@register_ability("reckless")
class Reckless(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or ctx.move.spec.drain >= 0:
            return None
        return modify_raw(power, 4915)


@register_ability("rock-head")
class RockHead(Ability):
    async def on_indirect_damage(self, ctx: Context, owner: Battler, damage: int, source: str = "") -> int | None:
        if source != "recoil":
            return None
        return 0


@register_ability("tough-claws")
class ToughClaws(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not makes_contact(ctx):
            return None
        return modify_raw(power, 5325)


@register_ability("mega-launcher")
class MegaLauncher(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user or not ctx.move.has_flag(MoveFlag.PULSE):
            return None
        return int(power * 1.5)


def _aura(slug: str, move_type: str) -> type[Ability]:
    @register_ability(slug)
    class _Aura(Ability):
        async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
            if ctx.move.spec.type_name != move_type:
                return None
            if owner not in (ctx.user, *ctx.targets):
                return None
            if owner is not ctx.user and attacker_breaks_mold(ctx):
                return None
            aura_break = ctx.user.identity.ability_slug == "aura-break" or any(
                t.identity.ability_slug == "aura-break" for t in ctx.targets
            )
            return modify_raw(power, 3072 if aura_break else 5448)
    _Aura.__name__ = slug.title().replace("-", "") + "Ability"
    return _Aura


DarkAura = _aura("dark-aura", "Dark")
FairyAura = _aura("fairy-aura", "Fairy")


@register_ability("aura-break")
class AuraBreak(Ability):
    pass


@register_ability("rivalry")
class Rivalry(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user:
            return None
        target = next(iter(ctx.targets), None)
        if target is None or owner.identity.gender == "genderless" or target.identity.gender == "genderless":
            return None
        return modify_raw(power, 5120 if owner.identity.gender == target.identity.gender else 3072)


@register_ability("analytic")
class Analytic(Ability):
    async def on_modify_power(self, ctx: MoveContext, owner: Battler, power: int) -> int | None:
        if owner is not ctx.user:
            return None
        for other in ctx.battle.field.all_battlers():
            if other is not owner and ctx.engine.will_move(other) is not None:
                return None
        return modify_raw(power, 5325)


@register_ability("tinted-lens")
class TintedLens(Ability):
    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is not ctx.user or ctx.result.effectiveness >= 1.0:
            return None
        return modify(damage, 2.0)


@register_ability("neuroforce")
class Neuroforce(Ability):
    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is not ctx.user or ctx.result.effectiveness <= 1.0:
            return None
        return modify(damage, 1.25)


def _defender_mult_reduction(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _DefenderReduction(Ability):
        async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
            if ctx.fixed_damage or owner not in ctx.targets or attacker_breaks_mold(ctx) or ctx.result.effectiveness <= 1.0:
                return None
            return modify(damage, 0.75)
    _DefenderReduction.__name__ = display.replace(" ", "") + "Ability"
    return _DefenderReduction


Filter = _defender_mult_reduction("filter", "Filter")
SolidRock = _defender_mult_reduction("solid-rock", "Solid Rock")
PrismArmor = _defender_mult_reduction("prism-armor", "Prism Armor")


@register_ability("multiscale")
class Multiscale(Ability):
    async def on_modify_damage_taken(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if ctx.fixed_damage or owner not in ctx.targets or attacker_breaks_mold(ctx) or owner.vitals.hp != owner.vitals.max_hp:
            return None
        return damage // 2


def _crit_immune(slug: str, display: str) -> type[Ability]:
    @register_ability(slug)
    class _CritImmune(Ability):
        async def on_check_crit_immune(self, ctx: MoveContext, owner: Battler) -> bool | None:
            if owner not in ctx.targets or attacker_breaks_mold(ctx):
                return None
            return True
    _CritImmune.__name__ = display.replace(" ", "") + "Ability"
    return _CritImmune


BattleArmor = _crit_immune("battle-armor", "Battle Armor")
ShellArmor = _crit_immune("shell-armor", "Shell Armor")


@register_ability("sniper")
class Sniper(Ability):
    async def on_modify_damage(self, ctx: MoveContext, owner: Battler, damage: int) -> int | None:
        if owner is not ctx.user or not ctx.result.critical:
            return None
        return max(1, modify_raw(damage, 6144))


@register_ability("merciless")
class Merciless(Ability):
    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if owner is not ctx.user:
            return None
        target = next(iter(ctx.targets), None)
        if target is not None and target.vitals.status in ("poison", "bad_poison"):
            return 99
        return None


@register_ability("skill-link")
class SkillLink(Ability):
    async def on_modify_hits(self, ctx: MoveContext, owner: Battler, min_hits: int, max_hits: int) -> tuple[int, int] | None:
        if owner is not ctx.user or max_hits <= 1:
            return None
        return (max_hits, max_hits)


@register_ability("parental-bond")
class ParentalBond(Ability):
    EXCLUDED_MOVES = frozenset({
        "beat-up", "bide", "counter", "dragon-rage", "endeavor", "final-gambit",
        "fling", "future-sight", "doom-desire", "mirror-coat", "metal-burst"
    })

    def applies(self, ctx: MoveContext, owner: Battler) -> bool:
        return (owner is ctx.user and ctx.move.category is not MoveCategory.STATUS and ctx.move.slug not in self.EXCLUDED_MOVES and ctx.move.spec.max_hits <= 1)


@register_ability("no-guard")
class NoGuard(Ability):
    async def on_check_accuracy(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is ctx.user:
            return True
        if owner in ctx.targets and not attacker_breaks_mold(ctx):
            return True
        return None


@register_ability("infiltrator")
class Infiltrator(Ability):
    async def on_bypass_substitute(self, ctx: MoveContext, owner: Battler) -> bool | None:
        if owner is ctx.user:
            return True
        return None


@register_ability("compound-eyes")
class CompoundEyes(Ability):
    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        if owner is not ctx.user:
            return None
        return chain_mod(mod, 5324 if ctx.ruleset.number <= 4 else 5325)


@register_ability("victory-star")
class VictoryStar(Ability):
    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        if owner is not ctx.user:
            return None
        return chain_mod(mod, 4506)


@register_ability("hustle")
class Hustle(Ability):
    async def on_modify_atk(self, ctx: MoveContext, owner: Battler, value: int) -> int | None:
        if owner is not ctx.user:
            return None
        return int(value * 1.5)

    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        gen = ctx.ruleset.number
        if owner is not ctx.user:
            return None
        if gen == 3:
            if ctx.move.spec.type_name not in ("Normal", "Fighting", "Flying", "Poison", "Ground", "Rock", "Bug", "Ghost", "Steel"):
                return None
            return chain_mod(mod, 3277)
        if ctx.move.category is not MoveCategory.PHYSICAL:
            return None
        return chain_mod(mod, 3276 if gen == 4 else 3277)


@register_ability("tangled-feet")
class TangledFeet(Ability):
    async def on_accuracy_modifier(self, ctx: MoveContext, owner: Battler, mod: int) -> int | None:
        if owner not in ctx.targets or attacker_breaks_mold(ctx):
            return None
        if not owner.has(Confusion):
            return None
        return chain_mod(mod, 2048)


@register_ability("super-luck")
class SuperLuck(Ability):
    async def on_modify_crit_stage(self, ctx: MoveContext, owner: Battler, stage: int) -> int | None:
        if owner is not ctx.user:
            return None
        return stage + 1


@register_ability("wonder-skin")
class WonderSkin(Ability):
    async def on_set_accuracy(self, ctx: MoveContext, owner: Battler, value: float) -> float | None:
        if owner not in ctx.targets or attacker_breaks_mold(ctx) or ctx.move.category is not MoveCategory.STATUS:
            return None
        return 50.0


@register_ability("pressure")
class Pressure(Ability):
    async def on_modify_pp_cost(self, ctx: MoveContext, owner: Battler, cost: int) -> int | None:
        if owner not in ctx.targets:
            return None
        return cost + 1
