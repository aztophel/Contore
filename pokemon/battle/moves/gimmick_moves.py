from __future__ import annotations


from ..abilities.field_effects import _WEATHER_MESSAGES, _TERRAIN_MESSAGES, set_terrain, set_weather
from ..basic_move import BasicMove
from ..context import MoveContext
from ..gimmicks import ZOption, _gimmick, max_move_info, powered_spec
from ..move import Move
from ..move_spec import MoveCategory, MoveFlag, MoveTarget
from ..stats import apply_stat_change
from ..volatile import FocusEnergy, ProtectionActive
from ..text import bt


async def _boost(ctx: MoveContext, battler, boosts: dict[str, int]) -> None:
    for stat, n in boosts.items():
        await apply_stat_change(ctx, battler, stat, n)


async def apply_z_power(ctx: MoveContext, user, data: dict | None) -> None:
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
        healed = user.heal(user.vitals.max_hp)
        ctx.log(bt("moves.gimmick_moves.user_restored_hp_healed", user=user.name, healed=healed))
    elif effect == "crit2":
        user.add(FocusEnergy(), ctx.engine.events)
        ctx.log(bt("common.user_getting_pumped", user=user.name))
    elif effect == "curse":
        if "Ghost" in user.effective_types():
            healed = user.heal(user.vitals.max_hp)
            ctx.log(bt("moves.gimmick_moves.user_restored_hp_healed", user=user.name, healed=healed))
        else:
            await _boost(ctx, user, {"atk": 1})


class ZDamageMove(BasicMove):
    powered = "z"
    after_terrain: str | None = None

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if connected and self.after_terrain and set_terrain(ctx.field, self.after_terrain, 5):
            ctx.log(_TERRAIN_MESSAGES[self.after_terrain])


class _ZBoostMove(Move):
    powered = "z"
    boosts: dict[str, int] = {}

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        await apply_z_power(ctx, ctx.user, {"boost": self.boosts})
        return None

    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        pass


def make_z_move(engine, user, base_move: Move, option: ZOption) -> Move:
    base = base_move.spec
    sig = option.signature
    if option.category is MoveCategory.STATUS:
        if sig is not None:
            spec = powered_spec(base, slug=option.slug, name=option.name, type_name=option.type_name, category=option.category, power=None, target=MoveTarget.USER)
            cls = type("ExtremeEvoboost", (_ZBoostMove,), { "boosts": dict(sig["boost"]) })
            return cls(spec)

        data = _gimmick(base.slug).get("z")

        base_cls = type(base_move)

        async def on_try_use(self, ctx: MoveContext, _cls=base_cls, _data=data):
            await apply_z_power(ctx, ctx.user, _data)
            return await _cls.on_try_use(self, ctx)

        cls = type("Z" + base_cls.__name__, (base_cls,), { "powered": "z", "on_try_use": on_try_use })
        return cls(powered_spec_keep(base, f"Z-{base.display_name}"))

    flags = MoveFlag.CONTACT if (sig and sig.get("contact")) else MoveFlag.NONE
    spec = powered_spec(base, slug=option.slug, name=option.name, type_name=option.type_name, category=option.category, power=option.power, target=MoveTarget.SELECTED_POKEMON, flags=flags)
    cls = type("Z" + option.slug.title().replace("-", ""), (ZDamageMove,), { "after_terrain": sig.get("terrain") if sig else None })
    return cls(spec)


def powered_spec_keep(base, name: str):
    import dataclasses
    return dataclasses.replace(base, display_name=name)


class MaxDamageMove(BasicMove):
    powered = "max"
    effect: tuple = ()

    async def on_after_move(self, ctx: MoveContext, connected: bool) -> None:
        await super().on_after_move(ctx, connected)
        if not connected or ctx.user.fainted or not self.effect:
            return

        kind, *args = self.effect
        user = ctx.user
        if kind == "side":
            for b in user.side.active:
                if b is not None and not b.fainted:
                    await apply_stat_change(ctx, b, args[0], args[1])
        elif kind == "foes":
            foes = [t for t in ctx.targets if not t.fainted and t is not user]
            for t in foes:
                await apply_stat_change(ctx, t, args[0], args[1])
        elif kind == "weather":
            if set_weather(ctx.field, args[0], user, 5):
                ctx.log(_WEATHER_MESSAGES[args[0]])
        elif kind == "terrain":
            if set_terrain(ctx.field, args[0], 5):
                ctx.log(_WEATHER_MESSAGES[args[0]])


class MaxGuardMove(Move):
    powered = "max"

    async def on_try_use(self, ctx: MoveContext) -> str | None:
        from .protect import stall_failure
        return stall_failure(ctx)

    async def get_targets(self, ctx: MoveContext) -> list:
        return [ctx.user]

    async def on_hit(self, ctx: MoveContext, target) -> None:
        user = ctx.user
        user.protect_consecutive_uses += 1
        user.add(ProtectionActive(kind="max_guard"), ctx.engine.events)


def make_max_move(engine, user, base_move: Move) -> Move:
    slug, name, type_name, category, power, effect = max_move_info(engine, base_move.slug)
    base = base_move.spec
    if effect == ("guard",):
        spec = powered_spec(base, slug=slug, name=name, type_name=type_name, category=category, power=None, target=MoveTarget.USER)
        return MaxGuardMove(spec)

    spec = powered_spec(base, slug=slug, name=name, type_name=type_name, category=category, power=power, target=MoveTarget.SELECTED_POKEMON)
    cls = type(name.replace(" ", ""), (MaxDamageMove,), {"effect": effect})
    return cls(spec)


