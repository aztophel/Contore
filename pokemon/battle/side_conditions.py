from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..ecs.component import Effect
from .context import BattleContext
from .types import type_effectiveness
from .text import bt

if TYPE_CHECKING:
    from .battler import Battler
    from .field import Side

_SCREEN_KINDS = frozenset({ "reflect", "light_screen", "aurora_veil", "tailwind", "safeguard", "mist", "lucky_chant" })


@dataclass
class _TimedScreen(Effect):
    kind: str = ""
    turns_remaining: int = 5

    async def on_end_turn(self, ctx: BattleContext, owner: Side) -> None:
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(type(self), ctx.engine.events)
            ctx.log(bt(f"screen.expire.{self.kind}") if self.kind in _SCREEN_KINDS else bt("screen.expire.other", name=self.kind.replace('_', ' ').title()))


@dataclass
class Reflect(_TimedScreen):
    kind: str = "reflect"


@dataclass
class LightScreen(_TimedScreen):
    kind: str = "light_screen"


@dataclass
class AuroraVeil(_TimedScreen):
    kind: str = "aurora_veil"


@dataclass
class Tailwind(_TimedScreen):
    kind: str = "tailwind"
    turns_remaining: int = 4


@dataclass
class Safeguard(_TimedScreen):
    kind: str = "safeguard"


@dataclass
class Mist(_TimedScreen):
    kind: str = "mist"


@dataclass
class LuckyChant(_TimedScreen):
    kind: str = "lucky_chant"


@dataclass
class SeaOfFire(Effect):
    residual_order = (5, 1)
    turns_remaining: int = 4

    async def on_end_turn(self, ctx: BattleContext, owner: Side) -> None:
        for b in owner.alive_active():
            if "Fire" in b.effective_types() or b.effective_ability() == "magic-guard":
                continue
            dmg = max(1, b.vitals.max_hp // 8)
            b.vitals.hp = max(0, b.vitals.hp - dmg)
            ctx.log(bt("side_conditions.sea_of_fire_hurt", name=b.name, dmg=dmg))
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(SeaOfFire, ctx.engine.events)
            ctx.log(bt("screen.expire.other", name="Sea of Fire"))


@dataclass
class Swamp(_TimedScreen):
    kind: str = "swamp"
    turns_remaining: int = 4


@dataclass
class Rainbow(_TimedScreen):
    kind: str = "rainbow"
    turns_remaining: int = 4

    async def on_modify_secondary_chance(self, ctx, owner: Side, chance: int) -> int | None:
        if ctx.user.side is owner and ctx.move.slug != "secret-power":
            return chance * 2
        return None


@dataclass
class StealthRock(Effect):
    pass


@dataclass
class Spikes(Effect):
    layers: int = 1


@dataclass
class ToxicSpikes(Effect):
    layers: int = 1


@dataclass
class StickyWeb(Effect):
    pass


@dataclass
class SteelSurge(Effect):
    pass


@dataclass
class GMaxDot(Effect):
    element: str = ""
    move_name: str = ""
    turns_remaining: int = 4

    async def on_end_turn(self, ctx: BattleContext, owner: Side) -> None:
        for b in owner.alive_active():
            if self.element in b.effective_types() or b.effective_ability() == "magic-guard":
                continue
            dmg = max(1, b.vitals.max_hp // 6)
            b.vitals.hp = max(0, b.vitals.hp - dmg)
            ctx.log(bt("side_conditions.gmax_dot_hurt", name=b.name, move=self.move_name, dmg=dmg))
        self.turns_remaining -= 1
        if self.turns_remaining <= 0:
            owner.remove(type(self), ctx.engine.events)
            ctx.log(bt("side_conditions.gmax_dot_subsided", move=self.move_name))


class GMaxVineLashDot(GMaxDot):
    pass


class GMaxWildfireDot(GMaxDot):
    pass


class GMaxCannonadeDot(GMaxDot):
    pass


class GMaxVolcalithDot(GMaxDot):
    pass


GMAX_DOT_TYPES: dict[str, type[GMaxDot]] = {
    "Grass": GMaxVineLashDot, "Fire": GMaxWildfireDot, "Water": GMaxCannonadeDot, "Rock": GMaxVolcalithDot
}


_SCREEN_TYPES: dict[str, type[_TimedScreen]] = {
    "reflect": Reflect, "light_screen": LightScreen, "aurora_veil": AuroraVeil,
    "tailwind": Tailwind, "safeguard": Safeguard, "mist": Mist, "lucky_chant": LuckyChant
}

def set_screen(side: Side, screen_name: str, turns: int | None = None, bus=None) -> str:
    cls = _SCREEN_TYPES[screen_name]
    if side.get(cls) is not None:
        return bt("common.but_failed")
    kwargs = {} if turns is None else {"turns_remaining": turns}
    side.add(cls(**kwargs), bus)
    return bt(f"screen.set.{screen_name}") if screen_name in _SCREEN_KINDS else bt("screen.set.other", name=screen_name.replace('_', ' ').title())


def screen_mult(side: Side, category: str, *, is_crit: bool = False, bypasses_screens: bool = False, gen: int = 9) -> float:
    if is_crit or bypasses_screens:
        return 1.0
    protected = (
        side.get(AuroraVeil) is not None
        or (category == "physical" and side.get(Reflect) is not None)
        or (category == "special" and side.get(LightScreen) is not None)
    )
    if not protected:
        return 1.0
    if len(side.active) > 1:
        return 2 / 3 if gen <= 4 else 2732 / 4096
    return 0.5


async def apply_entry_hazards(ctx: BattleContext, battler: Battler, side: Side) -> list[str]:
    msgs: list[str] = []
    ability = battler.effective_ability()
    immune_indirect = ability == "magic-guard"
    has_boots = battler.effective_item() == "Heavy-Duty Boots"
    boots = has_boots
    boots_tox = ctx.ruleset.number >= 5 and has_boots

    types = battler.effective_types()
    name = f"**{battler.name}**"

    if side.get(StealthRock) is not None and not immune_indirect and not boots:
        eff = type_effectiveness("Rock", types)
        frac = eff / 8.0
        dmg = max(1, int(battler.vitals.max_hp * frac))
        battler.vitals.hp = max(0, battler.vitals.hp - dmg)
        msgs.append(bt("side_conditions.pointed_stones_dug_into", name=name, dmg=dmg))

    if side.get(SteelSurge) is not None and not immune_indirect and not boots:
        eff = type_effectiveness("Steel", types)
        dmg = max(1, int(battler.vitals.max_hp * eff / 8.0))
        battler.vitals.hp = max(0, battler.vitals.hp - dmg)
        msgs.append(bt("side_conditions.steelsurge_bit_into", name=name, dmg=dmg))

    grounded = battler.is_grounded(types, ctx.field if hasattr(ctx, "field") else None)

    spikes = side.get(Spikes)
    if spikes is not None and spikes.layers > 0 and grounded and not immune_indirect and not boots:
        frac = {1: 1/8, 2: 1/6, 3: 1/4}.get(spikes.layers, 1/8)
        dmg = max(1, int(battler.vitals.max_hp * frac))
        battler.vitals.hp = max(0, battler.vitals.hp - dmg)
        msgs.append(bt("side_conditions.name_hurt_spikes_dmg", name=name, dmg=dmg))

    t_spikes = side.get(ToxicSpikes)
    if t_spikes is not None and t_spikes.layers > 0 and grounded:
        if "Steel" not in types and "Poison" not in types:
            if battler.vitals.status is None and not boots_tox:
                immune_set = await battler.consult_first("on_status_immunity", ctx, "poison")
                if not immune_set:
                    if t_spikes.layers >= 2:
                        battler.vitals.status = "bad_poison"
                        msgs.append(bt("side_conditions.name_badly_poisoned_toxic", name=name))
                    else:
                        battler.vitals.status = "poison"
                        msgs.append(bt("side_conditions.name_poisoned_toxic_spikes", name=name))
        elif "Poison" in types:
            side.remove(ToxicSpikes)
            msgs.append(bt("side_conditions.toxic_spikes_were_absorbed", name=name))

    web = side.get(StickyWeb)
    if web is not None and grounded and not boots:
        msgs.append(await battler.clamp_stage(ctx, "spe", -1, from_foe=True))
        msgs.append(bt("side_conditions.sticky_web_slowed_name", name=name))

    return [m for m in msgs if m]


HAZARDS = (StealthRock, Spikes, ToxicSpikes, StickyWeb, SteelSurge)
