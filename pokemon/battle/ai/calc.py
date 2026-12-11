from __future__ import annotations

from ..types import type_effectiveness
from .model import PHYS, SPEC, STAT, Mon, MoveInfo, State

STAGE_MULT = {-6: 2 / 8, -5: 2 / 7, -4: 2 / 6, -3: 2 / 5, -2: 2 / 4, -1: 2 / 3, 0: 1.0, 1: 3 / 2, 2: 2.0, 3: 5 / 2,
              4: 3.0, 5: 7 / 2, 6: 4.0}
ACC_MULT = {-6: 3 / 9, -5: 3 / 8, -4: 3 / 7, -3: 3 / 6, -2: 3 / 5, -1: 3 / 4, 0: 1.0, 1: 4 / 3, 2: 5 / 3, 3: 2.0,
            4: 7 / 3, 5: 8 / 3, 6: 3.0}

TYPE_ITEMS = {
    "Charcoal": "Fire", "Mystic Water": "Water", "Magnet": "Electric", "Miracle Seed": "Grass",
    "Never-Melt Ice": "Ice", "Black Belt": "Fighting", "Poison Barb": "Poison", "Soft Sand": "Ground",
    "Sharp Beak": "Flying", "Twisted Spoon": "Psychic", "Silver Powder": "Bug", "Hard Stone": "Rock",
    "Spell Tag": "Ghost", "Dragon Fang": "Dragon", "Black Glasses": "Dark", "Metal Coat": "Steel",
    "Silk Scarf": "Normal", "Draco Plate": "Dragon", "Dread Plate": "Dark", "Earth Plate": "Ground",
    "Fist Plate": "Fighting", "Flame Plate": "Fire", "Icicle Plate": "Ice", "Insect Plate": "Bug",
    "Iron Plate": "Steel", "Meadow Plate": "Grass", "Mind Plate": "Psychic", "Pixie Plate": "Fairy",
    "Sky Plate": "Flying", "Splash Plate": "Water", "Spooky Plate": "Ghost", "Stone Plate": "Rock",
    "Toxic Plate": "Poison", "Zap Plate": "Electric", "Fairy Feather": "Fairy"
}
ABSORB_ABILITY = { "Water": ("water-absorb", "storm-drain", "dry-skin"), "Electric": ("volt-absorb", "lightning-rod", "motor-drive"),
                  "Fire": ("flash-fire",), "Grass": ("sap-sipper",), "Ground": ("levitate",) }
NORMALIZERS = { "pixilate": "Fairy", "aerilate": "Flying", "refrigerate": "Ice" }
BOOST_ABILITY_TYPE = { "blaze": "Fire", "torrent": "Water", "overgrow": "Grass", "swarm": "Bug" }
WEATHER_IGNORED_BY = ("cloud-nine", "air-lock")
_EFF_CACHE: dict[tuple, float] = {}


def type_eff(state: State, mtype: str, def_types: tuple) -> float:
    key = (state.gen, mtype, def_types)
    v = _EFF_CACHE.get(key)
    if v is None:
        v = _EFF_CACHE[key] = type_effectiveness(mtype, list(def_types), ruleset=state.ruleset)
    return v


def weather_on(state: State) -> str | None:
    if state.weather is None:
        return None
    for si in (0, 1):
        side = state.sides[si]
        if 0 <= side.act < len(side.mons) and side.mons[side.act].ability in WEATHER_IGNORED_BY and side.mons[side.act].hp > 0:
            return None
    return state.weather


def grounded(state: State, m: Mon) -> bool:
    if state.gravity > 0 or m.item == "Iron Ball":
        return True
    if "Flying" in m.types or m.ability == "levitate" or m.item == "Air Balloon":
        return False
    return True


def eff_speed(state: State, si: int, m: Mon) -> float:
    s = m.stats[4] * STAGE_MULT[m.boosts[4]]
    item = m.item
    if item == "Choice Scarf":
        s *= 1.5
    elif item in ("Iron Ball", "Macho Brace", "Power Anklet", "Power Band", "Power Belt", "Power Bracer", "Power Lens", "Power Weight"):
        s *= 0.5
    ab = m.ability
    w = weather_on(state)
    if (ab == "swift-swim" and w in ("rain", "heavy-rain")) or (ab == "chlorophyll" and w in ("sun", "harsh-sun")) \
            or (ab == "sand-rush" and w == "sand") or (ab == "slush-rush" and w in ("hail", "snow")):
        s *= 2
    if ab == "unburden" and m.unburden:
        s *= 2
    if m.status == "paralysis" and ab != "quick-feet":
        s *= state.para_mult
    if ab == "quick-feet" and m.status:
        s *= 1.5
    if state.sides[si].tailwind > 0:
        s *= 2
    return s


def move_priority(m: Mon, mv: MoveInfo, hp_full: bool) -> int:
    p = mv.prio
    if m.ability == "prankster" and mv.cat == STAT:
        p += 1
    elif m.ability == "gale-wings" and mv.type == "Flying" and hp_full:
        p += 1
    return p


def immune_to(state: State, att: Mon, dfn: Mon, mv: MoveInfo) -> bool:
    mtype = mv.type
    if att.ability in NORMALIZERS or att.ability == "normalize":
        if mtype == "Normal" or att.ability == "normalize":
            mtype = NORMALIZERS.get(att.ability, "Normal")
    breaker = att.ability in ("mold-breaker", "teravolt", "turboblaze")
    ab = dfn.ability
    if not breaker:
        if mtype == "Ground" and mv.slug != "thousand-arrows" and not grounded(state, dfn):
            return True
        if mtype in ABSORB_ABILITY and ab in ABSORB_ABILITY[mtype] and mtype != "Ground":
            return True
        if ab == "wonder-guard" and mv.cat != STAT and type_eff(state, mtype, dfn.types) <= 1.0:
            return True
        if ab == "bulletproof" and mv.bullet:
            return True
        if ab == "soundproof" and mv.sound:
            return True
    if mv.cat != STAT:
        dtypes = dfn.types
        if mtype == "Ground" and "Flying" in dtypes and not grounded(state, dfn):
            dtypes = tuple(t for t in dtypes if t != "Flying")
        if type_eff(state, mtype, dtypes) == 0:
            return True
    elif mv.ailment and mv.kind != 24:
        if mv.ailment == "paralysis" and ("Electric" in dfn.types or (mtype == "Electric" and "Ground" in dfn.types)):
            return True
        if mv.ailment in ("burn",) and "Fire" in dfn.types:
            return True
        if mv.ailment in ("poison", "bad_poison") and ("Poison" in dfn.types or "Steel" in dfn.types):
            return True
        if mv.ailment == "sleep" and mv.slug in ("spore", "sleep-powder", "stun-spore", "poison-powder") and "Grass" in dfn.types:
            return True
        if mv.slug in ("stun-spore", "poison-powder", "spore", "sleep-powder") and "Grass" in dfn.types:
            return True
        if mv.slug == "thunder-wave" and "Ground" in dfn.types:
            return True
    return False


def hit_chance(state: State, att: Mon, dfn: Mon, mv: MoveInfo) -> float:
    if mv.never_miss or att.ability == "no-guard" or dfn.ability == "no-guard":
        return 1.0
    acc = mv.acc
    if mv.slug in ("thunder", "hurricane") and weather_on(state) in ("rain", "heavy-rain"):
        return 1.0
    if mv.slug == "blizzard" and weather_on(state) in ("hail", "snow"):
        return 1.0
    if mv.slug in ("thunder", "hurricane") and weather_on(state) in ("sun", "harsh-sun"):
        acc = 0.5
    if att.ability == "compound-eyes":
        acc *= 1.3
    elif att.ability == "hustle" and mv.cat == PHYS:
        acc *= 0.8
    boost = att.boosts[5] - dfn.boosts[6]
    boost = max(-6, min(6, boost))
    acc *= ACC_MULT[boost]
    if dfn.item in ("Bright Powder", "Lax Incense"):
        acc *= 0.9
    w = weather_on(state)
    if (dfn.ability == "sand-veil" and w == "sand") or (dfn.ability == "snow-cloak" and w in ("hail", "snow")):
        acc *= 0.8
    if att.item == "Wide Lens":
        acc *= 1.1
    return max(0.0, min(1.0, acc))


def _base_power(state: State, att: Mon, dfn: Mon, mv: MoveInfo) -> float:
    slug = mv.slug
    bp = mv.bp
    if slug == "knock-off":
        if dfn.item and not dfn.used_item:
            bp = bp * 1.5
    elif slug == "facade":
        if att.status in ("burn", "paralysis", "poison", "bad_poison"):
            bp = 140
    elif slug == "hex":
        if dfn.status:
            bp = 130
    elif slug == "venoshock":
        if dfn.status in ("poison", "bad_poison"):
            bp = 130
    elif slug == "brine":
        if dfn.hp * 2 <= dfn.maxhp:
            bp = 130
    elif slug == "acrobatics":
        if not att.item:
            bp = 110
    elif slug == "gyro-ball":
        bp = min(150, 25 * eff_speed(state, 1, dfn) / max(1, eff_speed(state, 0, att)) + 1)
    elif slug == "electro-ball":
        r = eff_speed(state, 0, att) / max(1, eff_speed(state, 1, dfn))
        bp = 150 if r >= 4 else 120 if r >= 3 else 80 if r >= 2 else 60 if r >= 1 else 40
    elif slug in ("eruption", "water-spout"):
        bp = max(1, 150 * att.hp // att.maxhp)
    elif slug in ("flail", "reversal"):
        r = 48 * att.hp // att.maxhp
        bp = 200 if r < 2 else 150 if r < 5 else 100 if r < 10 else 80 if r < 17 else 40 if r < 33 else 20
    elif slug in ("low-kick", "grass-knot"):
        w = dfn.weight
        bp = 20 if w < 10 else 40 if w < 25 else 60 if w < 50 else 80 if w < 100 else 100 if w < 200 else 120
    elif slug in ("heavy-slam", "heat-crash"):
        r = att.weight / max(0.1, dfn.weight)
        bp = 120 if r >= 5 else 100 if r >= 4 else 80 if r >= 3 else 60 if r >= 2 else 40
    elif slug == "stored-power":
        bp = 20 + 20 * sum(b for b in att.boosts if b > 0)
    elif slug == "punishment":
        bp = min(200, 60 + 20 * sum(b for b in dfn.boosts if b > 0))
    elif slug == "weather-ball":
        if weather_on(state):
            bp = 100
    elif slug in ("hidden-power",):
        bp = 60
    elif slug in ("magnitude",):
        bp = 71
    elif slug in ("present",):
        bp = 52
    elif slug in ("trump-card", "wring-out", "crush-grip"):
        bp = 80
    elif slug == "payback":
        bp = 50 if att.moved else 50
    elif slug in ("revenge", "avalanche"):
        bp = bp * 1.0
    elif slug in ("round", "echoed-voice"):
        bp = bp
    elif slug == "last-resort":
        bp = 140
    elif slug in ("endeavor",):
        bp = 0
    return bp


def _move_type(state: State, att: Mon, mv: MoveInfo) -> str:
    t = mv.type
    if mv.slug == "weather-ball":
        w = weather_on(state)
        t = {"sun": "Fire", "harsh-sun": "Fire", "rain": "Water", "heavy-rain": "Water", "sand": "Rock",
             "hail": "Ice", "snow": "Ice"}.get(w, "Normal")
    elif mv.slug == "judgment":
        t = att.types[0]
    if att.ability == "normalize":
        t = "Normal"
    elif att.ability in NORMALIZERS and t == "Normal":
        t = NORMALIZERS[att.ability]
    return t


def calc_damage(state: State, asi: int, att: Mon, dfn: Mon, mv: MoveInfo) -> tuple[float, float, float]:
    if mv.cat == STAT:
        return 0.0, 1.0, 0.0
    slug = mv.slug
    if mv.ohko:
        return 0.0, 1.0, 0.0
    if slug in ("seismic-toss", "night-shade"):
        return (0.0 if immune_to(state, att, dfn, mv) else float(att.level)), 1.0, 0.0
    from .model import FIXED_DAMAGE
    if slug in FIXED_DAMAGE:
        return (0.0 if immune_to(state, att, dfn, mv) else float(FIXED_DAMAGE[slug])), 1.0, 0.0
    if slug == "super-fang":
        return (0.0 if immune_to(state, att, dfn, mv) else max(1.0, dfn.hp / 2 / 0.925)), 1.0, 0.0
    if slug == "endeavor":
        return (max(0.0, (dfn.hp - att.hp) / 0.925) if dfn.hp > att.hp and not immune_to(state, att, dfn, mv) else 0.0), 1.0, 0.0
    if slug in ("counter", "mirror-coat", "metal-burst", "bide", "dragon-rage", "psywave", "final-gambit"):
        return 0.0, 1.0, 0.0
    bp = _base_power(state, att, dfn, mv)
    if bp <= 0:
        return 0.0, 1.0, 0.0
    mtype = _move_type(state, att, mv)
    if immune_to(state, att, dfn, mv):
        return 0.0, 0.0, 0.0
    dtypes = dfn.types
    if mtype == "Ground" and "Flying" in dtypes and not grounded(state, dfn):
        dtypes = tuple(t for t in dtypes if t != "Flying")
    eff = type_eff(state, mtype, dtypes)
    if eff == 0:
        return 0.0, 0.0, 0.0
    ab, dab = att.ability, dfn.ability
    breaker = ab in ("mold-breaker", "teravolt", "turboblaze")
    if breaker:
        dab = ""
    w = weather_on(state)

    if slug == "foul-play":
        a_src, a_idx = dfn, 0
        a_stat, a_boost = dfn.stats[0], dfn.boosts[0]
        d_stat, d_boost = dfn.stats[1], dfn.boosts[1]
        physical = True
    else:
        physical = mv.cat == PHYS
        a_src = att
        a_idx = 0 if physical else 2
        a_stat, a_boost = att.stats[a_idx], att.boosts[a_idx]
        if slug in ("psyshock", "psystrike", "secret-sword"):
            d_idx = 1
        else:
            d_idx = 1 if physical else 3
        d_stat, d_boost = dfn.stats[d_idx], dfn.boosts[d_idx]
    if dab == "unaware":
        a_boost = 0
    if ab == "unaware":
        d_boost = 0
    a = a_stat * STAGE_MULT[a_boost]
    d = d_stat * STAGE_MULT[d_boost]
    ia = a_src.item
    if physical:
        if ia == "Choice Band":
            a *= 1.5
        if ab in ("huge-power", "pure-power"):
            a *= 2
        elif ab == "hustle":
            a *= 1.5
        elif ab == "guts" and att.status:
            a *= 1.5
        elif ab == "defeatist" and att.hp * 2 <= att.maxhp:
            a *= 0.5
        if ia == "Light Ball" and att.name == "Pikachu":
            a *= 2
    else:
        if ia == "Choice Specs":
            a *= 1.5
        if ab == "solar-power" and w in ("sun", "harsh-sun"):
            a *= 1.5
        if ia == "Light Ball" and att.name == "Pikachu":
            a *= 2
    special_def = mv.cat == SPEC and slug not in ("psyshock", "psystrike", "secret-sword") or (slug == "foul-play" and False)
    if special_def:
        if dfn.item == "Assault Vest":
            d *= 1.5
        if "Rock" in dfn.types and w == "sand":
            d *= 1.5
    else:
        if dab == "marvel-scale" and dfn.status:
            d *= 1.5
        elif dab == "fur-coat":
            d *= 2
    if dfn.item == "Eviolite" and dfn.can_evolve:
        d *= 1.5

    p = float(bp)
    if ab == "technician" and bp <= 60:
        p *= 1.5
    if ab == "iron-fist" and mv.punch:
        p *= 1.2
    if ab == "strong-jaw" and mv.bite:
        p *= 1.5
    if ab == "tough-claws" and mv.contact:
        p *= 1.3
    if ab == "mega-launcher" and mv.pulse:
        p *= 1.5
    if ab == "reckless" and mv.recoil:
        p *= 1.2
    if ab == "sheer-force" and ((mv.ail_chance and mv.cat != STAT) or mv.flinch or (mv.boosts and 0 < mv.boost_chance < 1.0)):
        p *= 1.3
    if ab in NORMALIZERS and mv.type == "Normal" and mtype != "Normal":
        p *= 1.3 if state.gen < 7 else 1.2
    elif ab == "normalize":
        p *= 1.3 if state.gen < 7 else 1.2
    bt = BOOST_ABILITY_TYPE.get(ab)
    if bt == mtype and att.hp * 3 <= att.maxhp:
        p *= 1.5
    if ab == "flare-boost" and att.status == "burn" and not physical:
        p *= 1.5
    if ab == "toxic-boost" and att.status in ("poison", "bad_poison") and physical:
        p *= 1.5
    if ia in TYPE_ITEMS and TYPE_ITEMS[ia] == mtype:
        p *= 1.2
    if ia == "Muscle Band" and physical:
        p *= 1.1
    if ia == "Wise Glasses" and not physical:
        p *= 1.1
    if ia in ("Adamant Orb", "Lustrous Orb", "Griseous Orb"):
        if (ia == "Adamant Orb" and att.name == "Dialga" and mtype in ("Dragon", "Steel")) or \
                (ia == "Lustrous Orb" and att.name == "Palkia" and mtype in ("Dragon", "Water")):
            p *= 1.2
    if dab == "thick-fat" and mtype in ("Fire", "Ice"):
        p *= 0.5
    if dab == "heatproof" and mtype == "Fire":
        p *= 0.5
    if dab == "dry-skin" and mtype == "Fire":
        p *= 1.25
    tr = state.terrain
    if tr and grounded(state, att):
        if (tr == "electric" and mtype == "Electric") or (tr == "grassy" and mtype == "Grass") or \
                (tr == "psychic" and mtype == "Psychic"):
            p *= 1.5 if state.gen < 8 else 1.3
        elif tr == "misty" and mtype == "Dragon" and grounded(state, dfn):
            p *= 0.5
    level = att.level
    base = int(int(int(2 * level / 5 + 2) * max(1, int(p)) * max(1, int(a)) / max(1, int(d))) / 50) + 2
    dmg = float(base)

    if w in ("sun", "harsh-sun"):
        dmg *= 1.5 if mtype == "Fire" else 0.5 if mtype == "Water" else 1.0
    elif w in ("rain", "heavy-rain"):
        dmg *= 1.5 if mtype == "Water" else 0.5 if mtype == "Fire" else 1.0

    stab = 1.0
    if mtype in att.types or ab in ("protean", "libero"):
        stab = 2.0 if ab == "adaptability" else 1.5
    dmg *= stab * eff
    if dab in ("solid-rock", "filter", "prism-armor") and eff > 1 and not breaker:
        dmg *= 0.75
    if dab == "multiscale" and dfn.hp == dfn.maxhp and not breaker:
        dmg *= 0.5
    if ab == "tinted-lens" and eff < 1:
        dmg *= 2
    if att.status == "burn" and physical and ab != "guts" and slug != "facade":
        dmg *= 0.5

    ds = state.sides[1 - asi]
    if ab != "infiltrator":
        if ds.veil > 0 or (physical and ds.reflect > 0) or ((not physical) and ds.lscreen > 0):
            dmg *= 0.5

    if ia == "Life Orb":
        dmg *= 1.3
    elif ia == "Expert Belt" and eff > 1:
        dmg *= 1.2

    hits = mv.hits
    if ab == "skill-link" and mv.max_hits > 1:
        hits = float(mv.max_hits)
    elif ab == "parental-bond" and hits == 1.0 and not mv.spread:
        hits = 1.5 if state.gen < 8 else 1.25
    dmg *= hits

    stage = mv.crit + (1 if ia in ("Scope Lens", "Razor Claw") else 0) + (1 if ab == "super-luck" else 0)
    den = state.crit_den[min(stage, len(state.crit_den) - 1)]
    if dab in ("battle-armor", "shell-armor") and not breaker:
        crit_p = 0.0
    else:
        crit_p = 1.0 / den
    if slug in ("storm-throw", "frost-breath"):
        crit_p = 1.0
    return dmg, eff, crit_p


def expected_damage(state: State, asi: int, att: Mon, dfn: Mon, mv: MoveInfo) -> float:
    dmax, _, cp = calc_damage(state, asi, att, dfn, mv)
    return dmax * 0.925 * (1 + cp * 0.5)


def ko_probability(dmax: float, hp: int, hits_ok: bool = True) -> float:
    if dmax <= 0:
        return 0.0
    if dmax * 0.85 >= hp:
        return 1.0
    if dmax < hp:
        return 0.0
    need = -(-100 * hp // max(1.0, dmax)) if False else int(100 * hp / dmax) + (0 if (100 * hp / dmax) == int(100 * hp / dmax) else 1)
    n = 100 - max(85, need) + 1
    return max(0.0, min(1.0, n / 16))
