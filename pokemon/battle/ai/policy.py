"""Decision layer for the boss AI: search results -> a goodness/personality-shaped choice -> engine actions."""
from __future__ import annotations

import logging
import math
import random
import time
from dataclasses import dataclass, field

from pokemon.ui.actions import BattleAction, MoveAction, SwitchAction

from . import legacy
from .evaluate import Weights, clear_caches, matchup
from .model import State, snapshot
from .profile import DEFAULT_PROFILE, AIProfile, Personality, pick_by_goodness
from .search import Budget, BudgetExceeded, Searcher, action_score, legal_actions, solve_game
from .sim import best_entrant, do_switch

log = logging.getLogger(__name__)


@dataclass
class Memory:
    """Per-battle, per-side state that persists between decisions."""
    rng: random.Random
    turns_decided: int = 0
    revealed: dict = field(default_factory=dict)       # opponent battler id -> set of move slugs seen used
    last_report: dict | None = None


def _memory(engine, side, profile: AIProfile) -> Memory:
    store = engine.__dict__.setdefault("_boss_ai_memory", {})
    mem = store.get(id(side))
    if mem is None:
        mem = store[id(side)] = Memory(rng=profile.make_rng())
    return mem


def _living(battlers) -> list:
    return [b for b in battlers if b is not None and not b.fainted]


def _is_singles(side, opp_side) -> bool:
    return len([b for b in side.active if b is not None]) <= 1 and len([b for b in opp_side.active if b is not None]) <= 1


# --- budgets ------------------------------------------------------------------------------------------------------
def _budget_for(p: Personality, profile: AIProfile) -> tuple[int, int, float]:
    """(max_depth, node_budget, seconds) from the foresight trait."""
    f = p.foresight
    depth = 2 if f < 0.34 else 3 if f < 0.8 else 4
    nodes = int(2500 + 14000 * f)
    return depth, nodes, profile.max_seconds


@dataclass
class Decision:
    """What the AI decided and why - kept so the lab can show/diagnose it."""
    kind: str
    chosen: str
    options: list[tuple[str, float]]
    depth: int
    value: float
    nodes: int
    seconds: float


def _describe(st: State, act: tuple[int, int]) -> str:
    m = st.sides[0].active
    if act[0] == 1:
        return f"switch:{st.sides[0].mons[act[1]].name}"
    if act[0] == 2 or act[1] < 0:
        return "struggle"
    return f"move:{m.moves[act[1]].slug}"


def _to_engine_action(engine, side, st: State, handles: dict, act: tuple[int, int]) -> BattleAction:
    active = handles[(0, st.sides[0].act)]
    if act[0] == 1:
        return SwitchAction(user=active, replacement=handles[(0, act[1])])
    if act[0] == 2 or act[1] < 0:
        legal = engine.legal_moves(active)
        usable = [m for m in legal if not m.disabled]
        if usable:
            slug = usable[0].slug
        elif act[0] == 2 and legal:            # must recharge: any submitted move is skipped by the engine
            slug = legal[0].slug
        else:
            slug = "struggle"
        return MoveAction(user=active, move_slug=slug)
    return MoveAction(user=active, move_slug=st.sides[0].active.moves[act[1]].slug)


# --- main decisions ---------------------------------------------------------------------------------------------
def human_prior(st: State, si: int, acts: list) -> list[float]:
    """How a typical player picks among ``acts``: attack with the move that does the most (and takes KOs), switch out
    when the current matchup is bad, rarely switch when it is good."""
    side = st.sides[si]
    cur = matchup(st, si, side.act)
    sw_total = max(0.03, min(0.65, 0.28 - 0.2 * cur))
    mv_w, sw_w = [], []
    for a in acts:
        if a[0] == 1:
            sw_w.append(math.exp(1.6 * matchup(st, si, a[1])))
        else:
            mv_w.append(math.exp(5.0 * action_score(st, si, a)))
    ms, ss = sum(mv_w), sum(sw_w)
    if not mv_w:
        sw_total = 1.0
    if not sw_w:
        sw_total = 0.0
    out, mi, wi = [], 0, 0
    for a in acts:
        if a[0] == 1:
            out.append(sw_total * sw_w[wi] / ss)
            wi += 1
        else:
            out.append((1 - sw_total) * mv_w[mi] / ms)
            mi += 1
    return out


def _opponent_model(prior: list[float], q: list[float], read: float) -> list[float]:
    """Blend the equilibrium column mix with the humanlike prior: the equilibrium keeps the AI from being exploited,
    the prior lets it exploit a player who just does the obvious thing."""
    lam = 0.2 + 0.4 * read
    return [(1 - lam) * qj + lam * hj for qj, hj in zip(q, prior)]


def _row_values(M, q_eff, p: Personality) -> list[float]:
    vals = []
    for row in M:
        e = sum(x * w for x, w in zip(row, q_eff))
        var = sum(w * (x - e) ** 2 for x, w in zip(row, q_eff))
        sd = math.sqrt(max(var, 0.0))
        worst = min(row)
        kappa = 0.22 * p.caution
        v = (1 - kappa) * e + kappa * worst
        v += (p.risk - 0.5) * 0.35 * sd
        vals.append(v)
    return vals


def _select(vals: list[float], profile: AIProfile, p: Personality, rng: random.Random) -> int:
    """goodness 1.0 is an exact argmax (random only between exactly equal values) and 0.0 an exact argmin; in between
    the unpredictability trait flattens (high) or sharpens (low) how closely choices follow the values."""
    sharp = 1.5 - p.unpredictability
    return pick_by_goodness(vals, profile.goodness, rng, sharpness=sharp)


def decide(engine, side, opp_side, profile: AIProfile) -> tuple[BattleAction, Decision]:
    t0 = time.perf_counter()
    clear_caches()
    mem = _memory(engine, side, profile)
    rng = mem.rng
    p = profile.personality.jittered(rng, profile.mood)
    st, handles = snapshot(engine, side, opp_side, mem, info=profile.info)
    A = legal_actions(st, 0, root=True)
    B = legal_actions(st, 1, root=True)
    if not A:
        raise ValueError("no legal actions")
    if len(A) == 1:
        act = A[0]
        d = Decision("only", _describe(st, act), [(_describe(st, act), 0.0)], 0, 0.0, 0, time.perf_counter() - t0)
        return _to_engine_action(engine, side, st, handles, act), d
    if not B:
        B = [(0, -1)]
    weights = Weights.from_personality(p)
    max_depth, nodes, secs = _budget_for(p, profile)
    deadline = t0 + secs
    M = None
    reached = 0
    used = 0
    for depth in range(1, max_depth + 1):
        budget = Budget(nodes=10 ** 9 if depth == 1 else nodes, deadline=float("inf") if depth == 1 else deadline)
        searcher = Searcher(weights, budget)
        try:
            Mnew = searcher.root_matrix(st, A, B, depth)
        except BudgetExceeded:
            used += budget.used
            break
        used += budget.used
        M, reached = Mnew, depth
        if budget.used > nodes * 0.30 or time.perf_counter() - t0 > secs * 0.35:
            break          # the next depth would cost ~8x more: not affordable
    v, pn, qn = solve_game(M)
    q_eff = _opponent_model(human_prior(st, 1, B), qn, p.read)
    vals = _row_values(M, q_eff, p)
    for i, a in enumerate(A):
        if a[0] == 1:
            vals[i] += (p.switchiness - 0.5) * 0.06
    idx = _select(vals, profile, p, rng)
    act = A[idx]
    mem.turns_decided += 1
    d = Decision("move", _describe(st, act), [(_describe(st, a), vals[i]) for i, a in enumerate(A)], reached, v, used,
                 time.perf_counter() - t0)
    mem.last_report = {"decision": d, "opp_options": B, "nash_row": pn, "nash_col": qn}
    return _to_engine_action(engine, side, st, handles, act), d


def decide_replacement(engine, side, opp_side, profile: AIProfile) -> tuple[list[SwitchAction], Decision]:
    t0 = time.perf_counter()
    clear_caches()
    mem = _memory(engine, side, profile)
    rng = mem.rng
    p = profile.personality.jittered(rng, profile.mood)
    st, handles = snapshot(engine, side, opp_side, mem, info=profile.info)
    legal = list(engine.legal_switches(side))
    legal_idx = [i for i in range(len(st.sides[0].mons)) if handles[(0, i)] in legal]
    if not legal_idx:
        raise ValueError("choose_replacements called but no legal replacement exists")
    slot_list = list(engine._awaiting_replacement.get(id(side)) or [])
    vacated = side.active[slot_list[0]] if slot_list and slot_list[0] < len(side.active) and side.active[slot_list[0]] is not None else None
    pivot = any(k[0] == id(side) for k in engine._pivot_slots)
    weights = Weights.from_personality(p)
    max_depth, nodes, secs = _budget_for(p, profile)
    depth = max(1, min(max_depth, 3) - 1)
    vals = []
    used = 0
    for idx in legal_idx:
        t = st.clone()
        do_switch(t, 0, idx, fainted=not pivot)
        if t.sides[1].active.hp <= 0:
            nxt = best_entrant(t, 1)
            if nxt >= 0:
                do_switch(t, 1, nxt, fainted=True)
        budget = Budget(nodes=max(1500, nodes // 2), deadline=t0 + secs)
        s = Searcher(weights, budget)
        try:
            if t.winner() is not None or not legal_actions(t, 0, root=False):
                from .evaluate import evaluate
                v = evaluate(t, weights)
            else:
                v = s.solve(t, depth)
        except BudgetExceeded:
            from .evaluate import evaluate
            v = evaluate(t, weights)
        used += budget.used
        vals.append(v)
    ordered_pairs = list(zip(legal_idx, vals))
    pick = pick_by_goodness(vals, profile.goodness, rng) if profile.goodness < 1.0 - 1e-9 else _argmax_random(vals, rng)
    chosen = legal_idx[pick]
    user = vacated if vacated is not None else handles[(0, st.sides[0].act)]
    # engine wants one SwitchAction per vacated slot; singles only has one
    d = Decision("replacement", st.sides[0].mons[chosen].name,
                 [(st.sides[0].mons[i].name, v) for i, v in ordered_pairs], depth, max(vals), used,
                 time.perf_counter() - t0)
    mem.last_report = {"decision": d}
    return [SwitchAction(user=user, replacement=handles[(0, chosen)])], d


def _argmax_random(vals, rng) -> int:
    best = max(vals)
    return rng.choice([i for i, v in enumerate(vals) if v >= best - 1e-9])


# --- public API (drop-in for the old ai module) -----------------------------------------------------------------------
def _profile_for(engine, profile: AIProfile | None) -> AIProfile:
    return profile or getattr(engine, "ai_profile", None) or DEFAULT_PROFILE


def choose_next_actions(engine, side, opp_side, profile: AIProfile | None = None) -> list[BattleAction]:
    prof = _profile_for(engine, profile)
    if not _is_singles(side, opp_side):
        return legacy.choose_next_actions(engine, side, opp_side)
    try:
        if engine.is_awaiting_replacement(side):
            acts, _ = decide_replacement(engine, side, opp_side, prof)
            return list(acts)
        action, _ = decide(engine, side, opp_side, prof)
        return [action]
    except Exception:
        log.exception("boss AI search failed; falling back to the heuristic AI")
        return legacy.choose_next_actions(engine, side, opp_side)


def choose_actions(engine, side, opp_side, profile: AIProfile | None = None) -> list[BattleAction]:
    if not _is_singles(side, opp_side):
        return legacy.choose_actions(engine, side, opp_side)
    return [decide(engine, side, opp_side, _profile_for(engine, profile))[0]]


def choose_replacements(engine, side, opp_side, profile: AIProfile | None = None) -> list[SwitchAction]:
    if not _is_singles(side, opp_side):
        return legacy.choose_replacements(engine, side, opp_side)
    return decide_replacement(engine, side, opp_side, _profile_for(engine, profile))[0]
