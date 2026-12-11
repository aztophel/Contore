"""Depth-limited expectiminimax for simultaneous-move turns.

Every turn both players commit to an action at the same time, so each search node is a zero-sum *matrix game*: rows are
my actions, columns the opponent's, cells the value of the position after the turn (recursively searched).  Solving
the matrix game (an exact LP) gives the game value and an equilibrium mix, which is how the AI accounts for what the
opponent might do - attack, switch, set up, protect - instead of assuming one fixed reply.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .calc import calc_damage, hit_chance, immune_to
from .evaluate import Weights, best_frac, evaluate, matchup
from .model import (KIND_AILMENT, KIND_ATTACK, KIND_BELLY, KIND_CURSE, KIND_DEBUFF, KIND_DEFOG, KIND_ENCORE,
                    KIND_HAZARD, KIND_HAZE, KIND_HEAL, KIND_OTHER, KIND_PAINSPLIT, KIND_PHAZE, KIND_PROTECT,
                    KIND_REST, KIND_ROOST, KIND_SCREEN, KIND_SEED, KIND_SELFKO, KIND_SETUP, KIND_SUB, KIND_TAILWIND,
                    KIND_TAUNT, KIND_TRICK, KIND_TRICKROOM, KIND_WEATHER, KIND_WISH, HAZARD_MOVES, SCREEN_MOVES,
                    WEATHER_MOVES, STAT, State)
from .sim import can_status, step


class BudgetExceeded(Exception):
    pass


@dataclass
class Budget:
    nodes: int
    deadline: float
    used: int = 0

    def tick(self) -> None:
        self.used += 1
        if self.used > self.nodes or (self.used & 63 == 0 and time.perf_counter() > self.deadline):
            raise BudgetExceeded


# --- zero-sum matrix game ------------------------------------------------------------------------------------
def solve_game(M: list[list[float]]) -> tuple[float, list[float], list[float]]:
    """Row player maximises.  Returns (value, row_mix, col_mix).  Exact (simplex) for the sizes used here."""
    m, n = len(M), len(M[0])
    if m == 1:
        j = min(range(n), key=lambda c: M[0][c])
        return M[0][j], [1.0], [1.0 if c == j else 0.0 for c in range(n)]
    if n == 1:
        i = max(range(m), key=lambda r: M[r][0])
        return M[i][0], [1.0 if r == i else 0.0 for r in range(m)], [1.0]
    # pure saddle point
    row_min = [min(r) for r in M]
    maximin = max(row_min)
    col_max = [max(M[i][j] for i in range(m)) for j in range(n)]
    minimax = min(col_max)
    if maximin >= minimax - 1e-12:
        i = row_min.index(maximin)
        j = col_max.index(minimax)
        return maximin, [1.0 if r == i else 0.0 for r in range(m)], [1.0 if c == j else 0.0 for c in range(n)]
    # remove strictly dominated rows / columns, then LP
    rows = list(range(m))
    cols = list(range(n))
    changed = True
    while changed and len(rows) > 1 and len(cols) > 1:
        changed = False
        for r in rows[:]:
            if len(rows) > 1 and any(r2 != r and all(M[r2][c] > M[r][c] + 1e-12 for c in cols) for r2 in rows):
                rows.remove(r)
                changed = True
        for c in cols[:]:
            if len(cols) > 1 and any(c2 != c and all(M[r][c2] < M[r][c] - 1e-12 for r in rows) for c2 in cols):
                cols.remove(c)
                changed = True
    sub = [[M[r][c] for c in cols] for r in rows]
    v, p, q = _simplex_game(sub)
    P = [0.0] * m
    Q = [0.0] * n
    for k, r in enumerate(rows):
        P[r] = p[k]
    for k, c in enumerate(cols):
        Q[c] = q[k]
    return v, P, Q


def _simplex_game(A0: list[list[float]]) -> tuple[float, list[float], list[float]]:
    m, n = len(A0), len(A0[0])
    shift = 1.0 - min(min(r) for r in A0)
    A = [[x + shift for x in r] for r in A0]
    # maximise sum(y) s.t. A y <= 1, y >= 0   (tableau: m rows, n + m columns + rhs)
    width = n + m + 1
    T = [A[i] + [1.0 if k == i else 0.0 for k in range(m)] + [1.0] for i in range(m)]
    obj = [-1.0] * n + [0.0] * m + [0.0]
    basis = [n + i for i in range(m)]
    for _ in range(200):
        col = -1
        for j in range(n + m):          # Bland's rule: first improving column
            if obj[j] < -1e-10:
                col = j
                break
        if col < 0:
            break
        row, best = -1, 1e18
        for i in range(m):
            a = T[i][col]
            if a > 1e-12:
                ratio = T[i][-1] / a
                if ratio < best - 1e-12 or (abs(ratio - best) <= 1e-12 and basis[i] < basis[row]):
                    best, row = ratio, i
        if row < 0:
            break
        piv = T[row][col]
        T[row] = [x / piv for x in T[row]]
        for i in range(m):
            if i != row and abs(T[i][col]) > 1e-15:
                f = T[i][col]
                Ti, Tr = T[i], T[row]
                T[i] = [Ti[k] - f * Tr[k] for k in range(width)]
        f = obj[col]
        obj = [obj[k] - f * T[row][k] for k in range(width)]
        basis[row] = col
    total = obj[-1]
    if total <= 1e-12:
        return A0[0][0], [1.0 / m] * m, [1.0 / n] * n
    v = 1.0 / total
    y = [0.0] * n
    for i, b in enumerate(basis):
        if b < n:
            y[b] = T[i][-1]
    q = [max(0.0, yy * v) for yy in y]
    p = [max(0.0, obj[n + i] * v) for i in range(m)]
    sp, sq = sum(p), sum(q)
    p = [x / sp for x in p] if sp > 0 else [1.0 / m] * m
    q = [x / sq for x in q] if sq > 0 else [1.0 / n] * n
    return v - shift, p, q


# --- action generation ----------------------------------------------------------------------------------------
def _relevant(s: State, si: int, m, mv) -> bool:
    """Is this non-attacking move worth considering at all right now?"""
    k = mv.kind
    side = s.sides[si]
    fside = s.sides[1 - si]
    foe = fside.active
    if k == KIND_SETUP:
        return m.hp * 3 > m.maxhp and any(d > 0 and m.boosts[i] < 6 for i, d in mv.boosts)
    if k in (KIND_HEAL, KIND_ROOST):
        return m.hp <= m.maxhp * 0.88
    if k == KIND_HAZARD:
        attr = HAZARD_MOVES[mv.slug]
        cap = {"rocks": 1, "spikes": 3, "tspikes": 2, "web": 1}[attr]
        return getattr(fside, attr) < cap and fside.alive() - 1 > 0
    if k == KIND_SCREEN:
        attr = SCREEN_MOVES[mv.slug]
        return getattr(side, attr) == 0 and (attr != "veil" or s.weather == "hail")
    if k == KIND_WEATHER:
        return s.weather != WEATHER_MOVES[mv.slug]
    if k == KIND_TAILWIND:
        return side.tailwind == 0
    if k == KIND_TRICKROOM:
        return True
    if k == KIND_AILMENT:
        if foe.hp <= 0 or foe.sub > 0 or foe.protecting:
            return False
        if mv.ailment == "confusion":
            return foe.conf == 0
        return foe.status is None and not immune_to(s, m, foe, mv) and can_status(s, 1 - si, m, foe, mv.ailment)
    if k == KIND_SEED:
        return not foe.seed and "Grass" not in foe.types and foe.sub == 0
    if k == KIND_TAUNT:
        return foe.taunt == 0 and any(x.cat == STAT for x in foe.moves)
    if k == KIND_PROTECT:
        return m.protect < 2
    if k == KIND_SUB:
        return m.sub == 0 and m.hp > m.maxhp * 0.3
    if k == KIND_PHAZE:
        return bool(fside.alive_bench()) and (any(b > 0 for b in foe.boosts) or fside.rocks or fside.spikes)
    if k == KIND_HAZE:
        return any(b != 0 for b in foe.boosts) or any(b < 0 for b in m.boosts)
    if k == KIND_DEFOG:
        return bool(side.rocks or side.spikes or side.tspikes or side.web or fside.reflect or fside.lscreen or fside.veil)
    if k == KIND_WISH:
        return side.wish == 0
    if k == KIND_REST:
        return m.hp <= m.maxhp * 0.6 and m.status != "sleep"
    if k == KIND_PAINSPLIT:
        return foe.hp > m.hp * 1.4
    if k == KIND_DEBUFF:
        return foe.sub == 0 and any(foe.boosts[i] > -4 for i, d in mv.boosts if d < 0)
    if k == KIND_BELLY:
        return m.hp * 2 > m.maxhp and m.boosts[0] < 6
    if k == KIND_ENCORE:
        return mv.slug == "encore" and bool(foe.last) and foe.encore is None
    if k == KIND_TRICK:
        return bool(m.item) and m.item in ("Choice Scarf", "Choice Band", "Choice Specs", "Toxic Orb", "Flame Orb", "Iron Ball")
    if k == KIND_CURSE:
        return "Ghost" not in m.types and m.boosts[0] < 6
    if k == KIND_SELFKO:
        return False
    return False


def _useless(s: State, si: int, m, mv) -> bool:
    """Status moves that are guaranteed (or almost guaranteed) to do nothing right now."""
    k = mv.kind
    side = s.sides[si]
    fside = s.sides[1 - si]
    foe = fside.active
    if k in (KIND_HEAL, KIND_ROOST, KIND_REST):
        return m.hp >= m.maxhp or (k == KIND_REST and m.status == "sleep")
    if k == KIND_SUB:
        return m.sub > 0 or m.hp * 4 <= m.maxhp
    if k == KIND_PROTECT:
        return m.protect >= 1 or foe.hp <= 0
    if k == KIND_HAZARD:
        attr = HAZARD_MOVES[mv.slug]
        cap = {"rocks": 1, "spikes": 3, "tspikes": 2, "web": 1}[attr]
        return getattr(fside, attr) >= cap
    if k == KIND_SETUP:
        return not any(d > 0 and m.boosts[i] < 6 for i, d in mv.boosts)
    if k == KIND_SCREEN:
        return getattr(side, SCREEN_MOVES[mv.slug]) > 0
    if k == KIND_WEATHER:
        return s.weather == WEATHER_MOVES[mv.slug]
    if k == KIND_TAILWIND:
        return side.tailwind > 0
    if k == KIND_SEED:
        return foe.seed or "Grass" in foe.types
    if k == KIND_TAUNT:
        return foe.taunt > 0
    if k == KIND_WISH:
        return side.wish > 0
    if k == KIND_PHAZE:
        return not fside.alive_bench()
    if k == KIND_AILMENT:
        if mv.ailment == "confusion":
            return foe.conf > 0
        return foe.status is not None or immune_to(s, m, foe, mv) or not can_status(s, 1 - si, m, foe, mv.ailment)
    return False


def legal_actions(s: State, si: int, *, root: bool) -> list[tuple[int, int]]:
    side = s.sides[si]
    m = side.active
    if m.hp <= 0:
        return []
    if m.recharge:
        return [(2, 0)]
    acts: list[tuple[int, int]] = []
    useless: list[tuple[int, int]] = []
    for i, mv in enumerate(m.moves):
        if m.pp[i] <= 0:
            continue
        if root and si == 0 and m.disabled[i]:
            continue
        if m.lock and mv.slug != m.lock and any(x.slug == m.lock and m.pp[k] > 0 for k, x in enumerate(m.moves)):
            continue
        if m.encore and mv.slug != m.encore and any(x.slug == m.encore for x in m.moves):
            continue
        if mv.cat == STAT and (m.taunt > 0 or m.no_status_moves):
            continue
        if mv.slug in ("fake-out", "first-impression") and not m.first_turn:
            continue
        if mv.cat == STAT and _useless(s, si, m, mv):
            useless.append((0, i))
            continue
        acts.append((0, i))
    can = side.can_switch if root else (not m.trapped)
    if can:
        for i in side.alive_bench():
            acts.append((1, i))
    if not acts:
        acts = useless[:1] or [(0, -1)]      # nothing sensible: fall back to a do-nothing move (or Struggle)
    return acts


def action_score(s: State, si: int, act: tuple[int, int]) -> float:
    """Cheap ranking used only to decide which actions survive pruning below the root."""
    side = s.sides[si]
    m = side.active
    foe = s.sides[1 - si].active
    if act[0] == 1:
        return 0.35 + 0.28 * matchup(s, si, act[1])
    if act[0] == 2 or act[1] < 0:
        return 0.0
    mv = m.moves[act[1]]
    if mv.kind == KIND_ATTACK:
        dmax, _, cp = calc_damage(s, si, m, foe, mv)
        if dmax <= 0 or foe.hp <= 0:
            return 0.0
        d = dmax * 0.925 * hit_chance(s, m, foe, mv)
        f = min(1.0, d / max(1, foe.hp))
        sc = 0.2 + f
        if f >= 1.0:
            sc += 0.6 + 0.2 * max(0, mv.prio)
        if mv.pivot:
            sc += 0.15
        return sc
    if not _relevant(s, si, m, mv):
        return -1.0
    base = {KIND_SETUP: 0.75, KIND_HAZARD: 0.7, KIND_AILMENT: 0.7, KIND_HEAL: 0.9 * (1 - m.hp / m.maxhp) + 0.3,
            KIND_ROOST: 0.9 * (1 - m.hp / m.maxhp) + 0.3, KIND_PROTECT: 0.35, KIND_SCREEN: 0.6, KIND_WEATHER: 0.5,
            KIND_REST: 0.7, KIND_SEED: 0.5, KIND_TAUNT: 0.4, KIND_SUB: 0.5, KIND_WISH: 0.5}.get(mv.kind, 0.35)
    return base


def pruned_actions(s: State, si: int, limit: int) -> list[tuple[int, int]]:
    acts = legal_actions(s, si, root=False)
    if len(acts) <= 1:
        return acts
    keep = []
    for a in acts:
        if a[0] == 0 and a[1] >= 0:
            mv = s.sides[si].active.moves[a[1]]
            if mv.kind != KIND_ATTACK and not _relevant(s, si, s.sides[si].active, mv):
                continue
        keep.append(a)
    if not keep:
        keep = acts[:1]
    if len(keep) <= limit:
        return keep
    scored = sorted(keep, key=lambda a: -action_score(s, si, a))
    top = scored[:limit]
    if not any(a[0] == 1 for a in top):
        sw = [a for a in scored if a[0] == 1]
        if sw:
            top[-1] = sw[0]
    return top


# --- search ------------------------------------------------------------------------------------------------------
LIMITS = {1: 4, 2: 3, 3: 3}


class Searcher:
    def __init__(self, weights: Weights, budget: Budget, switch_bias: float = 0.0):
        self.w = weights
        self.budget = budget
        self.switch_bias = switch_bias

    def value_after(self, s: State, acts: tuple, depth: int) -> float:
        """Expected value of the position after simulating one turn with ``acts`` then searching ``depth`` more."""
        self.budget.tick()
        outs = step(s, acts)
        total = 0.0
        for p, st in outs:
            if depth <= 0 or st.winner() is not None:
                total += p * evaluate(st, self.w)
            else:
                total += p * self.solve(st, depth)
        return total

    def solve(self, s: State, depth: int) -> float:
        """Game value of ``s`` with ``depth`` turns of further lookahead (depth >= 1)."""
        lim = LIMITS.get(depth, 3)
        A = pruned_actions(s, 0, lim)
        B = pruned_actions(s, 1, lim)
        if not A or not B:
            return evaluate(s, self.w)
        if len(A) == 1 and len(B) == 1:
            return self.value_after(s, (A[0], B[0]), depth - 1)
        M = [[self.value_after(s, (a, b), depth - 1) for b in B] for a in A]
        v, _, _ = solve_game(M)
        return v

    def root_matrix(self, s: State, A: list, B: list, depth: int) -> list[list[float]]:
        return [[self.value_after(s, (a, b), depth - 1) for b in B] for a in A]
