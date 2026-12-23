from __future__ import annotations
from typing import TYPE_CHECKING

from random import choice, random
import dataclasses

from ..abilities.field_effects import Terrain, set_terrain, set_weather
from ..ability_util import ally_blocks
from ..basic_move import BasicMove
from ..confusion import apply_confusion
from ..context import MoveContext
from ..gimmicks import Z_MOVES, ZOption, _gimmick, max_move_info, powered_spec
from ..move import Move
from ..move_spec import Z_POWER_HEAL, MoveCategory, MoveFlag, MoveTarget
from ..side_conditions import (
    GMAX_DOT_TYPES, AuroraVeil, LightScreen, Mist, Reflect, Safeguard, Spikes, StealthRock, SteelSurge, StickyWeb,
    ToxicSpikes, set_screen
)
from ..stats import apply_stat_change
from ..status import inflict_status
from ..registry import register_move
from ..volatile import Attract, Binding, FocusEnergy, GMaxChiStrike, ProtectionActive, Torment, Trapped, Yawn
from .field_effects import GravityMove
from .misc_status import FollowMeActive
from .power_callbacks import weather_ball_type
from ..text import bt
from .protect import stall_failure

if TYPE_CHECKING:
    from typing import Any

    from ..battler import Battler
    from ..engine import BattleEngine
    from ..move_spec import MoveSpec


async def _boost(ctx: MoveContext, battler: Battler, boosts: dict[str, int]) -> None:
    for stat, n in boosts.items():
        await apply_stat_change(ctx, battler, stat, n)


async def apply_z_power(ctx: MoveContext, user: Battler, data: dict[str, Any] | None) -> None:
    ctx.log(bt("moves.gimmick_moves.user_surrounded_itself_z", user=user.name))
    data = data or {}
    if "boost" in data:
        await _boost(ctx, user, data["boost"])

    effect = data.get("effect")
    if effect == "clearnegativeboost":
        for stat, stage in list(user.stages.items()):
            if stage < 0:
                user.stages[stat] = 0
        ctx.log(bt("moves.gimmick_moves.user_returned_decreased_stats", user=user.name))
    elif effect == "heal":
        healed = user.heal(user.vitals.max_hp, cause=Z_POWER_HEAL)
        ctx.log(bt("moves.gimmick_moves.user_restored_hp_healed", user=user.name, healed=healed))
    elif effect == "healreplacement":
        side = user.require_side()
        side.healreplacement_slots[side.active.index(user)] = ctx.move.spec.display_name
        ctx.log(bt("moves.gimmick_moves.z_replacement_pending", user=user.name))
    elif effect == "redirect":
        user.add(FollowMeActive(), ctx.engine.events)
        ctx.log(bt("moves.gimmick_moves.z_redirect", user=user.name))
    elif effect == "crit2":
        user.add(FocusEnergy(), ctx.engine.events)
        ctx.log(bt("common.user_getting_pumped", user=user.name))
    elif effect == "curse":
        if "Ghost" in user.effective_types():
            healed = user.heal(user.vitals.max_hp, cause=Z_POWER_HEAL)
            ctx.log(bt("moves.gimmick_moves.user_restored_hp_healed", user=user.name, healed=healed))
        else:
            await _boost(ctx, user, {"atk": 1})


class ZDamageMove(BasicMove):
    powered = "z"
    after_terrain: str | None = None

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if connected and self.after_terrain and set_terrain(ctx.field, self.after_terrain, 5):
            ctx.log(bt(f"terrain.start.{self.after_terrain}"))


class _ZBoostMove(Move):
    powered = "z"
    boosts: dict[str, int] = {}

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        await apply_z_power(ctx, ctx.user, {"boost": self.boosts})
        return None

    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        pass


def make_z_move(engine: BattleEngine, user: Battler, base_move: Move, option: ZOption) -> Move:
    base = base_move.spec
    sig = option.signature
    if option.category is MoveCategory.STATUS:
        if sig is not None:
            spec = powered_spec(base, slug=option.slug, name=option.name, type_name=option.type_name, category=option.category, power=None, target=MoveTarget.USER)
            cls = type("ExtremeEvoboost", (_ZBoostMove,), { "boosts": dict(sig["boost"]) })
            return cls(spec)

        data = _gimmick(base.slug).get("z")

        base_cls = type(base_move)

        async def on_try_use(self: Move, ctx: MoveContext, _cls: type[Move] = base_cls, _data: dict[str, Any] | None = data) -> str | None:
            await apply_z_power(ctx, ctx.user, _data)
            return await _cls.on_try_use(self, ctx)

        cls = type("Z" + base_cls.__name__, (base_cls,), { "powered": "z", "on_try_use": on_try_use })
        return cls(powered_spec_keep(base, f"Z-{base.display_name}"))

    flags = MoveFlag.CONTACT if (sig and sig.get("contact")) else MoveFlag.NONE
    slug, name, type_name = option.slug, option.name, option.type_name
    weather_type = weather_ball_type(engine.field.get_weather()) if base.slug == "weather-ball" and sig is None else None
    if weather_type is not None:  # a Z-Weather Ball used directly takes the weather's type
        slug, name = Z_MOVES[weather_type]
        type_name = weather_type
    spec = powered_spec(base, slug=slug, name=name, type_name=type_name, category=option.category, power=option.power, target=MoveTarget.SELECTED_POKEMON, flags=flags)
    cls = type("Z" + slug.title().replace("-", ""), (ZDamageMove,), { "after_terrain": sig.get("terrain") if sig else None })
    return cls(spec)


def z_called_move(engine: BattleEngine, user: Battler, called: Move) -> Move:
    spec = called.spec
    data = _gimmick(spec.slug).get("z")
    if spec.category is MoveCategory.STATUS or not data or "bp" not in data:
        return called
    slug, name = Z_MOVES[spec.type_name]
    return make_z_move(engine, user, called, ZOption(slug, name, spec.type_name, spec.category, data["bp"]))


def powered_spec_keep(base: MoveSpec, name: str) -> MoveSpec:
    return dataclasses.replace(base, display_name=name)


def _alive_foes(ctx: MoveContext) -> list:
    return [b for b in ctx.field.opponents_of(ctx.user) if not b.fainted]


def _foe_sides(ctx: MoveContext) -> list:
    seen, out = set(), []
    for foe in ctx.field.opponents_of(ctx.user):
        side = ctx.field.side_of(foe)
        if id(side) not in seen:
            seen.add(id(side))
            out.append(side)
    return out or [ctx.field.side_of(t) for t in ctx.targets[:1]]


def _allies_and_self(ctx: MoveContext) -> list:
    return [b for b in ctx.user_side.active if b is not None and not b.fainted]


async def _try_attract(ctx: MoveContext, source, target) -> bool:
    opposite = { "male": "female", "female": "male" }.get(target.identity.gender)
    if target.has(Attract) or opposite is None or source.identity.gender != opposite:
        return False
    if await ally_blocks(ctx, target, "volatile:attract"):
        return False
    target.add(Attract(source_id=source.id), ctx.events)
    ctx.log(bt("moves.volatile_status.target_fell_love", target=target.name))
    return True


async def _bind(ctx: MoveContext, target, move_name: str) -> None:
    if target.has(Binding) or target.fainted:
        return
    target.add(Binding(source_id=ctx.user.id, bound_divisor=8, turns_remaining=4), ctx.events)
    ctx.log(bt("moves.binding.target_trapped_move", target=target.name, move=move_name))


async def apply_gmax_effect(ctx: MoveContext, kind: str, args: tuple) -> None:
    user, events = ctx.user, ctx.events
    foes = _alive_foes(ctx)

    if kind == "foe_status":
        for foe in foes:
            await inflict_status(ctx, foe, args[0])
    elif kind == "foe_status_random":
        for foe in foes:
            await inflict_status(ctx, foe, choice(args[0]))
    elif kind == "foe_confuse":
        for foe in foes:
            await apply_confusion(ctx, foe, announce_failure=False)
    elif kind == "foe_attract":
        for foe in foes:
            await _try_attract(ctx, user, foe)
    elif kind == "foe_trap":
        for foe in foes:
            if not foe.has(Trapped):
                foe.add(Trapped(source_id=user.id), events)
                ctx.log(bt("moves.gimmick_moves.target_cant_escape", target=foe.name))
    elif kind == "foe_bind":
        for foe in foes:
            await _bind(ctx, foe, args[0])
    elif kind == "foes":
        for foe in foes:
            await apply_stat_change(ctx, foe, args[0], args[1])
    elif kind == "foe_torment":
        for foe in foes:
            if not foe.dynamax_turns and not foe.has(Torment):
                foe.add(Torment(), events)
                ctx.log(bt("moves.misc_status.target_subjected_torment", target=foe.name))
    elif kind == "foe_pp":
        for foe in foes:
            slot = next((sl for sl in foe.moves.slots if sl.move_slug == foe.last_move_slug), None)
            if slot is not None and slot.pp > 0:
                lost = min(args[0], slot.pp)
                slot.pp -= lost
                ctx.log(bt("moves.gimmick_moves.target_lost_pp", target=foe.name, move=slot.move_slug.replace("-", " ").title(), lost=lost))
    elif kind == "foe_dot":
        cls = GMAX_DOT_TYPES[args[0]]
        name = ctx.move.spec.display_name
        for side in _foe_sides(ctx):
            if not side.has(cls):
                side.add(cls(element=args[0], move_name=name), events)
                ctx.log(bt("moves.gimmick_moves.team_caught_in_move", name=name))
    elif kind == "foe_hazard":
        for side in _foe_sides(ctx):
            if args[0] == "steelsurge":
                if not side.has(SteelSurge):
                    side.add(SteelSurge(), events)
                    ctx.log(bt("moves.gimmick_moves.steelsurge_scattered"))
            elif not side.has(StealthRock):
                side.add(StealthRock(), events)
                ctx.log(bt("moves.hazards.pointed_stones_float_air"))
    elif kind == "allies_crit":
        for ally in _allies_and_self(ctx):
            layer = ally.get(GMaxChiStrike)
            if layer is None:
                ally.add(GMaxChiStrike(), events)
            elif layer.layers < 3:
                layer.layers += 1
            else:
                continue
            ctx.log(bt("common.user_getting_pumped", user=ally.name))
    elif kind == "allies_heal":
        for ally in _allies_and_self(ctx):
            healed = ally.heal(max(1, ally.vitals.max_hp // 6))
            if healed:
                ctx.log(bt("common.target_had_hp_restored", target=ally.name, healed=healed))
    elif kind == "side_cure":
        for ally in ctx.user_side.roster:
            if not ally.fainted and ally.vitals.status is not None:
                ally.vitals.status = None
                ctx.log(bt("moves.gimmick_moves.target_cured_status", target=ally.name))
    elif kind == "replenish":
        if random() < 0.5:
            return
        for ally in _allies_and_self(ctx):
            berry = ally.last_item
            if ally.identity.held_item or not berry or not berry.endswith("Berry"):
                continue
            ally.identity.held_item, ally.last_item = berry, None
            ctx.engine.sync_ability_and_item(ally)
            ctx.log(bt("moves.volatile_moves.user_found_one_item", user=ally.name, item=berry))
    elif kind == "aurora_veil":
        turns = 8 if user.effective_item() == "Light Clay" else 5
        ctx.log(set_screen(ctx.user_side, "aurora_veil", turns, events))
    elif kind == "gravity":
        if ctx.field.gravity_turns <= 0:
            ctx.field.gravity_turns = 5
            ctx.log(bt("moves.field_effects.gravity_start"))
            await GravityMove.after_start(GravityMove(ctx.move.spec), ctx)
    elif kind == "clear_field":
        removable = (Reflect, LightScreen, AuroraVeil, Safeguard, Mist, StealthRock, Spikes, ToxicSpikes, StickyWeb, SteelSurge)
        for foe_side in _foe_sides(ctx):
            foe = next((b for b in foes if ctx.field.side_of(b) is foe_side), None)
            for cond in removable:
                if foe_side.remove(cond, events) is not None and foe is not None:
                    ctx.log(bt("moves.misc_status.name_around_target_side", name=cond.__name__, target=foe.name))
        for cond in (StealthRock, Spikes, ToxicSpikes, StickyWeb, SteelSurge):
            if ctx.user_side.remove(cond, events) is not None:
                ctx.log(bt("common.name_around_user_side", name=cond.__name__, user=user.name))
        if ctx.field.remove(Terrain, events) is not None:
            ctx.log(bt("moves.misc_status.terrain_disappeared"))


class MaxDamageMove(BasicMove):
    powered = "max"
    effect: tuple[Any, ...] = ()
    ignores_ability: bool = False
    breaks_protect: bool = False

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if not connected or ctx.user.fainted or not self.effect:
            return

        kind, *args = self.effect
        user = ctx.user
        if kind == "gmax":
            await apply_gmax_effect(ctx, args[0] if args else "", tuple(args[1:]))
            if args and args[0] == "target_yawn":
                for t in ctx.targets:
                    if (not t.fainted and t.vitals.status is None and not t.has(Yawn) and random() < 0.5
                            and not await t.consult_first("on_status_immunity", ctx, "sleep")):
                        t.add(Yawn(), ctx.events)
                        ctx.log(bt("moves.binding.target_grew_drowsy", target=t.name))
        elif kind == "side":
            for b in user.require_side().active:
                if b is not None and not b.fainted:
                    await apply_stat_change(ctx, b, args[0], args[1])
        elif kind == "foes":
            for t in _alive_foes(ctx):
                await apply_stat_change(ctx, t, args[0], args[1])
        elif kind == "weather":
            if set_weather(ctx.field, args[0], user, 5):
                ctx.log(bt(f"weather.start.{args[0]}"))
        elif kind == "terrain":
            if set_terrain(ctx.field, args[0], 5):
                ctx.log(bt(f"terrain.start.{args[0]}"))


@register_move("max-guard")
class MaxGuardMove(Move):
    powered = "max"
    stalls = True

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        return stall_failure(ctx)

    async def get_targets(self, ctx: MoveContext) -> list[Battler]:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target: Battler) -> None:
        user = ctx.user
        user.protect_consecutive_uses += 1
        user.add(ProtectionActive(kind="max_guard"), ctx.engine.events)


def make_max_move(engine: BattleEngine, user: Battler, base_move: Move) -> Move:
    slug, name, type_name, category, power, effect, gmax = max_move_info(engine, base_move.slug, user)
    base = base_move.spec
    if effect == ("guard",):
        spec = powered_spec(base, slug=slug, name=name, type_name=type_name, category=category, power=None, target=MoveTarget.USER)
        return MaxGuardMove(dataclasses.replace(spec, priority=4))

    spec = powered_spec(base, slug=slug, name=name, type_name=type_name, category=category, power=power, target=MoveTarget.SELECTED_POKEMON)
    attrs = {
        "effect": effect, "ignores_ability": bool(gmax and gmax.ignores_ability),
        "breaks_protect": bool(gmax and gmax.breaks_protect)
    }
    cls = type(name.replace(" ", "").replace("-", ""), (MaxDamageMove,), attrs)
    return cls(spec)


@register_move("tera-blast")
class TeraBlastMove(BasicMove):
    async def on_modify_type(self, ctx: MoveContext, target: Battler, type_name: str) -> str | None:
        user = ctx.user
        return user.tera_type if user.terastallized and user.tera_type else None

    async def on_modify_category(self, ctx: MoveContext, target: Battler, category: MoveCategory) -> MoveCategory | None:
        user = ctx.user
        if not user.terastallized:
            return None
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL

    async def on_base_power(self, ctx: MoveContext, target: Battler) -> int | None:
        user = ctx.user
        return 100 if user.terastallized and user.tera_type == "Stellar" else None

    async def on_modify_type_effectiveness(self, ctx: MoveContext, target: Battler, effectiveness: float) -> float | None:
        user = ctx.user
        if user.terastallized and user.tera_type == "Stellar" and target.terastallized:
            return effectiveness * 2.0
        return None

    async def _apply_stat_changes(self, ctx: MoveContext, target: Battler, on_body: bool = True, hit_index: int = 0) -> None:
        user = ctx.user
        if user.terastallized and user.tera_type == "Stellar" and hit_index == 0:
            for sc in self.spec.stat_changes:
                await apply_stat_change(ctx, user, sc.stat, sc.change)


@register_move("tera-starstorm")
class TeraStarstormMove(TeraBlastMove):
    @staticmethod
    def _stellar_terapagos(user) -> bool:
        return user.identity.species_id == 1024 and user.terastallized and user.tera_type == "Stellar"

    async def on_modify_type(self, ctx, target, type_name):
        return "Stellar" if self._stellar_terapagos(ctx.user) else None

    async def on_modify_category(self, ctx, target, category):
        user = ctx.user
        if not self._stellar_terapagos(user):
            return None
        atk, spa = await user.stat_async("atk", ctx), await user.stat_async("spa", ctx)
        return MoveCategory.PHYSICAL if atk > spa else MoveCategory.SPECIAL

    async def on_base_power(self, ctx, target):
        return None

    async def on_modify_type_effectiveness(self, ctx, target, effectiveness):
        if self._stellar_terapagos(ctx.user) and target.terastallized:
            return effectiveness * 2.0
        return None

    async def _apply_stat_changes(self, ctx, target, on_body=True, hit_index=0):
        return None
