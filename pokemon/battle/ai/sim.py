"""One-turn simulator for the AI's forward model.

``step(state, act0, act1)`` returns ``[(probability, next_state), ...]`` for a single simultaneous turn.  Randomness
is collapsed into the few branches that actually change the game (hit/miss, KO-or-not, full paralysis, the big
secondary effects); everything else uses expected values.  Faint replacements and pivots are resolved inside the step
using a matchup heuristic, so every returned state has a live active Pokémon on each side (or is terminal).

An action is ``(0, move_index)``, ``(1, bench_index)`` or ``(2, 0)`` for "no choice" (must recharge).
"""
from __future__ import annotations

from .calc import (calc_damage, eff_speed, grounded, hit_chance, immune_to, ko_probability, move_priority, type_eff,
                   weather_on)
from .model import (KIND_AILMENT, KIND_ATTACK, KIND_BELLY, KIND_CURSE, KIND_DEBUFF, KIND_DEFOG, KIND_ENCORE,
                    KIND_HAZARD, KIND_HAZE, KIND_HEAL, KIND_PAINSPLIT, KIND_PHAZE, KIND_PROTECT, KIND_REST,
                    KIND_ROOST, KIND_SCREEN, KIND_SEED, KIND_SELFKO, KIND_SETUP, KIND_SUB, KIND_TAILWIND,
                    KIND_TAUNT, KIND_TRICK, KIND_TRICKROOM, KIND_WEATHER, KIND_WISH, HAZARD_MOVES, SCREEN_MOVES,
                    WEATHER_MOVES, PHAZE_MOVES, STAT, ZERO_BOOSTS, Mon, State)

MAX_BRANCHES = 24
WEATHER_ROCKS = {"sun": "Heat Rock", "rain": "Damp Rock", "sand": "Smooth Rock", "hail": "Icy Rock"}
INDIRECT_IMMUNE = ("magic-guard",)
STATUS_BLOCK_ABILITY = {
    "burn": ("water-veil", "water-bubble", "magma-armor" if False else "water-veil"),
    "paralysis": ("limber",), "sleep": ("insomnia", "vital-spirit", "sweet-veil"),
    "poison": ("immunity",), "bad_poison": ("immunity",), "freeze": ("magma-armor",),
}
STAT_DROP_BLOCK = ("clear-body", "white-smoke", "full-metal-body")
Out = list  # list[tuple[float, State]]


def _clamp(v: int) -> int:
    return -6 if v < -6 else 6 if v > 6 else v


def add_boost(m: Mon, idx: int, delta: int) -> bool:
    """Apply a stage change (handles Contrary/Simple); True if anything changed."""
    if m.ability == "contrary":
        delta = -delta
    elif m.ability == "simple":
        delta *= 2
    old = m.boosts[idx]
    new = _clamp(old + delta)
    if new == old:
        return False
    b = list(m.boosts)
    b[idx] = new
    m.boosts = tuple(b)
    return True


def lower_foe(m: Mon, idx: int, delta: int, from_foe: bool = True) -> bool:
    if from_foe and (m.ability in STAT_DROP_BLOCK or (m.ability == "hyper-cutter" and idx == 0 and delta < 0)
                     or m.ability == "mirror-armor"):
        return False
    ok = add_boost(m, idx, delta)
    if ok and from_foe and delta < 0:
        if m.ability == "defiant":
            add_boost(m, 0, 2)
        elif m.ability == "competitive":
            add_boost(m, 2, 2)
    return ok


def can_status(s: State, tsi: int, src: Mon | None, tgt: Mon, status: str, secondary: bool = False) -> bool:
    if tgt.hp <= 0 or tgt.status is not None:
        return False
    types = tgt.types
    if status == "burn" and "Fire" in types:
        return False
    if status == "paralysis" and ("Electric" in types and s.gen >= 6):
        return False
    if status in ("poison", "bad_poison") and ("Poison" in types or "Steel" in types) and not (
            src is not None and src.ability == "corrosion"):
        return False
    if status == "freeze" and ("Ice" in types or weather_on(s) in ("sun", "harsh-sun")):
        return False
    ab = tgt.ability
    if ab in STATUS_BLOCK_ABILITY.get(status, ()):
        return False
    if ab == "comatose" or (ab == "leaf-guard" and weather_on(s) in ("sun", "harsh-sun")):
        return False
    if status == "sleep" and s.terrain == "electric" and grounded(s, tgt):
        return False
    if s.terrain == "misty" and grounded(s, tgt):
        return False
    if s.sides[tsi].safeguard > 0 and not (src is not None and src.ability == "infiltrator"):
        return False
    if secondary and ab == "shield-dust":
        return False
    if ab == "purifying-salt":
        return False
    return True


def set_status(s: State, tsi: int, tgt_idx: int, status: str) -> None:
    t = s.mon_w(tsi, tgt_idx)
    if t.item == "Lum Berry" and not t.used_item:
        t.item = ""
        t.used_item = True
        t.unburden = True
        return
    t.status = status
    t.tox = 0
    t.status_t = 3 if status == "sleep" else 0
    if status == "sleep" and False:
        pass
    # Synchronize / Guts-style reactions are ignored; Natural Cure etc. handled on switch-out.


def chip(s: State, si: int, mi: int, amount: float) -> None:
    """Indirect damage (respects Magic Guard); may faint."""
    m = s.mon_w(si, mi)
    if m.hp <= 0 or m.ability in INDIRECT_IMMUNE:
        return
    m.hp = max(0, m.hp - max(1, int(amount)))


def heal(s: State, si: int, mi: int, amount: float) -> None:
    m = s.mon_w(si, mi)
    if m.hp <= 0:
        return
    m.hp = min(m.maxhp, m.hp + max(1, int(amount)))


# --- switching -------------------------------------------------------------------------------------------
def apply_hazards(s: State, si: int, mi: int) -> None:
    side = s.sides[si]
    m = s.mon_w(si, mi)
    if m.item == "Heavy-Duty Boots":
        return
    if side.rocks and m.ability not in INDIRECT_IMMUNE:
        m.hp = max(0, m.hp - max(1, int(m.maxhp * type_eff(s, "Rock", m.types) / 8)))
    if m.hp <= 0:
        return
    if grounded(s, m):
        if side.spikes and m.ability not in INDIRECT_IMMUNE:
            m.hp = max(0, m.hp - max(1, int(m.maxhp * (1 / 8, 1 / 6, 1 / 4)[min(side.spikes, 3) - 1])))
        if side.tspikes:
            if "Poison" in m.types:
                side.tspikes = 0
            elif m.status is None and "Steel" not in m.types and can_status(s, si, None, m, "poison"):
                set_status(s, si, mi, "bad_poison" if side.tspikes >= 2 else "poison")
        if side.web:
            lower_foe(m, 4, -1)


def on_enter(s: State, si: int) -> None:
    """Switch-in ability effects for the (now active) Pokémon on side ``si``."""
    side = s.sides[si]
    m = side.mons[side.act]
    if m.hp <= 0:
        return
    ab = m.ability
    foe_si = 1 - si
    foe_side = s.sides[foe_si]
    foe = foe_side.mons[foe_side.act]
    if ab == "intimidate" and foe.hp > 0 and foe.ability not in ("clear-body", "hyper-cutter", "white-smoke", "full-metal-body",
                                                                  "inner-focus", "oblivious", "own-tempo", "scrappy"):
        f = s.mon_w(foe_si, foe_side.act)
        if f.sub == 0:
            lower_foe(f, 0, -1)
    elif ab in ("drought", "drizzle", "sand-stream", "snow-warning"):
        kind = {"drought": "sun", "drizzle": "rain", "sand-stream": "sand", "snow-warning": "hail"}[ab]
        if s.weather != kind:
            s.weather = kind
            s.wturns = 8 if m.item == WEATHER_ROCKS.get(kind) else 5
    elif ab == "download" and foe.hp > 0:
        mm = s.mon_w(si, side.act)
        add_boost(mm, 0 if foe.stats[1] * 1.0 < foe.stats[3] else 2, 1)
    elif ab in ("electric-surge", "grassy-surge", "misty-surge", "psychic-surge"):
        s.terrain = ab.split("-")[0]
        s.tturns = 5
    elif ab == "trace" and foe.hp > 0:
        mm = s.mon_w(si, side.act)
        mm.ability = foe.ability
        on_enter(s, si)


def switch_out_effects(s: State, si: int) -> None:
    side = s.sides[si]
    m = side.mons[side.act]
    if m.hp <= 0:
        return
    mm = s.mon_w(si, side.act)
    if mm.ability == "natural-cure":
        mm.status = None
    elif mm.ability == "regenerator":
        mm.hp = min(mm.maxhp, mm.hp + mm.maxhp // 3)
    mm.boosts = ZERO_BOOSTS
    mm.sub = 0
    mm.taunt = 0
    mm.encore = None
    mm.seed = False
    mm.conf = 0
    mm.lock = None
    mm.protect = 0
    mm.protecting = False
    mm.flinch = False
    mm.tox = 1 if mm.status == "bad_poison" else 0
    mm.recharge = False
    mm.last = None


def do_switch(s: State, si: int, new_idx: int, *, fainted: bool = False) -> None:
    side = s.sides[si]
    if not fainted:
        switch_out_effects(s, si)
    side.act = new_idx
    m = s.mon_w(si, new_idx)
    m.first_turn = True
    m.moved = False
    m.last = None
    m.lock = None
    m.protect = 0
    m.protecting = False
    m.tox = 1 if m.status == "bad_poison" else 0
    # a fresh entrant can pick up the mid-turn wish heal etc. - handled at end of turn
    apply_hazards(s, si, new_idx)
    if m.hp > 0:
        on_enter(s, si)


def best_entrant(s: State, si: int, exclude: int = -1) -> int:
    from .evaluate import matchup
    side = s.sides[si]
    best, best_v = -1, -1e9
    for i, m in enumerate(side.mons):
        if m.hp <= 0 or i == side.act or i == exclude:
            continue
        v = matchup(s, si, i)
        if v > best_v:
            best, best_v = i, v
    return best


def settle_replacements(s: State) -> None:
    """Send in replacements for fainted actives, using the matchup heuristic."""
    for si in (0, 1):
        side = s.sides[si]
        if side.mons[side.act].hp <= 0:
            nxt = best_entrant(s, si)
            if nxt >= 0:
                do_switch(s, si, nxt, fainted=True)
    # a replacement may itself have been killed by hazards
    for si in (0, 1):
        side = s.sides[si]
        if side.mons[side.act].hp <= 0:
            nxt = best_entrant(s, si)
            if nxt >= 0:
                do_switch(s, si, nxt, fainted=True)


# --- damage application -----------------------------------------------------------------------------------
def deal_damage(s: State, tsi: int, amount: int, *, ko: bool) -> tuple[int, bool]:
    """Apply damage to side ``tsi``'s active mon. Returns (damage_dealt, fainted)."""
    side = s.sides[tsi]
    t = s.mon_w(tsi, side.act)
    if t.sub > 0:
        take = min(t.sub, amount)
        t.sub -= take
        return take, False
    amount = max(0, amount)
    if amount >= t.hp:
        if t.hp == t.maxhp and (t.item == "Focus Sash" or t.ability == "sturdy"):
            if t.item == "Focus Sash" and t.ability != "sturdy":
                t.item = ""
                t.used_item = True
                t.unburden = True
            amount = t.hp - 1
        else:
            dealt = t.hp
            t.hp = 0
            return dealt, True
    t.hp -= amount
    if t.hp > 0:
        if t.item == "Sitrus Berry" and t.hp * 2 <= t.maxhp:
            t.hp = min(t.maxhp, t.hp + t.maxhp // 4)
            t.item = ""
            t.used_item = True
            t.unburden = True
        elif t.item == "Oran Berry" and t.hp * 2 <= t.maxhp:
            t.hp = min(t.maxhp, t.hp + 10)
            t.item = ""
            t.used_item = True
        elif t.item == "Weakness Policy":
            pass
    return amount, t.hp <= 0


# --- move execution -------------------------------------------------------------------------------------------
def _fail_to_act(s: State, si: int) -> list[tuple[float, bool]]:
    """Probability split ``[(p, acts?), ...]`` for status-based inability to move; mutates nothing."""
    m = s.sides[si].active
    p_act = 1.0
    if m.status == "paralysis":
        p_act *= 0.75
    elif m.status == "freeze":
        p_act *= 0.2
    if m.conf > 0:
        p_act *= 0.67
    if m.flinch:
        p_act = 0.0
    if p_act >= 0.999:
        return [(1.0, True)]
    if p_act <= 0.001:
        return [(1.0, False)]
    return [(p_act, True), (1 - p_act, False)]


def _wake_check(s: State, si: int) -> tuple[float, bool]:
    m = s.sides[si].active
    if m.status != "sleep":
        return 1.0, True
    if si == 0:
        return 1.0, m.status_t <= 1
    return 1.0, False


def exec_move(s: State, si: int, mi: int, acts: tuple) -> Out:
    """Execute the move in slot ``mi`` for side ``si`` against the other side's active. Returns outcome branches."""
    side = s.sides[si]
    att = side.mons[side.act]
    if att.hp <= 0:
        return [(1.0, s)]
    fsi = 1 - si
    # pre-move status gates -------------------------------------------------------------------
    outs: Out = []
    if att.recharge:
        t = s.clone()
        a = t.act_w(si)
        a.recharge = False
        a.moved = True
        return [(1.0, t)]
    # sleep handling
    sleeping = att.status == "sleep"
    wake_p = 1.0
    if sleeping:
        if si == 0:
            woke = att.status_t <= 1
            wake_p = 1.0 if woke else 0.0
        else:
            wake_p = 0.35
    gates = _fail_to_act(s, si)
    mv = att.moves[mi] if mi >= 0 else None
    sleep_ok_move = mv is not None and mv.slug in ("sleep-talk", "snore")
    branches: list[tuple[float, bool, bool]] = []  # (p, acts, woke)
    if sleeping and not sleep_ok_move:
        if wake_p >= 0.999:
            for p, a in gates:
                branches.append((p, a, True))
        elif wake_p <= 0.001:
            branches.append((1.0, False, False))
        else:
            branches.append((1 - wake_p, False, False))
            for p, a in gates:
                branches.append((wake_p * p, a, True))
    else:
        for p, a in gates:
            branches.append((p, a, False))
    for p, acts_ok, woke in branches:
        t = s.clone()
        a = t.act_w(si)
        a.moved = True
        if not acts_ok:
            if a.status == "sleep" and not woke:
                a.status_t = max(0, a.status_t - 1)
            if a.status == "freeze":
                pass
            a.flinch = False
            if a.status == "sleep" and woke:
                a.status = None
            outs.append((p, t))
            continue
        if woke and a.status == "sleep":
            a.status = None
            a.status_t = 0
        if a.conf > 0:
            a.conf -= 1
        a.flinch = False
        if mv is None:
            outs.append((p, t))
            continue
        for p2, t2 in _use_move(t, si, mi, acts):
            outs.append((p * p2, t2))
    return outs


def _use_move(s: State, si: int, mi: int, acts: tuple) -> Out:
    fsi = 1 - si
    a = s.act_w(si)
    mv = a.moves[mi]
    # PP / bookkeeping
    pp = list(a.pp)
    if mi < len(pp) and pp[mi] > 0:
        pp[mi] -= 1
        a.pp = tuple(pp)
    if mv.kind != KIND_PROTECT:
        a.protect = 0
    a.last = mv.slug
    if a.item in ("Choice Band", "Choice Specs", "Choice Scarf"):
        a.lock = mv.slug
    f_side = s.sides[fsi]
    foe = f_side.mons[f_side.act]
    kind = mv.kind
    if kind == KIND_ATTACK:
        return _attack(s, si, mi, mv, acts)
    # ------------- non-damaging moves -------------
    if kind in (KIND_AILMENT, KIND_SEED, KIND_TAUNT, KIND_DEBUFF, KIND_ENCORE, KIND_PHAZE, KIND_TRICK) and foe.hp > 0:
        if foe.protecting:
            return [(1.0, s)]
        if foe.sub > 0 and mv.slug not in ("whirlwind", "roar"):
            return [(1.0, s)]
        if foe.ability == "magic-bounce" or (foe.ability == "magic-coat"):
            return [(1.0, s)]
        if kind in (KIND_AILMENT, KIND_SEED) and immune_to(s, a, foe, mv):
            return [(1.0, s)]
        if kind == KIND_PHAZE and (foe.ability == "suction-cups"):
            return [(1.0, s)]
        if kind == KIND_AILMENT and not can_status(s, fsi, a, foe, mv.ailment):
            if mv.ailment != "confusion":
                return [(1.0, s)]
    if kind == KIND_SELFKO:
        a.hp = 0
        return [(1.0, s)]
    outs: Out = []
    p_hit = 1.0
    if kind == KIND_PROTECT and a.protect > 0:
        p_hit = (1 / 3) ** a.protect          # consecutive Protects usually fail
    elif kind in (KIND_AILMENT, KIND_SEED, KIND_TAUNT, KIND_DEBUFF, KIND_ENCORE, KIND_PHAZE, KIND_TRICK) and foe.hp > 0:
        p_hit = hit_chance(s, a, foe, mv)
    if p_hit < 0.999:
        outs.append((1 - p_hit, s.clone()))
    t = s if p_hit >= 0.999 else s.clone()
    _status_effect(t, si, fsi, mv, kind)
    outs.append((p_hit, t))
    return outs


def _status_effect(t: State, si: int, fsi: int, mv, kind: int) -> None:
    a = t.act_w(si)
    f_side = t.sides[fsi]
    fi = f_side.act
    foe = f_side.mons[fi]
    own_side = t.sides[si]
    if kind == KIND_AILMENT:
        if mv.ailment == "confusion":
            if foe.conf == 0 and foe.hp > 0:
                t.mon_w(fsi, fi).conf = 3
        elif foe.hp > 0:
            set_status(t, fsi, fi, mv.ailment)
    elif kind == KIND_SETUP:
        for idx, d in mv.boosts:
            add_boost(a, idx, d)
    elif kind == KIND_BELLY:
        if a.hp * 2 > a.maxhp and a.boosts[0] < 6:
            a.hp -= a.maxhp // 2
            b = list(a.boosts)
            b[0] = 6
            a.boosts = tuple(b)
    elif kind in (KIND_HEAL, KIND_ROOST):
        frac = mv.heal or 0.5
        if mv.slug in ("moonlight", "synthesis", "morning-sun"):
            w = weather_on(t)
            frac = 2 / 3 if w in ("sun", "harsh-sun") else 0.25 if w else 0.5
        a.hp = min(a.maxhp, a.hp + int(a.maxhp * frac))
    elif kind == KIND_HAZARD:
        fs = f_side
        attr = HAZARD_MOVES[mv.slug]
        cap = {"rocks": 1, "spikes": 3, "tspikes": 2, "web": 1}[attr]
        if getattr(fs, attr) < cap:
            setattr(fs, attr, getattr(fs, attr) + 1)
    elif kind == KIND_SCREEN:
        attr = SCREEN_MOVES[mv.slug]
        if getattr(own_side, attr) == 0 and (attr != "veil" or t.weather == "hail"):
            setattr(own_side, attr, 8 if a.item == "Light Clay" else 5)
    elif kind == KIND_WEATHER:
        w = WEATHER_MOVES[mv.slug]
        if t.weather != w:
            t.weather = w
            t.wturns = 8 if a.item == WEATHER_ROCKS.get(w) else 5
    elif kind == KIND_TAILWIND:
        if own_side.tailwind == 0:
            own_side.tailwind = 4
    elif kind == KIND_TRICKROOM:
        t.troom = 0 if t.troom > 0 else 5
    elif kind == KIND_PROTECT:
        # consecutive-use odds are 1/3 per previous success
        a.protecting = True
        a.protect += 1
    elif kind == KIND_SUB:
        cost = a.maxhp // 4
        if a.sub == 0 and a.hp > cost:
            a.hp -= cost
            a.sub = cost
    elif kind == KIND_SEED:
        if "Grass" not in foe.types and not foe.seed and foe.hp > 0:
            t.mon_w(fsi, fi).seed = True
    elif kind == KIND_TAUNT:
        if foe.taunt == 0 and foe.hp > 0 and foe.ability != "oblivious":
            t.mon_w(fsi, fi).taunt = 3
    elif kind == KIND_DEBUFF:
        if foe.hp > 0:
            f = t.mon_w(fsi, fi)
            for idx, d in mv.boosts:
                lower_foe(f, idx, d)
    elif kind == KIND_PHAZE:
        _phaze(t, fsi)
    elif kind == KIND_HAZE:
        for sj in (0, 1):
            m = t.act_w(sj)
            m.boosts = ZERO_BOOSTS
    elif kind == KIND_DEFOG:
        for sd in (own_side, f_side):
            sd.rocks = sd.spikes = sd.tspikes = sd.web = 0
        f_side.reflect = f_side.lscreen = f_side.veil = 0
    elif kind == KIND_WISH:
        if own_side.wish == 0:
            own_side.wish = 2
            own_side.wish_hp = a.maxhp // 2
    elif kind == KIND_REST:
        if a.hp < a.maxhp and a.status != "sleep" and a.ability not in ("insomnia", "vital-spirit"):
            a.hp = a.maxhp
            a.status = "sleep"
            a.status_t = 2
    elif kind == KIND_PAINSPLIT:
        if foe.hp > 0:
            avg = (a.hp + foe.hp) // 2
            a.hp = min(a.maxhp, avg)
            t.mon_w(fsi, fi).hp = min(foe.maxhp, avg)
    elif kind == KIND_ENCORE:
        if mv.slug == "encore" and foe.last and foe.hp > 0 and foe.encore is None:
            t.mon_w(fsi, fi).encore = foe.last
    elif kind == KIND_TRICK:
        if foe.hp > 0 and (a.item or foe.item):
            f = t.mon_w(fsi, fi)
            a.item, f.item = f.item, a.item
            a.lock = f.lock = None
    elif kind == KIND_CURSE:
        if "Ghost" not in a.types:
            add_boost(a, 0, 1)
            add_boost(a, 1, 1)
            add_boost(a, 4, -1)


def _phaze(t: State, tsi: int) -> None:
    side = t.sides[tsi]
    bench = side.alive_bench()
    if not bench or side.mons[side.act].hp <= 0:
        return
    from .evaluate import matchup
    ranked = sorted(bench, key=lambda i: matchup(t, tsi, i))
    pick = ranked[len(ranked) // 2]
    do_switch(t, tsi, pick)


def _attack(s: State, si: int, mi: int, mv, acts: tuple) -> Out:
    fsi = 1 - si
    a = s.sides[si].active
    f_side = s.sides[fsi]
    foe = f_side.active
    if foe.hp <= 0:
        return [(1.0, s)]
    # self-KO
    if mv.slug in ("explosion", "self-destruct"):
        s.act_w(si).hp = 0
    if foe.protecting and mv.slug not in ("feint",):
        return [(1.0, s)]
    # move-specific conditions
    slug = mv.slug
    if slug == "fake-out" and not a.first_turn:
        return [(1.0, s)]
    if slug == "sucker-punch":
        fa = acts[fsi]
        fmv = foe.moves[fa[1]] if fa[0] == 0 and 0 <= fa[1] < len(foe.moves) else None
        if fmv is None or fmv.cat == STAT or foe.moved:
            return [(1.0, s)]
    if slug in ("dream-eater",) and foe.status != "sleep":
        return [(1.0, s)]
    if mv.ohko:
        return _ohko(s, si, mv)
    dmax, eff, cp = calc_damage(s, si, a, foe, mv)
    if dmax <= 0 and slug not in ("counter", "mirror-coat", "metal-burst"):
        return [(1.0, s)]
    if slug in ("counter", "mirror-coat", "metal-burst"):
        return [(1.0, s)]
    p_hit = hit_chance(s, a, foe, mv)
    expected = dmax * 0.925 * (1 + cp * 0.5)
    # base substitute / ko logic
    outs: Out = []
    if p_hit < 0.999:
        miss = s.clone()
        if slug in ("jump-kick", "high-jump-kick"):
            chip(miss, si, miss.sides[si].act, a.maxhp / 2)
        outs.append((1 - p_hit, miss))
    hp_eff = foe.hp + foe.sub if foe.sub else foe.hp
    p_ko = ko_probability(dmax, hp_eff) if (foe.sub == 0) else 0.0
    ko_branch = p_ko > 0
    # sash / sturdy make a "KO" a non-KO at 1 HP; deal_damage handles it
    branches: list[tuple[float, int, bool]] = []
    if p_ko >= 0.999:
        branches.append((p_hit, int(dmax * 0.93) + 1 if dmax * 0.93 >= foe.hp else foe.hp, True))
    elif ko_branch:
        branches.append((p_hit * p_ko, max(foe.hp, 1), True))
        nonko = int(min(foe.hp - 1, dmax * 0.89))
        branches.append((p_hit * (1 - p_ko), max(1, nonko), False))
    else:
        branches.append((p_hit, max(1, int(expected)) if expected >= 1 else 1, False))
    for p, dmg, is_ko in branches:
        t = s.clone()
        _apply_hit(t, si, mv, dmg, eff, is_ko, acts)
        # branch on large secondary effects
        sec = _secondary(t, si, mv)
        for p2, t2 in sec:
            _finish_attack(t2, si, mv)
            outs.append((p * p2, t2))
    return outs


def _ohko(s: State, si: int, mv) -> Out:
    fsi = 1 - si
    a = s.sides[si].active
    foe = s.sides[fsi].active
    if foe.level > a.level or immune_to(s, a, foe, mv) or foe.protecting:
        return [(1.0, s)]
    p = max(0.0, min(1.0, (a.level - foe.level + 30) / 100))
    if foe.ability == "sturdy":
        return [(1.0, s)]
    hit = s.clone()
    hit.act_w(fsi).hp = 0
    return [(1 - p, s), (p, hit)]


def _apply_hit(t: State, si: int, mv, dmg: int, eff: float, is_ko: bool, acts: tuple) -> None:
    fsi = 1 - si
    a = t.act_w(si)
    foe_idx = t.sides[fsi].act
    foe_before = t.sides[fsi].mons[foe_idx]
    had_sub = foe_before.sub > 0
    dealt, fainted = deal_damage(t, fsi, dmg, ko=is_ko)
    foe = t.sides[fsi].mons[foe_idx]
    if dealt > 0 and not had_sub:
        if mv.drain and a.hp > 0:
            amt = dealt * mv.drain
            if a.item == "Big Root":
                amt *= 1.3
            if foe.ability == "liquid-ooze":
                chip(t, si, t.sides[si].act, amt)
            else:
                a.hp = min(a.maxhp, a.hp + max(1, int(amt)))
        if mv.recoil and a.ability not in ("rock-head", "magic-guard") and a.hp > 0:
            a.hp = max(0, a.hp - max(1, int(dealt * mv.recoil)))
    if a.item == "Life Orb" and dealt > 0 and a.ability not in ("magic-guard", "sheer-force") and a.hp > 0:
        a.hp = max(0, a.hp - max(1, a.maxhp // 10))
    if mv.contact and dealt > 0 and not had_sub and a.hp > 0:
        if foe.item == "Rocky Helmet":
            a.hp = max(0, a.hp - max(1, a.maxhp // 6))
        if foe.ability in ("rough-skin", "iron-barbs") and a.ability != "magic-guard" and a.hp > 0:
            a.hp = max(0, a.hp - max(1, a.maxhp // 8))
    if fainted:
        if a.ability == "moxie" and a.hp > 0:
            add_boost(a, 0, 1)
        if a.ability == "beast-boost":
            pass
    elif mv.kind == KIND_ATTACK and not had_sub:
        # knock-off removes the target's item
        if mv.slug == "knock-off" and foe.item and not foe.used_item:
            f = t.mon_w(fsi, foe_idx)
            f.item = ""
            f.used_item = True
            f.unburden = True
        if mv.slug == "fake-out" and not foe.moved:
            t.mon_w(fsi, foe_idx).flinch = True
        elif mv.flinch >= 0.3 and not foe.moved and foe.ability != "inner-focus":
            pass
    if mv.recharge and a.hp > 0:
        a.recharge = True
    if mv.slug == "rapid-spin" and t.sides[si].rocks + t.sides[si].spikes + t.sides[si].tspikes + t.sides[si].web:
        sd = t.sides[si]
        sd.rocks = sd.spikes = sd.tspikes = sd.web = 0
        a.seed = False


def _secondary(t: State, si: int, mv) -> list[tuple[float, State]]:
    """Secondary effects of a landed attack. Large (>=30%) status chances branch; self stat changes apply."""
    fsi = 1 - si
    a = t.sides[si].active
    f_side = t.sides[fsi]
    foe = f_side.active
    out = [(1.0, t)]
    if foe.hp > 0 and mv.ail_chance and mv.ailment and a.ability != "sheer-force":
        chance = mv.ail_chance * (2 if a.ability == "serene-grace" else 1)
        chance = min(1.0, chance)
        if chance >= 0.25 and foe.sub == 0 and (mv.ailment == "confusion" and foe.conf == 0 or can_status(
                t, fsi, a, foe, mv.ailment, secondary=True) and not immune_to_secondary(t, a, foe, mv)):
            hit = t.clone()
            if mv.ailment == "confusion":
                hit.mon_w(fsi, f_side.act).conf = 3
            else:
                set_status(hit, fsi, f_side.act, mv.ailment)
            out = [(chance, hit), (1 - chance, t)] if chance < 0.999 else [(1.0, hit)]
    if mv.boosts and a.ability != "sheer-force":
        if mv.boost_self:
            if mv.boost_chance >= 0.999 or mv.slug in ("close-combat", "superpower", "overheat", "leaf-storm", "draco-meteor"):
                for _p, st in out:
                    for idx, d in mv.boosts:
                        add_boost(st.act_w(si), idx, d)
        elif mv.boost_chance >= 0.999 and foe.hp > 0 and foe.sub == 0:
            for _p, st in out:
                if st.sides[fsi].active.hp > 0:
                    for idx, d in mv.boosts:
                        lower_foe(st.mon_w(fsi, f_side.act), idx, d)
    return out


def immune_to_secondary(t: State, a: Mon, foe: Mon, mv) -> bool:
    return foe.ability == "shield-dust"


def _finish_attack(t: State, si: int, mv) -> None:
    """Pivot / phaze after the hit lands."""
    fsi = 1 - si
    a = t.sides[si].active
    foe = t.sides[fsi].active
    if mv.pivot and a.hp > 0 and foe.hp > 0 or (mv.pivot and a.hp > 0):
        nxt = best_entrant(t, si)
        if nxt >= 0 and not (foe.hp <= 0 and False):
            do_switch(t, si, nxt)
    elif mv.slug in PHAZE_MOVES and foe.hp > 0 and a.hp > 0:
        _phaze(t, fsi)


# --- turn ----------------------------------------------------------------------------------------------------
def _order(s: State, acts: tuple) -> list[tuple[float, int]]:
    """Ordered list of side indices that use a move this turn, with a tie weight (None = no tie)."""
    movers = []
    for si in (0, 1):
        act = acts[si]
        if act[0] == 1:
            continue
        m = s.sides[si].active
        if m.hp <= 0:
            continue
        mv = m.moves[act[1]] if act[0] == 0 and act[1] >= 0 else None
        pr = move_priority(m, mv, m.hp == m.maxhp or s.gen < 7) if mv is not None else 0
        sp = eff_speed(s, si, m)
        movers.append((si, pr, sp))
    return movers


def step(s: State, acts: tuple) -> Out:
    """Simulate one full turn."""
    base = s.clone()
    base.turn += 1
    for si in (0, 1):
        for m in base.sides[si].mons:
            pass
    # clear per-turn flags
    for si in (0, 1):
        m = base.act_w(si)
        m.moved = False
        m.protecting = False
        m.flinch = False if m.hp > 0 else m.flinch
    # 1. switches
    for si in (0, 1):
        if acts[si][0] == 1:
            tgt = acts[si][1]
            if base.sides[si].mons[tgt].hp > 0 and tgt != base.sides[si].act:
                do_switch(base, si, tgt)
    movers = _order(base, acts)
    if not movers:
        outs = [(1.0, base)]
    else:
        movers.sort(key=lambda e: (-e[1], e[2] if base.troom > 0 else -e[2]))
        tie = len(movers) == 2 and movers[0][1] == movers[1][1] and abs(movers[0][2] - movers[1][2]) < 1e-9
        orders = [([m[0] for m in movers], 1.0)]
        if tie:
            orders = [([movers[0][0], movers[1][0]], 0.5), ([movers[1][0], movers[0][0]], 0.5)]
        outs = []
        for order, pw in orders:
            partial: Out = [(pw, base)]
            for si in order:
                nxt: Out = []
                for p, st in partial:
                    if st.winner() is not None:
                        nxt.append((p, st))
                        continue
                    act = acts[si]
                    a = st.sides[si].active
                    if a.hp <= 0:
                        nxt.append((p, st))
                        continue
                    # recharge forces no-op; locked-in move handled by legal-action filter
                    mi = act[1] if act[0] == 0 else -1
                    for p2, st2 in exec_move(st, si, mi, acts):
                        nxt.append((p * p2, st2))
                partial = _prune(nxt)
            outs.extend(partial)
    final: Out = []
    for p, st in outs:
        if st.winner() is None:
            end_of_turn(st)
        settle_replacements(st)
        final.append((p, st))
    return _prune(final)


def _prune(outs: Out) -> Out:
    if len(outs) <= MAX_BRANCHES:
        return outs
    outs = sorted(outs, key=lambda e: -e[0])
    keep = outs[:MAX_BRANCHES]
    tot = sum(p for p, _ in outs)
    kept = sum(p for p, _ in keep)
    scale = tot / kept if kept else 1.0
    return [(p * scale, st) for p, st in keep]


def end_of_turn(s: State) -> None:
    w = weather_on(s)
    for si in (0, 1):
        side = s.sides[si]
        mi = side.act
        m = side.mons[mi]
        if m.hp <= 0:
            continue
        m = s.mon_w(si, mi)
        # weather chip / heal
        if w == "sand" and not (set(m.types) & {"Rock", "Ground", "Steel"}) and m.ability not in (
                "sand-veil", "sand-rush", "sand-force", "overcoat", "magic-guard") and m.item != "Safety Goggles":
            m.hp = max(0, m.hp - max(1, m.maxhp // 16))
        elif w == "hail" and "Ice" not in m.types and m.ability not in ("ice-body", "snow-cloak", "overcoat", "magic-guard") \
                and m.item != "Safety Goggles":
            m.hp = max(0, m.hp - max(1, m.maxhp // 16))
        if m.hp > 0:
            if w == "hail" and m.ability == "ice-body":
                m.hp = min(m.maxhp, m.hp + m.maxhp // 16)
            elif w in ("rain", "heavy-rain") and m.ability == "rain-dish":
                m.hp = min(m.maxhp, m.hp + m.maxhp // 16)
            elif w in ("rain", "heavy-rain") and m.ability == "dry-skin":
                m.hp = min(m.maxhp, m.hp + m.maxhp // 8)
            elif w in ("sun", "harsh-sun") and m.ability in ("dry-skin", "solar-power"):
                m.hp = max(0, m.hp - m.maxhp // 8)
        if m.hp <= 0:
            continue
        # items
        if m.item == "Leftovers":
            m.hp = min(m.maxhp, m.hp + max(1, m.maxhp // 16))
        elif m.item == "Black Sludge":
            if "Poison" in m.types:
                m.hp = min(m.maxhp, m.hp + max(1, m.maxhp // 16))
            elif m.ability != "magic-guard":
                m.hp = max(0, m.hp - max(1, m.maxhp // 8))
        elif m.item == "Flame Orb" and m.status is None and "Fire" not in m.types:
            m.status = "burn"
        elif m.item == "Toxic Orb" and m.status is None and "Poison" not in m.types and "Steel" not in m.types:
            m.status = "bad_poison"
        # status damage
        if m.hp > 0 and m.ability != "magic-guard":
            st = m.status
            if st == "burn":
                m.hp = max(0, m.hp - max(1, int(m.maxhp * s.burn_frac)))
            elif st == "poison":
                if m.ability == "poison-heal":
                    m.hp = min(m.maxhp, m.hp + m.maxhp // 8)
                else:
                    m.hp = max(0, m.hp - max(1, m.maxhp // 8))
            elif st == "bad_poison":
                if m.ability == "poison-heal":
                    m.hp = min(m.maxhp, m.hp + m.maxhp // 8)
                else:
                    m.tox = min(15, m.tox + 1)
                    m.hp = max(0, m.hp - max(1, m.maxhp // 16) * m.tox)
        if m.hp > 0 and m.ability == "shed-skin" and m.status:
            pass
        if m.hp > 0 and m.ability == "speed-boost":
            add_boost(m, 4, 1)
        m.protecting = False
    # leech seed (after status)
    for si in (0, 1):
        m = s.sides[si].mons[s.sides[si].act]
        if m.hp > 0 and m.seed and m.ability != "magic-guard":
            amt = max(1, m.maxhp // 8)
            mm = s.mon_w(si, s.sides[si].act)
            mm.hp = max(0, mm.hp - amt)
            osd = s.sides[1 - si]
            o = osd.mons[osd.act]
            if o.hp > 0:
                s.mon_w(1 - si, osd.act).hp = min(o.maxhp, o.hp + amt)
    for si in (0, 1):
        side = s.sides[si]
        if side.wish > 0:
            side.wish -= 1
            if side.wish == 0:
                m = side.mons[side.act]
                if m.hp > 0:
                    s.mon_w(si, side.act).hp = min(m.maxhp, m.hp + side.wish_hp)
        for attr in ("reflect", "lscreen", "veil", "tailwind", "safeguard"):
            v = getattr(side, attr)
            if v > 0:
                setattr(side, attr, v - 1)
        m = side.mons[side.act]
        if m.hp > 0 and (m.taunt or m.encore):
            mm = s.mon_w(si, side.act)
            if mm.taunt:
                mm.taunt -= 1
            if mm.encore and False:
                mm.encore = None
    if s.wturns > 0 and s.weather:
        s.wturns -= 1
        if s.wturns <= 0:
            s.weather = None
    if s.tturns > 0 and s.terrain:
        s.tturns -= 1
        if s.tturns <= 0:
            s.terrain = None
    if s.troom > 0:
        s.troom -= 1
    if s.gravity > 0:
        s.gravity -= 1
    for si in (0, 1):
        m = s.sides[si].active
        if m.first_turn:
            s.act_w(si).first_turn = False
