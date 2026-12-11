from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field

from pokemon.battle import ai as new_ai
from pokemon.battle.ai import legacy
from pokemon.ui.actions import MoveAction, SwitchAction

from .world import build_engine

MAX_TURNS = 250


def ctrl_new(profile=None):
    def run(eng, side, opp):
        return new_ai.choose_next_actions(eng, side, opp, profile)
    run.name = f"new[{profile.describe() if profile else 'default'}]"
    return run


def ctrl_legacy(eng, side, opp):
    return legacy.choose_next_actions(eng, side, opp)


ctrl_legacy.name = "legacy"


def _legal_slugs(eng, b):
    legal = eng.legal_moves(b)
    return [m.slug for m in legal if not m.disabled] or [m.slug for m in legal]


def ctrl_random(rng: random.Random):
    def run(eng, side, opp):
        if eng.is_awaiting_replacement(side):
            return legacy.choose_replacements(eng, side, opp)
        b = next(x for x in side.active if x is not None and not x.fainted)
        bench = eng.legal_switches(side)
        if bench and rng.random() < 0.2:
            return [SwitchAction(user=b, replacement=rng.choice(bench))]
        return [MoveAction(user=b, move_slug=rng.choice(_legal_slugs(eng, b)))]
    run.name = "random"
    return run


def ctrl_maxdmg(eng, side, opp):
    """Always the highest expected-damage move; never switches voluntarily."""
    if eng.is_awaiting_replacement(side):
        return legacy.choose_replacements(eng, side, opp)
    b = next(x for x in side.active if x is not None and not x.fainted)
    foes = [x for x in opp.active if x is not None and not x.fainted]
    legal = {m.slug for m in eng.legal_moves(b) if not m.disabled} or {m.slug for m in eng.legal_moves(b)}
    best = max(legal, key=lambda s: legacy.expected_damage(eng, b, foes[0], s) if foes else 0)
    return [MoveAction(user=b, move_slug=best)]


ctrl_maxdmg.name = "maxdmg"


@dataclass
class Result:
    winner: str                    # "a" | "b" | "draw"
    turns: int
    left_a: int
    left_b: int
    log: list[str] = field(default_factory=list)


async def _settle(eng, a, b, ctrl_a, ctrl_b) -> None:
    for _ in range(10):
        if eng.is_over or not eng._awaiting_replacement:
            return
        for side, opp, ctrl in ((a, b, ctrl_a), (b, a, ctrl_b)):
            if eng.is_awaiting_replacement(side) and not eng.has_pending(side):
                for act in ctrl(eng, side, opp):
                    await eng.submit_action(side, act)
        if not eng.ready_to_resolve:
            return
        await eng.resolve_turn()


async def play(team_a, team_b, ctrl_a, ctrl_b, *, seed: int = 0, max_turns: int = MAX_TURNS, keep_log=False) -> Result:
    random.seed(seed)
    eng, a, b = build_engine(team_a, team_b)
    await eng.start()
    log: list[str] = []
    turns = 0
    while not eng.is_over and turns < max_turns:
        for side, opp, ctrl in ((a, b, ctrl_a), (b, a, ctrl_b)):
            if side.has_any_left() and not eng.has_pending(side):
                for act in ctrl(eng, side, opp):
                    await eng.submit_action(side, act)
        if not eng.ready_to_resolve:
            break
        await eng.resolve_turn()
        if keep_log:
            log.extend(eng.log[eng.log_start:])
        await _settle(eng, a, b, ctrl_a, ctrl_b)
        turns += 1
    w = eng.winner
    winner = "a" if w is a else "b" if w is b else "draw"
    la = sum(1 for m in a.roster if not m.fainted)
    lb = sum(1 for m in b.roster if not m.fainted)
    if winner == "draw" and la != lb:
        winner = "a" if la > lb else "b"
    return Result(winner, turns, la, lb, log)


def run(team_a, team_b, ctrl_a, ctrl_b, **kw) -> Result:
    return asyncio.run(play(team_a, team_b, ctrl_a, ctrl_b, **kw))
