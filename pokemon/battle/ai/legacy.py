from __future__ import annotations

import random

from pokemon.battle.battler import Battler
from pokemon.battle.engine import BattleEngine
from pokemon.battle.field import Side
from pokemon.battle.move_spec import MoveCategory, MoveTarget
from pokemon.battle.types import type_effectiveness
from pokemon.ui.actions import BattleAction, MoveAction, SwitchAction

KO_BONUS = 50.0
STATUS_VALUE = 35.0
SETUP_VALUE = 25.0
SWITCH_THRESHOLD = 8.0
AVERAGE_ROLL = 0.925


def _living(battlers) -> list[Battler]:
    return [b for b in battlers if b is not None and not b.fainted]


def expected_damage(engine: BattleEngine, user: Battler, foe: Battler, slug: str) -> float:
    spec = engine.moves.spec(slug)
    if spec.category is MoveCategory.STATUS or not spec.base_power:
        return 0.0
    effectiveness = type_effectiveness(spec.type_name, foe.effective_types(foe.identity.types), ruleset=engine.ruleset)
    if effectiveness == 0:
        return 0.0
    if spec.is_ohko:
        return foe.vitals.hp * 0.3
    attack, defense = ("atk", "def") if spec.category is MoveCategory.PHYSICAL else ("spa", "spd")
    level = user.identity.level
    base = ((2 * level / 5 + 2) * spec.base_power * user.stat(attack) / max(1, foe.stat(defense))) / 50 + 2
    stab = 1.5 if spec.type_name in user.effective_types(user.identity.types) else 1.0
    hits = ((spec.min_hits or 1) + (spec.max_hits or 1)) / 2
    accuracy = 1.0 if spec.accuracy is None or spec.always_hits else spec.accuracy / 100
    return base * stab * effectiveness * AVERAGE_ROLL * hits * accuracy


def move_score(engine: BattleEngine, user: Battler, foe: Battler | None, slug: str) -> float:
    spec = engine.moves.spec(slug)
    if spec.category is not MoveCategory.STATUS:
        if foe is None:
            return spec.base_power or 0.0
        damage = expected_damage(engine, user, foe, slug)
        if damage <= 0:
            return 0.0
        score = min(damage, foe.vitals.hp) / foe.vitals.max_hp * 100
        if damage >= foe.vitals.hp:
            score += KO_BONUS + 10 * max(spec.priority, 0)
        return score
    hp_fraction = user.vitals.hp / user.vitals.max_hp
    if spec.healing and hp_fraction < 0.5:
        return 120 * (1 - hp_fraction)
    if spec.ailment and foe is not None and foe.vitals.status is None:
        return STATUS_VALUE * (spec.ailment_chance or 100) / 100
    if spec.target is MoveTarget.USER and any(c.change > 0 and user.stages.get(c.stat, 0) < 2 for c in spec.stat_changes):
        return SETUP_VALUE
    return 5.0


def _pick(scored: list[tuple[float, object]]) -> object:
    top = max(score for score, _ in scored)
    return random.choice([item for score, item in scored if score >= top * 0.9])


def replacement_score(engine: BattleEngine, candidate: Battler, foe: Battler | None) -> float:
    if foe is None:
        return float(candidate.vitals.hp)
    offense = max((expected_damage(engine, candidate, foe, s.move_slug) for s in candidate.moves.slots if s.pp > 0), default=0.0)
    offense = min(offense, foe.vitals.hp) / foe.vitals.max_hp * 100
    incoming = max((type_effectiveness(t, candidate.effective_types(candidate.identity.types), ruleset=engine.ruleset)
                    for t in foe.identity.types), default=1.0)
    hp_fraction = candidate.vitals.hp / candidate.vitals.max_hp
    return offense / max(incoming, 0.25) * (0.5 + 0.5 * hp_fraction)


def _choose_move_action(engine: BattleEngine, active: Battler, foes: list[Battler], opp_side: Side) -> BattleAction:
    legal = engine.legal_moves(active)
    usable = [m for m in legal if not m.disabled] or list(legal)
    if not usable:
        raise ValueError("engine.legal_moves() returned nothing at all, not even Struggle")
    candidates = []
    for m in usable:
        for foe in (foes or [None]):
            candidates.append((move_score(engine, active, foe, m.slug), (m, foe)))
    best_score = max(score for score, _ in candidates)
    if best_score < SWITCH_THRESHOLD:
        bench = engine.legal_switches(active.side, active)
        foe = foes[0] if foes else None
        if bench:
            replacement = max(bench, key=lambda c: replacement_score(engine, c, foe))
            if replacement_score(engine, replacement, foe) >= 2 * SWITCH_THRESHOLD:
                return SwitchAction(user=active, replacement=replacement)
    move, foe = _pick(candidates)
    spec = engine.moves.spec(move.slug)
    pick_foe = foe is not None and len(foes) > 1 and spec.target is MoveTarget.SELECTED_POKEMON
    return MoveAction(user=active, move_slug=move.slug, targets=(foe,) if pick_foe else ())


def choose_actions(engine: BattleEngine, side: Side, opp_side: Side) -> list[BattleAction]:
    actives = _living(side.active)
    if not actives:
        raise ValueError("choose_actions called for a side with no living active battler"
                         " (use choose_next_actions, which handles pending replacements)")
    foes = _living(opp_side.active)
    return [_choose_move_action(engine, active, foes, opp_side) for active in actives]


def choose_revival(engine: BattleEngine, side: Side) -> list[SwitchAction]:
    options = engine.legal_switches(side)
    if not options:
        raise ValueError("choose_revival called but nothing can be revived")
    slot = next(iter(engine._awaiting_replacement.get(id(side)) or []))
    best = max(options, key=lambda c: (sum(c.identity.base_stats.values()), c.identity.level))
    return [SwitchAction(user=side.active[slot], replacement=best)]


def choose_replacements(engine: BattleEngine, side: Side, opp_side: Side) -> list[SwitchAction]:
    if engine.is_awaiting_revival(side):
        return choose_revival(engine, side)
    options = list(engine.legal_switches(side))
    if not options:
        raise ValueError("choose_replacements called but no legal replacement exists")
    foes = _living(opp_side.active)
    foe = foes[0] if foes else None
    actions = []
    for slot in list(engine._awaiting_replacement.get(id(side)) or []):
        if not options:
            break
        best = max(options, key=lambda c: replacement_score(engine, c, foe))
        options.remove(best)
        vacated = side.active[slot] if slot < len(side.active) and side.active[slot] is not None else best
        actions.append(SwitchAction(user=vacated, replacement=best))
    return actions


def choose_next_actions(engine: BattleEngine, side: Side, opp_side: Side) -> list[BattleAction]:
    if engine.is_awaiting_replacement(side):
        return choose_replacements(engine, side, opp_side)
    return choose_actions(engine, side, opp_side)
