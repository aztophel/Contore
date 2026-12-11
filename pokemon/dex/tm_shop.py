from __future__ import annotations

from collections.abc import Callable, Iterable

from pokemon.battle.move_spec import MoveCategory, MoveSpec, MoveTarget, _self_boost_moves
from pokemon.dex.learnsets_repo import Learnset

TM_EXCLUDED_MOVES: frozenset[str] = frozenset({
    "assist", "belch", "bestow", "bounce", "chatter", "circle-throw",
    "copycat", "counter", "covet", "destiny-bond", "detect", "dig",
    "dive", "dragon-tail", "endure", "feint", "fly", "focus-punch",
    "follow-me", "helping-hand", "hold-hands", "mat-block", "me-first",
    "metronome", "mimic", "mirror-coat", "mirror-move", "nature-power",
    "phantom-force", "protect", "rage-powder", "roar", "shadow-force",
    "sketch", "sky-drop", "sleep-talk", "snatch", "spiky-shield",
    "spotlight", "struggle", "teleport", "thief", "transform",
    "whirlwind", "wide-guard", "hyperspace-fury"
})


def compute_tm_shop_moves(learnsets: Iterable[Learnset], has_spec: Callable[[str], bool]) -> list[str]:
    pool: set[str] = set()
    for ls in learnsets:
        pool.update(ls.tm_moves)
        pool.update(ls.tutor_moves)
    pool -= TM_EXCLUDED_MOVES
    return sorted(m for m in pool if has_spec(m))


_OWN_SIDE_TARGETS = frozenset({
    MoveTarget.USER, MoveTarget.USERS_FIELD, MoveTarget.USER_AND_ALLIES, MoveTarget.USER_OR_ALLY,
    MoveTarget.ENTIRE_FIELD, MoveTarget.ALL_POKEMON,
})


def stat_change_value(spec: MoveSpec) -> int:
    value = 0
    for sc in spec.stat_changes:
        if spec.category == MoveCategory.STATUS:
            on_user = spec.target in _OWN_SIDE_TARGETS
        else:
            on_user = spec.slug in _self_boost_moves() or sc.change > 0
        value += abs(sc.change) if (sc.change > 0) == on_user else -abs(sc.change)
    return value


def tm_price(spec: MoveSpec) -> int:
    if spec.category == MoveCategory.STATUS:
        base = 2000
        if spec.stat_changes:
            base += 400 * stat_change_value(spec)
        if spec.ailment and not spec.ailment_chance:
            base += 1200
        elif spec.ailment:
            base += spec.ailment_chance * 8
        if spec.healing:
            base += spec.healing * 15
        return max(500, int(base))

    power = spec.base_power or 60
    n_hits = (spec.min_hits + spec.max_hits) / 2
    effective_power = 400 if spec.is_ohko else power * n_hits

    acc_mult = 1.0 if spec.always_hits or spec.accuracy is None else max(0.5, spec.accuracy / 100)

    base = 900 + effective_power * 22 * acc_mult
    if spec.priority > 0:
        base *= 1.0 + 0.15 * spec.priority
    if spec.ailment_chance:
        base += spec.ailment_chance * 6
    if spec.flinch_chance:
        base += spec.flinch_chance * 5
    if spec.stat_changes:
        chance = 100 if spec.slug in _self_boost_moves() else spec.stat_chance
        base += 150 * stat_change_value(spec) * chance / 100
    if spec.drain > 0:
        base *= 1.15
    if spec.drain < 0:
        base *= 0.9
    if spec.crit_rate_stage:
        base *= 1.1
    return max(800, int(base))
