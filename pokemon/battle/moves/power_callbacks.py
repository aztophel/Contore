from __future__ import annotations
from typing import TYPE_CHECKING

import random

from ..basic_move import BasicMove
from ..context import MoveContext
from ..forms import effective_form_slug
from ..move import Move
from ..move_spec import MoveCategory
from ..registry import register_move
from ..side_conditions import AuroraVeil, LightScreen, Reflect
from ..text import bt
from ..types import single_type_effectiveness
from ..volatile import FuryCutter
from .fixed_damage import _check_type_immunity, apply_fixed_damage
from pokemon.dex.items_repo import PLATE_TYPES
from pokemon.dex.stat_keys import dv
from pokemon.dex.type_chart import GEN3_PHYSICAL_TYPES

if TYPE_CHECKING:
    from collections.abc import Callable
    from ..battler import Battler


def positive_boosts(battler: Battler) -> int:
    return sum(v for v in battler.stages.values() if v > 0)


def _double_when(slug: str, predicate: Callable[[MoveContext, Battler], bool], *, cure: str | None = None) -> type[Move]:
    @register_move(slug)
    class _DoubleWhen(BasicMove):
        async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
            return (self.spec.base_power or 0) * 2 if predicate(ctx, target) else None

        if cure is not None:
            async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
                await super().on_hit(ctx, target)
                if not ctx.result.failed and target.vitals.status == cure and not target.fainted:
                    target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
    _DoubleWhen.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _DoubleWhen


def _hit_by_target_this_turn(ctx: MoveContext, target: Battler) -> bool:
    user = ctx.user
    return (user.last_damage_from is target
            and user.last_damage_turn == ctx.engine.turn_number)


AcrobaticsMove = _double_when("acrobatics", lambda ctx, t: not ctx.user.identity.held_item)
AvalancheMove = _double_when("avalanche", _hit_by_target_this_turn)
RevengeMove = _double_when("revenge", _hit_by_target_this_turn)
BrineMove = _double_when("brine", lambda ctx, t: t.vitals.hp * 2 <= t.vitals.max_hp)
SmellingSaltsMove = _double_when("smelling-salts", lambda ctx, t: t.vitals.status == "paralysis", cure="paralysis")
WakeUpSlapMove = _double_when("wake-up-slap", lambda ctx, t: t.vitals.status == "sleep" or t.effective_ability() == "comatose", cure="sleep")
FusionBoltMove = _double_when("fusion-bolt", lambda ctx, t: ctx.engine.last_successful_move_this_turn == "fusion-flare")
FusionFlareMove = _double_when("fusion-flare", lambda ctx, t: ctx.engine.last_successful_move_this_turn == "fusion-bolt")


@register_move("punishment")
class PunishmentMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return min(200, 60 + 20 * positive_boosts(target))


@register_move("stored-power")
class StoredPowerMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return (self.spec.base_power or 0) + 20 * positive_boosts(ctx.user)


@register_move("trump-card")
class TrumpCardMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        slot = next((s for s in ctx.user.moves.slots if s.move_slug == self.slug), None)
        if slot is None:
            return 40
        return {0: 200, 1: 80, 2: 60, 3: 50}.get(slot.pp, 40)


@register_move("echoed-voice")
class EchoedVoiceMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        f = ctx.field
        if f.echoed_voice_turns == 0:
            f.echoed_voice_mult, f.echoed_voice_turns = 1, 2
        elif f.echoed_voice_turns != 2:
            f.echoed_voice_turns = 2
            f.echoed_voice_mult = min(5, f.echoed_voice_mult + 1)
        return None

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return (self.spec.base_power or 0) * max(1, ctx.field.echoed_voice_mult)


@register_move("fury-cutter")
class FuryCutterMove(BasicMove):
    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        v = ctx.user.get(FuryCutter)
        if v is None:
            v = FuryCutter()
            ctx.user.add(v, ctx.engine.events)
        else:
            if v.multiplier < 4:
                v.multiplier <<= 1
            v.turns_left = 2
        return max(1, min(160, (self.spec.base_power or 0) * v.multiplier))


_WEATHER_BALL_TYPE = {
    "sun": "Fire", "harsh-sun": "Fire", "rain": "Water", "heavy-rain": "Water",
    "sand": "Rock", "hail": "Ice", "snow": "Ice"
}


def weather_ball_type(weather: str | None) -> str | None:
    return _WEATHER_BALL_TYPE.get(weather or "")


@register_move("weather-ball")
class WeatherBallMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
        return _WEATHER_BALL_TYPE.get(ctx.field.weather_for(ctx.user) or "")

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return (self.spec.base_power or 0) * 2 if ctx.field.weather_for(ctx.user) in _WEATHER_BALL_TYPE else None

    async def on_modify_category(self, ctx: MoveContext, target: Battler, category: MoveCategory) -> MoveCategory | None:
        if ctx.ruleset.number == 3 and _WEATHER_BALL_TYPE.get(ctx.field.weather_for(ctx.user) or "") in {"Fire", "Water", "Ice"}:
            return MoveCategory.SPECIAL
        return None


_HP_TYPES = ("Fighting", "Flying", "Poison", "Ground", "Rock", "Bug", "Ghost", "Steel", "Fire", "Water", "Grass", "Electric", "Psychic", "Ice", "Dragon", "Dark")
_HP_STAT_ORDER = ("hp", "atk", "def", "spe", "spa", "spd")


def hidden_power_type(ivs: dict[str, int]) -> str:
    n = sum((ivs[k] & 1) << i for i, k in enumerate(_HP_STAT_ORDER))
    return _HP_TYPES[n * 15 // 63]


def hidden_power_bp(ivs: dict[str, int]) -> int:
    n = sum(((ivs[k] >> 1) & 1) << i for i, k in enumerate(_HP_STAT_ORDER))
    return n * 40 // 63 + 30


def gen2_hidden_power(ivs: dict[str, int]) -> tuple[str, int]:
    atk, dfe, spe, spc = (dv(ivs, k) for k in ("atk", "def", "spe", "spa"))
    high = (atk >> 3) * 8 + (dfe >> 3) * 4 + (spe >> 3) * 2 + (spc >> 3)
    return _HP_TYPES[(atk & 3) * 4 + (dfe & 3)], (5 * high + (spc & 3)) // 2 + 31


@register_move("iron-head")
class IronHeadMove(BasicMove):
    @staticmethod
    def _crowned(ctx: MoveContext) -> bool:
        return ctx.user.identity.species_id in (888, 889) and (effective_form_slug(ctx.user) or "").endswith("-crowned")

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        return 100 if self._crowned(ctx) else None

    async def on_secondary_effect(self, ctx: MoveContext, target: Battler) -> None:
        if not self._crowned(ctx):
            await super().on_secondary_effect(ctx, target)


@register_move("multi-attack")
class MultiAttackMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
        item = ctx.user.effective_item() or ""
        return item.split()[0] if item.endswith(" Memory") else None


@register_move("hidden-power")
class HiddenPowerMove(BasicMove):
    def _type(self, ctx: MoveContext) -> str:
        ivs = ctx.user.identity.ivs
        return gen2_hidden_power(ivs)[0] if ctx.ruleset.number == 2 else hidden_power_type(ivs)

    async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
        return self._type(ctx)

    async def on_modify_category(self, ctx: MoveContext, target: Battler, category: MoveCategory) -> MoveCategory | None:
        if ctx.ruleset.number not in (2, 3):
            return None
        return MoveCategory.PHYSICAL if self._type(ctx) in GEN3_PHYSICAL_TYPES else MoveCategory.SPECIAL

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        if ctx.ruleset.number == 2:
            return gen2_hidden_power(ctx.user.identity.ivs)[1]
        return hidden_power_bp(ctx.user.identity.ivs) if ctx.ruleset.number <= 5 else None


_DRIVES = { "Burn Drive": "Fire", "Chill Drive": "Ice", "Douse Drive": "Water", "Shock Drive": "Electric" }


def _item_typed_move(slug: str, table: dict[str, str]) -> type[Move]:
    @register_move(slug)
    class _ItemTyped(BasicMove):
        async def on_modify_type(self, ctx: MoveContext, target: Battler, current_type: str) -> str | None:
            return table.get(ctx.user.effective_item())
    _ItemTyped.__name__ = slug.replace("-", "_").title().replace("_", "") + "Move"
    return _ItemTyped


JudgmentMove = _item_typed_move("judgment", PLATE_TYPES)
TechnoBlastMove = _item_typed_move("techno-blast", _DRIVES)


def psywave_damage(ctx: MoveContext) -> int:
    level, gen = ctx.user.identity.level, ctx.ruleset.number
    if gen <= 2:
        low = 0 if gen == 1 and ctx.battle.field.side_of(ctx.user) is ctx.battle.field.side_b else 1
        return random.randrange(low, max(low + 1, level * 3 // 2))
    if gen == 3:
        return level * (random.randint(0, 10) * 10 + 50) // 100
    if gen == 4:
        return max(1, level * random.randint(5, 15) // 10)
    return max(1, level * random.randint(50, 150) // 100)


@register_move("psywave")
class PsywaveMove(Move):
    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        if await _check_type_immunity(ctx, self, target):
            return
        await apply_fixed_damage(ctx, target, psywave_damage(ctx))


class _IgnoresTargetBoosts(BasicMove):
    def ignores_defensive_boosts(self) -> bool:
        return True

    def ignores_evasion(self) -> bool:
        return True


@register_move("chip-away")
class ChipAwayMove(_IgnoresTargetBoosts):
    pass


@register_move("sacred-sword")
class SacredSwordMove(_IgnoresTargetBoosts):
    pass


class _CrashDamageMove(BasicMove):
    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        user = ctx.user
        if connected or user.fainted:
            return
        gen = ctx.ruleset.number
        immune = bool(ctx.hit_blocked) and bool(ctx.targets)
        if gen == 3 and immune:
            return
        loss = max(1, user.vitals.max_hp // 2)
        if gen == 4 and immune:
            loss = max(1, ctx.targets[0].vitals.max_hp // 2)
        user.vitals.hp = max(0, user.vitals.hp - loss)
        ctx.log(bt("moves.power_callbacks.user_kept_going_crashed", user=user.name))
        if user.fainted:
            ctx.log(bt("common.user_fainted", user=user.name))


@register_move("jump-kick")
class JumpKickMove(_CrashDamageMove):
    pass


@register_move("high-jump-kick")
class HighJumpKickMove(_CrashDamageMove):
    pass


@register_move("freeze-dry")
class FreezeDryMove(BasicMove):
    async def on_modify_type_effectiveness(self, ctx: MoveContext, target: Battler, eff: float) -> float | None:
        out = 1.0
        for t in target.effective_types():
            out *= 2.0 if t == "Water" else single_type_effectiveness("Ice", t, ruleset=ctx.ruleset)
        return out


@register_move("flying-press")
class FlyingPressMove(BasicMove):
    async def on_modify_type_effectiveness(self, ctx: MoveContext, target: Battler, eff: float) -> float | None:
        out = 1.0
        for t in target.effective_types():
            out *= (single_type_effectiveness("Fighting", t, ruleset=ctx.ruleset)
                    * single_type_effectiveness("Flying", t, ruleset=ctx.ruleset))
        return out


@register_move("revelation-dance")
class RevelationDanceMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        types = [t for t in ctx.user.effective_types() if t != "???"]
        return types[0] if types else None


@register_move("terrain-pulse")
class TerrainPulseMove(BasicMove):
    _TYPES = { "electric": "Electric", "grassy": "Grass", "misty": "Fairy", "psychic": "Psychic" }

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        t = ctx.field.get_terrain()
        return self._TYPES.get(t) if t and ctx.user.is_grounded(field=ctx.field) else None

    async def on_base_power(self, ctx: MoveContext, target) -> int | None:
        t = ctx.field.get_terrain()
        return (self.spec.base_power or 50) * 2 if t and ctx.user.is_grounded(field=ctx.field) else None


def _form(user) -> str:
    return user.identity.form_slug or ""


@register_move("aura-wheel")
class AuraWheelMove(BasicMove):
    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return None if ctx.user.identity.species_id == 877 else bt("common.but_failed")

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        return "Dark" if "hangry" in _form(ctx.user) else None


@register_move("raging-bull")
class RagingBullMove(BasicMove):
    _TYPES = (("combat", "Fighting"), ("blaze", "Fire"), ("aqua", "Water"))

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        form = _form(ctx.user)
        return next((t for key, t in self._TYPES if key in form), None)

    async def on_hit(self, ctx: MoveContext, target) -> None:
        side = ctx.field.side_of(target)
        for cond in (Reflect, LightScreen, AuroraVeil):
            if side.remove(cond, ctx.engine.events) is not None:
                ctx.log(bt("moves.power_callbacks.user_shattered_barrier", user=ctx.user.name, name=cond.__name__))
        await super().on_hit(ctx, target)


@register_move("ivy-cudgel")
class IvyCudgelMove(BasicMove):
    _TYPES = (("wellspring", "Water"), ("hearthflame", "Fire"), ("cornerstone", "Rock"))

    async def on_modify_type(self, ctx: MoveContext, target, type_name: str) -> str | None:
        user = ctx.user
        if user.terastallized and user.tera_type and user.tera_type != "Stellar":
            return user.tera_type
        form = _form(user)
        return next((t for key, t in self._TYPES if key in form), None)


@register_move("axe-kick")
class AxeKickMove(_CrashDamageMove):
    pass


@register_move("supercell-slam")
class SupercellSlamMove(_CrashDamageMove):
    pass
