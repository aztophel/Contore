"""Static evaluation of a model State, from side 0's (the AI's) point of view, squashed into (-1, 1).

Scale: a healthy Pokémon is worth ~100 points, so a one-Pokémon lead is roughly +0.4 after squashing.  Personality
weights shift what the evaluator cares about (own health vs damage dealt, boosts, status, hazards)."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .calc import calc_damage, eff_speed, grounded, hit_chance, type_eff
from .model import PHYS, SPEC, STAT, Mon, State

STATUS_PENALTY = {"burn": 16.0, "paralysis": 14.0, "poison": 8.0, "bad_poison": 14.0, "sleep": 28.0, "freeze": 32.0}
SQUASH = 260.0


@dataclass(frozen=True)
class Weights:
    own: float = 1.0        # weight on own side's value (caution raises it)
    opp: float = 1.0        # weight on opponent side's value (aggression raises it)
    boost: float = 1.0
    status: float = 1.0
    hazard: float = 1.0
    duel: float = 1.0

    @classmethod
    def from_personality(cls, p) -> Weights:
        return cls(own=1.0 + 0.7 * (p.caution - 0.5), opp=1.0 + 0.7 * (p.aggression - 0.5),
                   boost=0.45 + p.setup * 1.1, status=0.45 + p.status * 1.1, hazard=0.45 + p.hazards * 1.1,
                   duel=1.0)


NEUTRAL = Weights()


def usable_moves(m: Mon):
    for i, mv in enumerate(m.moves):
        if m.pp[i] > 0:
            yield i, mv


def best_frac(s: State, asi: int, att: Mon, dfn: Mon, cap_hp: int | None = None) -> float:
    """Best single-turn damage of ``att`` on ``dfn`` as a fraction of the target's *remaining* HP (<=1)."""
    hp = cap_hp if cap_hp is not None else dfn.hp
    if hp <= 0:
        return 0.0
    best = 0.0
    lock = att.lock
    for i, mv in usable_moves(att):
        if mv.cat == STAT:
            continue
        if lock and mv.slug != lock:
            continue
        dmax, _, cp = calc_damage(s, asi, att, dfn, mv)
        if dmax <= 0:
            continue
        d = dmax * 0.925 * (1 + cp * 0.5) * hit_chance(s, att, dfn, mv)
        if mv.recharge:
            d *= 0.55
        if mv.two_turn and not (mv.slug == "solar-beam" and s.weather in ("sun", "harsh-sun")):
            d *= 0.55
        if mv.slug in ("explosion", "self-destruct"):
            d *= 0.6
        f = d / hp
        if f > best:
            best = f
    return min(best, 1.0)


def hazard_fraction(s: State, si: int, m: Mon) -> float:
    side = s.sides[si]
    if m.item == "Heavy-Duty Boots" or m.ability == "magic-guard":
        return 0.0
    f = 0.0
    if side.rocks:
        f += type_eff(s, "Rock", m.types) / 8
    if grounded(s, m):
        if side.spikes:
            f += (1 / 8, 1 / 6, 1 / 4)[side.spikes - 1]
        if side.tspikes and m.status is None and "Poison" not in m.types and "Steel" not in m.types:
            f += 0.06 * side.tspikes
    return f


_MU_CACHE: dict = {}


def clear_caches() -> None:
    _MU_CACHE.clear()


def matchup(s: State, si: int, mi: int) -> float:
    """How good is it to have mon ``mi`` of side ``si`` facing the other side's active? Roughly in [-2.5, 2.5]."""
    side = s.sides[si]
    cand = side.mons[mi]
    foe = s.sides[1 - si].active
    if cand.hp <= 0:
        return -9.0
    osd = s.sides[1 - si]
    key = (si, cand.idx, cand.hp * 24 // cand.maxhp, cand.boosts, cand.status, cand.item, cand.lock,
           foe.idx, foe.hp * 24 // foe.maxhp, foe.boosts, foe.status, foe.item, foe.sub > 0, s.weather, s.troom > 0,
           side.rocks, side.spikes, side.tspikes, side.tailwind > 0, osd.tailwind > 0,
           osd.reflect > 0 or osd.veil > 0, osd.lscreen > 0 or osd.veil > 0)
    v = _MU_CACHE.get(key)
    if v is None:
        v = _MU_CACHE[key] = _matchup(s, si, mi, side, cand, foe)
    return v


def _matchup(s: State, si: int, mi: int, side, cand: Mon, foe: Mon) -> float:
    hz = hazard_fraction(s, si, cand)
    hp_after = max(1, int(cand.hp - hz * cand.maxhp))
    if hp_after <= 1 and hz > 0 and cand.hp - hz * cand.maxhp <= 0:
        return -8.0
    out = best_frac(s, si, cand, foe)
    inn = best_frac(s, 1 - si, foe, cand, cap_hp=hp_after)
    s_c = eff_speed(s, si, cand)
    s_f = eff_speed(s, 1 - si, foe)
    faster = (s_c > s_f) if s.troom <= 0 else (s_c < s_f)
    # a mon that can neither hurt nor be hurt is an even matchup, not an infinite one
    ttk_out = 1.0 / max(out, 0.03)
    ttk_in = 1.0 / max(inn, 0.03)
    v = math.log(ttk_in / ttk_out)
    v = max(-2.2, min(2.2, v))
    if faster:
        v += 0.35 if out >= 0.3 or inn >= 0.3 else 0.1
    elif out >= 1.0 and inn < 1.0:
        v -= 0.0
    v += 0.5 * (hp_after / cand.maxhp - 0.5)
    if cand.status in ("sleep", "freeze"):
        v -= 0.5
    elif cand.status:
        v -= 0.2
    return v


def _boost_value(m: Mon, foe: Mon) -> float:
    b = m.boosts
    phys = spec = False
    for mv in m.moves:
        if mv.cat == PHYS:
            phys = True
        elif mv.cat == SPEC:
            spec = True
    v = 0.0
    if phys:
        v += 8.5 * min(b[0], 4) if b[0] > 0 else 6.0 * max(b[0], -4)
    if spec:
        v += 8.5 * min(b[2], 4) if b[2] > 0 else 6.0 * max(b[2], -4)
    v += 4.0 * (min(b[1], 4) if b[1] > 0 else max(b[1], -4))
    v += 4.0 * (min(b[3], 4) if b[3] > 0 else max(b[3], -4))
    v += 6.5 * (min(b[4], 4) if b[4] > 0 else max(b[4], -4))
    v += 2.0 * min(b[5], 3) + 2.0 * (-min(b[6], 3) if b[6] > 0 else -max(b[6], -3))
    return v


def side_value(s: State, si: int, w: Weights) -> float:
    side = s.sides[si]
    total = 0.0
    bench_alive = 0
    for i, m in enumerate(side.mons):
        if m.hp <= 0:
            continue
        f = m.hp / m.maxhp
        v = (32.0 + 68.0 * f) * m.worth
        if m.status:
            pen = STATUS_PENALTY[m.status] * (0.45 + 0.55 * f)
            v -= pen * (w.status if si == 1 else 1.0)
        if i != side.act:
            bench_alive += 1
        total += v
    act = side.mons[side.act]
    if act.hp > 0:
        foe = s.sides[1 - si].active
        total += _boost_value(act, foe) * w.boost
        if act.sub:
            total += 8.0
        if act.seed:
            total -= 9.0
        if act.conf:
            total -= 5.0
        if act.taunt:
            total -= 3.0
    hz = 0.0
    if bench_alive:
        if side.rocks:
            hz += 7.0
        hz += 4.5 * side.spikes + 4.0 * side.tspikes + (4.0 if side.web else 0)
        hz *= bench_alive * 0.85
    total -= hz * w.hazard
    if side.reflect or side.veil or side.lscreen:
        total += 7.0 * ((side.reflect > 0) + (side.lscreen > 0) + (side.veil > 0) * 1.6) * w.hazard
    if side.tailwind:
        total += 9.0 * min(side.tailwind, 3) / 3 * w.hazard
    if side.wish:
        total += 6.0
    return total


def evaluate(s: State, w: Weights = NEUTRAL) -> float:
    win = s.winner()
    if win is not None:
        return 1.0 - 0.0005 * s.turn if win == 0 else (-1.0 + 0.0005 * s.turn if win == 1 else 0.0)
    me = side_value(s, 0, w)
    them = side_value(s, 1, w)
    diff = me * w.own - them * w.opp
    a0 = s.sides[0].active
    a1 = s.sides[1].active
    if a0.hp > 0 and a1.hp > 0:
        d0 = matchup(s, 0, s.sides[0].act)
        d1 = matchup(s, 1, s.sides[1].act)
        diff += 15.0 * w.duel * (d0 - d1) / 2
    return math.tanh(diff / SQUASH)
