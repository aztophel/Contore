from __future__ import annotations

from random import randint

from pokemon.dex.species import Species, get_default_repository as get_species_repo

STATUS_CATCH_BONUS: dict[str, float] = {
    "sleep": 2.5, "freeze": 2.5,
    "paralysis": 1.5, "poison": 1.5, "bad_poison": 1.5, "burn": 1.5
}
STATUS_CATCH_BONUS_GEN34: dict[str, float] = { **STATUS_CATCH_BONUS, "sleep": 2.0, "freeze": 2.0 }


def status_bonus(generation: int) -> dict[str, float]:
    return STATUS_CATCH_BONUS_GEN34 if generation <= 4 else STATUS_CATCH_BONUS


def shake_exponent(generation: int) -> float:
    return 0.25 if generation <= 4 else 0.1875


def has_critical_capture(generation: int) -> bool:
    return generation >= 5

WATER_HABITATS: frozenset[str] = frozenset({ "ocean", "swamp" })
MOON_STONE_SPECIES_IDS: frozenset[int] = frozenset({30, 33, 35, 37, 44, 102, 120})


def catch_value(
    *, catch_rate: int, ball_mult: float, current_hp: int, max_hp: int,
    status: str | None, heavy_bonus: float = 0.0, generation: int = 9
) -> float:
    effective_catch_rate = max(1.0, catch_rate + heavy_bonus)
    hp_mod = (3 * max_hp - 2 * current_hp) / (3 * max_hp) if max_hp else 1.0
    status_mult = status_bonus(generation).get(status, 1.0)
    return effective_catch_rate * ball_mult * hp_mod * status_mult


def level_gap_penalty(my_level: int, wild_level: int) -> float:
    threshold = my_level * 1.10 + 5
    if wild_level <= threshold:
        return 1.0
    overage = wild_level - threshold
    return 1.0 / (1.0 + (overage ** 2) / 90.0)


def critical_capture_multiplier(dex_registered: int) -> float:
    if dex_registered <= 30:
        return 0
    if dex_registered <= 150:
        return 0.5
    if dex_registered <= 300:
        return 1
    if dex_registered <= 450:
        return 1.5
    if dex_registered <= 600:
        return 2
    return 2.5


def critical_capture_odds(a: float, dex_registered: int, generation: int = 9) -> int:
    mult = critical_capture_multiplier(dex_registered) if has_critical_capture(generation) else 0
    return 0 if mult == 0 else min(255, int(a * mult / 6))


def _shake_b(a: float, generation: int) -> float:
    a = max(0.0001, min(255.0, a))
    return 65535.0 * (a / 255.0) ** shake_exponent(generation)


def _shake_threshold(a: float, generation: int = 9) -> int:
    return max(0, min(65535, int(_shake_b(a, generation))))


def exact_shake_probability(a: float, generation: int = 9) -> float:
    if a >= 255:
        return 1.0
    return min(1.0, max(0.0, _shake_b(a, generation) / 65536.0))


def exact_catch_probability(a: float, generation: int = 9) -> float:
    return exact_shake_probability(a, generation) ** 4


def catch_check(a: float, generation: int = 9) -> tuple[bool, int]:
    if a >= 255:
        return True, 4
    b = _shake_threshold(a, generation)
    shakes = 0
    for _ in range(4):
        if randint(0, 65535) < b:
            shakes += 1
        else:
            break
    return shakes >= 4, shakes


def catch_check_critical(a: float, generation: int = 9) -> tuple[bool, int]:
    if a >= 255:
        return True, 1
    b = _shake_threshold(a, generation)
    return (randint(0, 65535) < b), 1


def heavy_ball_bonus(species: Species, generation: int = 9) -> float:
    weight_kg = species.weight_kg
    if generation <= 4:
        for limit, bonus in ((409.6, 40.0), (307.2, 30.0), (204.8, 20.0)):
            if weight_kg >= limit:
                return bonus
        return -20.0
    if weight_kg >= 300:
        return 30.0
    if weight_kg >= 200:
        return 20.0
    if weight_kg >= 100:
        return 10.0
    if weight_kg < 10:
        return -20.0
    return 0.0


_GEN1_BALLS: dict[str, tuple[int, int]] = {
    "Poké Ball": (255, 12), "Great Ball": (200, 8), "Ultra Ball": (150, 12), "Safari Ball": (150, 12)
}


def _gen1_status_value(status: str | None) -> int:
    return 25 if status in ("sleep", "freeze") else 12 if status in ("paralysis", "poison", "bad_poison", "burn") else 0


def gen1_catch_data(catch_rate: int, ball: str, status: str | None, hp: int, max_hp: int) -> dict:
    rand_range, divisor = _GEN1_BALLS.get(ball, _GEN1_BALLS["Poké Ball"])
    s = _gen1_status_value(status)
    w = min(255, (max_hp * 255 // divisor) // max(1, hp // 4))
    outright = min(s, rand_range + 1)
    passing = max(0, min(catch_rate, rand_range - s) + 1) if s <= rand_range else 0
    prob = (outright + passing * (w + 1) / 256.0) / (rand_range + 1)
    z = catch_rate * 100 // rand_range
    y = z * w // 255 + (5 if status in ("sleep", "freeze") else 10 if s else 0)
    return {
        "range": rand_range, "status": s, "catch_rate": catch_rate, "w": w, "prob": min(1.0, prob),
        "shakes_on_fail": 0 if y < 10 else 1 if y < 30 else 2 if y < 70 else 3
    }


def gen1_catch_roll(data: dict) -> tuple[bool, int]:
    rand1 = randint(0, data["range"]) - data["status"]
    if rand1 < 0:
        return True, 4
    if rand1 > data["catch_rate"]:
        return False, data["shakes_on_fail"]
    if randint(0, 255) <= data["w"]:
        return True, 4
    return False, data["shakes_on_fail"]


def exact_catch_result(
    species: Species,
    ball: str,
    ball_data: dict,
    *,
    hp_pct: float = 1.0,
    status: str | None = None,
    wild_gender: str = "genderless",
    wild_level: int | None = None,
    turn: int = 1,
    is_night: bool = False,
    habitat: str | None = None,
    dex_seen: set[int] | None = None,
    my_species_id: int | None = None,
    my_level: int | None = None,
    my_gender: str | None = None,
    my_ref_level: int | None = None,
    generation: int = 9,
    wild_hp: int | None = None,
    wild_max_hp: int | None = None
) -> dict:
    species = get_species_repo().for_generation(species.id, generation) or species
    if generation == 1:
        if ball == "Master Ball":
            return { "a": 255.0, "guaranteed": True, "overall_prob": 1.0, "crit_odds_256": 0, "crit_prob": 0.0, "normal_prob": 1.0 }
        max_hp = wild_max_hp or 100
        hp = wild_hp if wild_hp is not None else max(1, round(hp_pct * max_hp))
        data = gen1_catch_data(species.catch_rate, ball, status, hp, max_hp)
        return {
            "a": float(species.catch_rate), "guaranteed": False, "overall_prob": data["prob"], "crit_odds_256": 0,
            "crit_prob": 0.0, "normal_prob": data["prob"], "gen1": data
        }

    dex_seen = dex_seen or set()
    mult = ball_multiplier(
        ball, ball_data, species, wild_level=wild_level or 1, wild_gender=wild_gender, wild_status=status,
        turn=turn, is_night=is_night, habitat=habitat, dex_seen=dex_seen, my_species_id=my_species_id, my_level=my_level,
        my_gender=my_gender, generation=generation
    )
    heavy_bonus = heavy_ball_bonus(species, generation) if ball_data.get("cond") == "heavy" else 0.0

    if mult >= 255:
        return {
            "a": 255.0, "guaranteed": True, "overall_prob": 1.0, "crit_odds_256": 0,
            "crit_prob": 0.0, "normal_prob": 1.0
        }

    hp_mod = (3 - 2 * max(0.0, min(1.0, hp_pct))) / 3.0
    status_mult = status_bonus(generation).get(status, 1.0)
    effective_catch_rate = max(1.0, species.catch_rate + heavy_bonus)
    a = effective_catch_rate * mult * hp_mod * status_mult
    if my_ref_level is not None and wild_level is not None:
        a *= level_gap_penalty(my_ref_level, wild_level)
    a = max(0.0, a)

    crit_odds = critical_capture_odds(a, len(dex_seen), generation)
    p_crit_happens = crit_odds / 256.0
    p_crit_catch = exact_shake_probability(a, generation)
    p_normal_catch = exact_catch_probability(a, generation)
    overall = p_crit_happens * p_crit_catch + (1 - p_crit_happens) * p_normal_catch

    return {
        "a": a, "guaranteed": a >= 255, "overall_prob": min(1.0, overall),
        "crit_odds_256": crit_odds, "crit_prob": p_crit_catch, "normal_prob": p_normal_catch
    }


def ball_multiplier(
    ball: str,
    ball_data: dict,
    species: Species,
    *,
    wild_level: int,
    wild_gender: str,
    wild_status: str | None,
    turn: int,
    is_night: bool,
    dex_seen: set[int],
    habitat: str | None = None,
    my_species_id: int | None = None,
    my_level: int | None = None,
    my_gender: str | None = None,
    generation: int = 9
) -> float:
    mult = ball_data.get("base_mult", 1.0)
    cond = ball_data.get("cond")
    if cond in ("water_bug", "caught") and generation <= 6:
        mult = min(mult, 3.0)
    if cond == "first_turn" and generation <= 4:
        mult = min(mult, 4.0)
    if cond is None:
        return mult
    if cond == "fast":
        return mult if species.base_stats.get("speed", 0) >= 100 else 1.0
    if cond == "heavy":
        return 1.0
    if cond == "level" and my_level is not None:
        ratio = my_level / max(1, wild_level)
        if generation <= 4:
            return 8.0 if my_level / 4 > wild_level else 4.0 if my_level / 2 > wild_level else 2.0 if my_level > wild_level else 1.0
        return 8.0 if ratio >= 4 else 4.0 if ratio >= 2 else 2.0 if ratio > 1 else 1.0
    if cond == "same_sp" and my_species_id is not None:
        same_species = my_species_id == species.id
        opposite_gender = (
            my_gender in ("male", "female") and wild_gender in ("male", "female") and my_gender != wild_gender)
        return mult if same_species and opposite_gender else 1.0
    if cond == "water":
        return mult if "Water" in species.types else 1.0
    if cond == "moon_evo":
        return mult if species.id in MOON_STONE_SPECIES_IDS else 1.0
    if cond == "water_bug":
        return mult if any(t in species.types for t in ("Water", "Bug")) else 1.0
    if cond == "weak":
        if generation <= 4:
            return max(1.0, (40 - wild_level) / 10) if wild_level < 40 else 1.0
        return max(1.0, min(4.0, (41 - wild_level) / 10)) if wild_level < 30 else 1.0
    if cond == "caught":
        return mult if species.id in dex_seen else 1.0
    if cond == "turns":
        if generation <= 4:
            return min(4.0, (turn + 9) / 10)
        return min(4.0, 1.0 + (turn - 1) * (1229 / 4096))
    if cond == "night":
        return mult if is_night or habitat == "cave" else 1.0
    if cond == "dive":
        return mult if habitat in WATER_HABITATS else 1.0
    if cond == "first_turn":
        return mult if turn == 1 else 1.0
    if cond == "asleep":
        return mult if wild_status == "sleep" else 1.0
    return mult
