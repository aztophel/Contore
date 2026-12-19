from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import TYPE_CHECKING

from pokemon.commands import catching
from pokemon.dex.items_repo import BATTLE_ITEMS, POKEBALL_DATA, POKEBALL_EMOJI

from ..ui.actions import ItemAction
from .battler import Battler
from .context import BattleContext, MoveContext
from .field import Side
from .stats import apply_stat_change
from .text import bt, bt_join

if TYPE_CHECKING:
    from .engine import BattleEngine


_NUM_WORDS = frozenset({ 0, 2, 3, 4, 5, 6 })
_CURES = { "poison": { "poison", "bad_poison" }}


@dataclass
class CatchOutcome:
    ball: str
    battler: Battler
    critical: bool
    shakes: int


class BagItem(ABC):
    category: str = "battle"
    target_kind: str = "none"

    def __init__(self, name: str, data: dict):
        self.name, self.data = name, data

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler) -> str | None:
        return None

    @abstractmethod
    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction) -> bool: ...

    def _refuse(self, engine: BattleEngine, reason: str) -> bool:
        engine.log.append(reason)
        return False


def _a(name: str) -> str:
    return "an" if name[:1].lower() in "aeiou" else "a"


def _rejoin_bench(side: Side, mon: Battler) -> None:
    if mon not in side.active and mon not in side.bench:
        side.bench.append(mon)


class HealItem(BagItem):
    category, target_kind = "medicine", "alive_ally"

    def __init__(self, name, data):
        super().__init__(name, data)
        self.full_cure = data["type"] == "full"

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler):
        if target.fainted:
            return bt("bag.target_has_fainted", target=target.name)
        v = target.vitals
        if v.hp >= v.max_hp and not (self.full_cure and v.status):
            return bt("bag.no_effect")
        return None

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        target = action.target or action.user
        if (why := self.blocked_reason(engine, side, target)):
            return self._refuse(engine, why)
        healed = target.heal(self.data["hp"])
        text = bt("bag.used_item_on_target", article=_a(self.name), item=self.name, target=target.name)
        if healed:
            text = bt_join(text, bt("bag.healed_suffix", healed=healed))
        if self.full_cure and target.vitals.status:
            target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
            target.reset_status_penalties()
            text = bt_join(text, bt("bag.status_cured_suffix"))
        engine.log.append(text)
        return True


class ReviveItem(BagItem):
    category, target_kind = "medicine", "fainted_ally"

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler):
        return None if target.fainted else bt("bag.no_effect")

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        target = action.target or action.user
        if (why := self.blocked_reason(engine, side, target)):
            return self._refuse(engine, why)
        v = target.vitals
        v.hp = v.max_hp if self.data["type"] == "max_revive" else max(1, v.max_hp // 2)
        v.status, v.status_turns, v.toxic_counter = None, 0, 0
        target.reset_status_penalties()
        _rejoin_bench(side, target)
        engine.log.append(bt("bag.used_name_target_hp", article=_a(self.name), name=self.name, target=target.name, hp=v.hp))
        return True


class CureItem(BagItem):
    category, target_kind = "medicine", "alive_ally"

    def _cures(self, status: str | None) -> bool:
        wanted = self.data["cures"]
        return bool(status) and (wanted == "all" or status in _CURES.get(wanted, {wanted}))

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler):
        if target.fainted:
            return bt("bag.target_has_fainted", target=target.name)
        return None if self._cures(target.vitals.status) else bt("bag.no_effect")

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        target = action.target or action.user
        if (why := self.blocked_reason(engine, side, target)):
            return self._refuse(engine, why)
        target.vitals.status, target.vitals.status_turns, target.vitals.toxic_counter = None, 0, 0
        target.reset_status_penalties()
        engine.log.append(bt("bag.used_name_target_status", article=_a(self.name), name=self.name, target=target.name))
        return True


class PPItem(BagItem):
    category, target_kind = "medicine", "alive_ally"

    @property
    def needs_move_choice(self) -> bool:
        return self.data["type"] == "pp"

    def _slots(self, target: Battler, move_slug: str | None = None):
        slots = [s for s in target.moves.slots if s.pp < s.max_pp]
        if self.needs_move_choice:
            if move_slug is not None:
                return [s for s in slots if s.move_slug == move_slug]
            if slots:
                return [min(slots, key=lambda s: s.pp)]
        return slots

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler):
        if target.fainted:
            return bt("bag.target_has_fainted", target=target.name)
        return None if self._slots(target) else bt("bag.no_effect")

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        target = action.target or action.user
        if (why := self.blocked_reason(engine, side, target)):
            return self._refuse(engine, why)
        slots = self._slots(target, action.move_slug)
        if not slots:
            return self._refuse(engine, bt("bag.no_effect"))
        restored: list[str] = []
        for s in slots:
            gained = min(s.max_pp, s.pp + self.data["pp"]) - s.pp
            s.pp += gained
            restored.append(bt("bag.pp_gain", move=engine.moves.spec(s.move_slug).display_name, pp=gained))
        text = bt("bag.used_name_target", article=_a(self.name), name=self.name, target=target.name)
        if self.needs_move_choice:
            text = bt_join(text, bt("bag.pp_restored_one", move=restored[0]))
        else:
            text = bt_join(text, bt("bag.pp_restored_all", moves=", ".join(restored)))
        engine.log.append(text)
        return True


class StatItem(BagItem):
    category = "battle"

    def blocked_reason(self, engine: BattleEngine, side: Side, target: Battler):
        return bt("bag.no_effect") if target.stages[self.data["stat"]] >= 6 else None

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        target = action.user
        if (why := self.blocked_reason(engine, side, target)):
            return self._refuse(engine, why)
        mctx = MoveContext(battle=ctx, move=None, user=target)
        engine.log.append(bt("bag.used_name_target_2", article=_a(self.name), name=self.name, target=target.name))
        await apply_stat_change(mctx, target, self.data["stat"], self.data["stages"])
        engine.log.extend(mctx.result.messages)
        return True


class PokeBall(BagItem):
    category = "ball"

    @staticmethod
    async def _animate_shakes(engine: BattleEngine, shakes: int, critical: bool) -> None:
        hook = engine.on_throw
        if critical:
            if hook:
                await hook(1.2, False)
            return
        words = tuple(bt(f"bag.shake_{w}") for w in ("once", "twice", "three_times"))
        idx = len(engine.log)
        engine.log.append(bt("bag.pok_ball_shook"))
        for i in range(min(max(shakes, 0), 3)):
            engine.log[idx] = bt("bag.ball_shook", shakes="... ".join(words[:i + 1]))
            if hook:
                await hook(0.5, True)

    async def use(self, engine: BattleEngine, ctx: BattleContext, side: Side, action: ItemAction):
        foe_side = next(s for s in engine.sides if s is not side)
        foes = [b for b in foe_side.active if b is not None and not b.fainted]
        if len(foes) != 1:
            return self._refuse(engine, bt("bag.cant_aim", count=bt(f"bag.number.{len(foes)}") if len(foes) in _NUM_WORDS else len(foes)))

        engine.log.append(bt("bag.used_ball", emoji=POKEBALL_EMOJI.get(self.name, ''), name=self.name))
        enc = foe_side.wild_encounter
        if enc is None:
            engine.log.append(bt("bag.name_trainer_knocked_ball", name=foes[0].name))
            return self.name != "Master Ball"

        wild = foes[0]
        mine = action.user
        res = catching.exact_catch_result(
            enc.species, self.name, self.data,
            hp_pct=wild.vitals.hp / wild.vitals.max_hp, status=wild.vitals.status,
            wild_gender=wild.identity.gender, wild_level=wild.identity.level,
            turn=engine.turn_number, is_night=not (6 <= datetime.now().hour < 20), habitat=enc.habitat,
            dex_seen=side.dex_seen, my_species_id=mine.identity.species_id,
            my_level=mine.identity.level, my_gender=mine.identity.gender,
            my_ref_level=max((b.identity.level for b in side.roster), default=mine.identity.level),
            generation=engine.ruleset.number, wild_hp=wild.vitals.hp, wild_max_hp=wild.vitals.max_hp
        )

        critical = False
        if res["guaranteed"]:
            caught, shakes = True, 1
        elif "gen1" in res:
            caught, shakes = catching.gen1_catch_roll(res["gen1"])
        else:
            odds = res["crit_odds_256"]
            critical = odds > 0 and random.randint(0, 255) < odds
            caught, shakes = (catching.catch_check_critical if critical else catching.catch_check)(res["a"], engine.ruleset.number)

        await self._animate_shakes(engine, shakes, critical)
        if caught:
            engine.log.append(bt_join(bt("bag.critical_capture") if critical else "", bt("bag.gotcha_wild_caught", wild=wild.name)))
            wild.caught_ball = self.name
            engine.catch = CatchOutcome(self.name, wild, critical, shakes)
            engine.conclude(side, "caught")
        elif critical:
            engine.log.append(bt("bag.so_close_broke_free"))
        else:
            engine.log.append((
                bt("bag.oh_no_pok_mon"), bt("bag.aww_appeared_be_caught"),
                bt("bag.aargh_almost_had"), bt("bag.gah_so_close_too")
            )[min(shakes, 3)])
        return True


_BY_TYPE = {
    "heal": HealItem, "full": HealItem, "revive": ReviveItem, "max_revive": ReviveItem,
    "cure": CureItem, "pp": PPItem, "pp_all": PPItem, "stat": StatItem
}


@lru_cache(maxsize=None)
def resolve_bag_item(name: str) -> BagItem | None:
    if name in POKEBALL_DATA:
        return PokeBall(name, POKEBALL_DATA[name])
    data = BATTLE_ITEMS.get(name)
    cls = _BY_TYPE.get(data["type"]) if data else None
    return cls(name, data) if cls else None


def usable_bag_names() -> set[str]:
    return {n for n in (*POKEBALL_DATA, *BATTLE_ITEMS) if resolve_bag_item(n) is not None}


async def use_bag_item(engine: BattleEngine, ctx: BattleContext, action: ItemAction) -> None:
    side = engine.field.side_of(action.user)
    item = resolve_bag_item(action.item_name)
    if item is None:
        engine.log.append(bt("bag.item_name_cant_be", item_name=action.item_name))
        return
    tid = action.trainer_id
    bag = side.bags.get(tid) if tid is not None else None
    if tid is not None and (bag is None or bag.get(item.name, 0) <= 0):
        engine.log.append(bt("bag.no_item_s_left", item=item.name))
        return
    if await item.use(engine, ctx, side, action) and bag is not None:
        bag[item.name] -= 1
        side.bag_used[(tid, item.name)] = side.bag_used.get((tid, item.name), 0) + 1
        side.items_used_total += 1
