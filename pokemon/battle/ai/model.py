"""Lightweight battle state used for lookahead, plus the snapshot that copies a live ``BattleEngine`` into it.

The real engine is async, event-driven and far too heavy to clone thousands of times per decision, so the AI plans
on this compact model instead.  It re-reads the true engine state at the start of every decision, which means model
errors never accumulate across turns - they only matter within one search horizon.

States are copy-on-write: ``State.clone()`` is cheap, and ``State.mon_w`` clones a Pokémon the first time a state
needs to mutate it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PHYS, SPEC, STAT = 0, 1, 2
STAGE_KEYS = ("atk", "def", "spa", "spd", "spe", "acc", "eva")
SI = {k: i for i, k in enumerate(STAGE_KEYS)}
_STAT_ALIAS = {
    "attack": "atk", "defense": "def", "special-attack": "spa", "special-defense": "spd", "speed": "spe",
    "accuracy": "acc", "evasion": "eva", "evasiveness": "eva", "hp": "hp",
}

# --- move tables --------------------------------------------------------------------------------------------
HEAL_HALF = frozenset({"recover", "roost", "soft-boiled", "milk-drink", "slack-off", "heal-order"})
HEAL_WEATHER = frozenset({"moonlight", "synthesis", "morning-sun"})
PIVOT_MOVES = frozenset({"u-turn", "volt-switch", "flip-turn", "parting-shot"})
PHAZE_MOVES = frozenset({"roar", "whirlwind", "dragon-tail", "circle-throw"})
PROTECT_MOVES = frozenset({"protect", "detect", "endure", "spiky-shield", "kings-shield", "baneful-bunker"})
SELFKO_MOVES = frozenset({"explosion", "self-destruct"})
LEVEL_DAMAGE = frozenset({"seismic-toss", "night-shade"})
FIXED_DAMAGE = {"dragon-rage": 40, "sonic-boom": 20}
SELF_STAT_DROP_MOVES = frozenset({"close-combat", "dragon-ascent", "hammer-arm", "hyperspace-fury", "leaf-storm",
                                  "overheat", "psycho-boost", "superpower"})
WEATHER_MOVES = {"rain-dance": "rain", "sunny-day": "sun", "sandstorm": "sand", "hail": "hail"}
SCREEN_MOVES = {"reflect": "reflect", "light-screen": "lscreen", "aurora-veil": "veil"}
HAZARD_MOVES = {"stealth-rock": "rocks", "spikes": "spikes", "toxic-spikes": "tspikes", "sticky-web": "web"}
RECHARGE_MOVES = frozenset({"hyper-beam", "giga-impact", "blast-burn", "frenzy-plant", "hydro-cannon", "rock-wrecker",
                            "roar-of-time"})
TWO_TURN_MOVES = frozenset({"solar-beam", "fly", "dig", "bounce", "dive", "phantom-force", "shadow-force",
                            "skull-bash", "sky-attack", "razor-wind", "freeze-shock", "ice-burn", "geomancy"})
LOCKING_MOVES = frozenset({"outrage", "thrash", "petal-dance", "uproar"})
RECOIL_OVERRIDE = {"struggle": 0.25}
SOUND_BYPASS_SUB = frozenset()

KIND_ATTACK, KIND_AILMENT, KIND_SETUP, KIND_HEAL, KIND_HAZARD, KIND_SCREEN, KIND_WEATHER, KIND_TAILWIND = range(8)
KIND_TRICKROOM, KIND_PROTECT, KIND_SUB, KIND_SEED, KIND_TAUNT, KIND_PHAZE, KIND_HAZE, KIND_DEFOG = range(8, 16)
KIND_WISH, KIND_REST, KIND_PAINSPLIT, KIND_BELLY, KIND_DBOND, KIND_ENCORE, KIND_TRICK, KIND_SELFKO = range(16, 24)
KIND_OTHER, KIND_DEBUFF, KIND_CURSE, KIND_ROOST = range(24, 28)


@dataclass(frozen=True, slots=True)
class MoveInfo:
    slug: str
    name: str
    type: str
    cat: int
    bp: int
    acc: float            # 0..1, 1.0 for never-miss
    never_miss: bool
    prio: int
    hits: float           # expected number of hits
    max_hits: int
    crit: int
    flinch: float
    drain: float          # fraction of damage healed
    recoil: float         # fraction of damage taken
    ailment: str | None
    ail_chance: float
    boosts: tuple         # ((stat_index, delta), ...)
    boost_chance: float
    boost_self: bool
    heal: float
    kind: int
    contact: bool
    sound: bool
    punch: bool
    bite: bool
    pulse: bool
    bullet: bool
    ohko: bool
    spread: bool
    pivot: bool
    recharge: bool
    two_turn: bool
    locks: bool
    raw: object = None    # the engine MoveSpec

    @property
    def is_attack(self) -> bool:
        return self.cat != STAT


_MOVE_CACHE: dict[tuple[int, str], MoveInfo] = {}


def move_info(engine, slug: str) -> MoveInfo:
    key = (id(engine.moves), slug)
    mi = _MOVE_CACHE.get(key)
    if mi is None:
        mi = _MOVE_CACHE[key] = _build_move_info(engine, slug)
    return mi


def _build_move_info(engine, slug: str) -> MoveInfo:
    from ..move_spec import MoveCategory, MoveFlag, MoveTarget
    spec = engine.moves.spec(slug)
    cat = {MoveCategory.PHYSICAL: PHYS, MoveCategory.SPECIAL: SPEC, MoveCategory.STATUS: STAT}[spec.category]
    never = spec.always_hits or spec.accuracy is None
    boosts = tuple((SI[_STAT_ALIAS.get(sc.stat, sc.stat)], sc.change) for sc in spec.stat_changes
                   if _STAT_ALIAS.get(sc.stat, sc.stat) in SI)
    self_target = spec.target in (MoveTarget.USER, MoveTarget.USERS_FIELD)
    drain = spec.drain / 100 if spec.drain > 0 else 0.0
    recoil = -spec.drain / 100 if spec.drain < 0 else 0.0
    heal = spec.healing / 100 if spec.healing > 0 else 0.0
    if slug in HEAL_HALF:
        heal = 0.5
    ail = spec.ailment if spec.ailment not in (None, "none", "") else None
    if slug == "toxic":
        ail = "bad_poison"
    if ail == "poison" and slug in ("toxic",):
        ail = "bad_poison"
    ail_chance = (spec.ailment_chance or (100 if cat == STAT else 0)) / 100 if ail else 0.0
    flags = spec.flags
    boost_self = False
    boost_chance = 0.0
    if boosts:
        if cat == STAT:
            boost_self = self_target
            boost_chance = 1.0
        elif slug in SELF_STAT_DROP_MOVES:
            boost_self, boost_chance = True, 1.0
        else:
            boost_self = all(d > 0 for _, d in boosts)
            boost_chance = (spec.stat_chance or 0) / 100
    kind = KIND_OTHER
    if cat != STAT:
        kind = KIND_ATTACK
    elif slug in HEAL_HALF or slug in HEAL_WEATHER:
        kind = KIND_HEAL
    elif slug == "roost":
        kind = KIND_ROOST
    elif slug in HAZARD_MOVES:
        kind = KIND_HAZARD
    elif slug in SCREEN_MOVES:
        kind = KIND_SCREEN
    elif slug in WEATHER_MOVES:
        kind = KIND_WEATHER
    elif slug == "tailwind":
        kind = KIND_TAILWIND
    elif slug == "trick-room":
        kind = KIND_TRICKROOM
    elif slug in PROTECT_MOVES:
        kind = KIND_PROTECT
    elif slug == "substitute":
        kind = KIND_SUB
    elif slug == "leech-seed":
        kind = KIND_SEED
    elif slug == "taunt":
        kind = KIND_TAUNT
    elif slug in PHAZE_MOVES:
        kind = KIND_PHAZE
    elif slug == "haze":
        kind = KIND_HAZE
    elif slug == "defog":
        kind = KIND_DEFOG
    elif slug == "wish":
        kind = KIND_WISH
    elif slug == "rest":
        kind = KIND_REST
    elif slug == "pain-split":
        kind = KIND_PAINSPLIT
    elif slug == "belly-drum":
        kind = KIND_BELLY
    elif slug == "destiny-bond":
        kind = KIND_DBOND
    elif slug in ("encore", "disable", "torment"):
        kind = KIND_ENCORE
    elif slug in ("trick", "switcheroo"):
        kind = KIND_TRICK
    elif slug in ("curse",):
        kind = KIND_CURSE
    elif ail and ail_chance > 0:
        kind = KIND_AILMENT
    elif boosts and boost_self:
        kind = KIND_SETUP
    elif boosts and not boost_self:
        kind = KIND_DEBUFF
    if slug in SELFKO_MOVES:
        kind = KIND_SELFKO if cat == STAT else KIND_ATTACK
    hits = (spec.min_hits + spec.max_hits) / 2 if spec.max_hits > 1 else 1.0
    if spec.min_hits == 2 and spec.max_hits == 5:
        hits = 3.1
    bp = spec.base_power or 0
    if slug == "return" or slug == "frustration":
        bp = 102
    return MoveInfo(
        slug=slug, name=spec.display_name, type=spec.type_name, cat=cat, bp=bp,
        acc=1.0 if never else spec.accuracy / 100, never_miss=never, prio=spec.priority, hits=hits,
        max_hits=spec.max_hits, crit=spec.crit_rate_stage, flinch=(spec.flinch_chance or 0) / 100,
        drain=drain, recoil=recoil, ailment=ail, ail_chance=ail_chance, boosts=boosts, boost_chance=boost_chance,
        boost_self=boost_self, heal=heal, kind=kind, contact=bool(flags & MoveFlag.CONTACT),
        sound=bool(flags & MoveFlag.SOUND), punch=bool(flags & MoveFlag.PUNCH), bite=bool(flags & MoveFlag.BITE),
        pulse=bool(flags & MoveFlag.PULSE), bullet=bool(flags & MoveFlag.BULLET), ohko=spec.is_ohko,
        spread=spec.target in (MoveTarget.ALL_OPPONENTS, MoveTarget.ALL_OTHER_POKEMON),
        pivot=slug in PIVOT_MOVES, recharge=slug in RECHARGE_MOVES or bool(flags & MoveFlag.RECHARGE),
        two_turn=slug in TWO_TURN_MOVES, locks=slug in LOCKING_MOVES, raw=spec)


# --- state ------------------------------------------------------------------------------------------------
ZERO_BOOSTS = (0, 0, 0, 0, 0, 0, 0)


class Mon:
    __slots__ = (
        "idx", "name", "types", "level", "hp", "maxhp", "stats", "ability", "item", "status", "status_t", "tox",
        "boosts", "moves", "pp", "sub", "taunt", "encore", "seed", "conf", "recharge", "lock", "protect", "flinch",
        "weight", "can_evolve", "first_turn", "trapped", "no_status_moves", "used_item", "switched_in", "dbond",
        "bid", "disabled", "yawn", "unburden", "moved", "perish", "item_orig", "roost", "charging", "stall_turns",
        "protecting", "worth", "last",
    )

    # clone() is generated below the class (straight-line attribute copies are ~5x faster than a getattr loop)

    @property
    def fainted(self) -> bool:
        return self.hp <= 0

    @property
    def frac(self) -> float:
        return self.hp / self.maxhp if self.maxhp else 0.0

    def __repr__(self) -> str:
        return f"<{self.name} {self.hp}/{self.maxhp} {self.status or ''}>"


def _gen_clone(cls_name: str, slots, extra: str = "") -> str:
    body = "\n".join(f"    n.{a} = self.{a}" for a in slots)
    return f"def clone(self):\n    n = {cls_name}.__new__({cls_name})\n{body}\n{extra}    return n\n"


def _install_clone(cls, extra: str = "") -> None:
    ns: dict = {cls.__name__: cls}
    exec(_gen_clone(cls.__name__, cls.__slots__, extra), ns)  # noqa: S102 - generated from our own __slots__
    cls.clone = ns["clone"]


_install_clone(Mon)


class SideState:
    __slots__ = ("mons", "act", "rocks", "spikes", "tspikes", "web", "reflect", "lscreen", "veil", "tailwind",
                 "safeguard", "wish", "wish_hp", "name", "can_switch")

    def alive_bench(self) -> list[int]:
        return [i for i, m in enumerate(self.mons) if i != self.act and m.hp > 0]

    def alive(self) -> int:
        return sum(1 for m in self.mons if m.hp > 0)

    @property
    def active(self) -> Mon:
        return self.mons[self.act]


_install_clone(SideState, "    n.mons = list(self.mons)\n")


class State:
    __slots__ = ("sides", "weather", "wturns", "terrain", "tturns", "troom", "gravity", "turn", "_own", "ruleset",
                 "para_mult", "burn_frac", "crit_den", "gen")

    def clone(self) -> State:
        n = State.__new__(State)
        a, b = self.sides
        n.sides = (a.clone(), b.clone())
        n.weather = self.weather
        n.wturns = self.wturns
        n.terrain = self.terrain
        n.tturns = self.tturns
        n.troom = self.troom
        n.gravity = self.gravity
        n.turn = self.turn
        n.ruleset = self.ruleset
        n.para_mult = self.para_mult
        n.burn_frac = self.burn_frac
        n.crit_den = self.crit_den
        n.gen = self.gen
        n._own = set()
        return n

    def mon_w(self, si: int, mi: int) -> Mon:
        side = self.sides[si]
        m = side.mons[mi]
        if id(m) not in self._own:
            m = m.clone()
            side.mons[mi] = m
            self._own.add(id(m))
        return m

    def act_w(self, si: int) -> Mon:
        return self.mon_w(si, self.sides[si].act)

    def winner(self) -> int | None:
        a0 = any(m.hp > 0 for m in self.sides[0].mons)
        a1 = any(m.hp > 0 for m in self.sides[1].mons)
        if a0 and a1:
            return None
        if a0:
            return 0
        if a1:
            return 1
        return -1


# --- snapshot from the live engine -------------------------------------------------------------------------
def _volatile(b, cls):
    try:
        return b.get(cls)
    except Exception:
        return None


def snapshot(engine, ai_side, opp_side, memory=None, *, info: str = "full") -> tuple[State, dict]:
    """Copy the engine into a State where side 0 is the AI and side 1 the opponent.

    Returns ``(state, handles)``; ``handles`` maps ``(side_index, mon_index) -> live Battler`` so chosen actions can
    be translated back into engine actions."""
    from ..field import Side  # noqa: F401  (type only)
    from ..moves.misc_status import Imprison  # noqa: F401
    from ..side_conditions import (AuroraVeil, LightScreen, Reflect, Safeguard, Spikes, StealthRock, StickyWeb,
                                   Tailwind, ToxicSpikes)
    from ..volatile import Confusion, Encore, LeechSeed, MustRecharge, Substitute, Taunt
    from ..abilities.field_effects import Weather, Terrain

    field = engine.field
    st = State.__new__(State)
    st._own = set()
    st.ruleset = engine.ruleset
    st.gen = engine.ruleset.number
    mech = engine.ruleset.mechanics
    st.para_mult = mech.paralysis_speed_mult
    st.burn_frac = mech.burn_damage_fraction
    st.crit_den = mech.crit_stage_denominators
    st.turn = engine.turn_number
    w = field.get(Weather)
    st.weather = field.weather
    st.wturns = (w.turns_remaining if w is not None and w.turns_remaining is not None else 99) if st.weather else 0
    t = field.get(Terrain)
    st.terrain = t.kind if t is not None else None
    st.tturns = t.turns_remaining if t is not None else 0
    st.troom = field.trick_room_turns
    st.gravity = field.gravity_turns
    handles: dict[tuple[int, int], object] = {}
    sides = []
    for si, side in enumerate((ai_side, opp_side)):
        ss = SideState()
        ss.name = str(side.trainer_id)
        ss.mons = []
        ss.act = -1
        ss.rocks = 1 if side.get(StealthRock) is not None else 0
        sp = side.get(Spikes)
        ss.spikes = sp.layers if sp is not None else 0
        tsp = side.get(ToxicSpikes)
        ss.tspikes = tsp.layers if tsp is not None else 0
        ss.web = 1 if side.get(StickyWeb) is not None else 0
        for attr, cls in (("reflect", Reflect), ("lscreen", LightScreen), ("veil", AuroraVeil), ("tailwind", Tailwind),
                          ("safeguard", Safeguard)):
            c = side.get(cls)
            setattr(ss, attr, c.turns_remaining if c is not None else 0)
        ss.wish, ss.wish_hp = 0, 0
        try:
            ss.can_switch = bool(engine.legal_switches(side)) if si == 0 else bool(side.alive_bench()) and not any(
                getattr(v, "traps_switching", False) for b in side.active if b is not None and not b.fainted
                for v in b.effects())
        except Exception:
            ss.can_switch = bool(side.alive_bench())
        actives = [b for b in side.active if b is not None]
        for i, b in enumerate(side.roster):
            m = _mon_from_battler(engine, b, i, is_active=(b in actives and not b.fainted), memory=memory,
                                  info=info, own=(si == 0))
            if b in actives and not b.fainted and ss.act < 0:
                ss.act = i
                _fill_active_volatiles(engine, b, m, Substitute, Taunt, Encore, LeechSeed, Confusion, MustRecharge)
            ss.mons.append(m)
            handles[(si, i)] = b
        if ss.act < 0:
            # active slot is fainted (replacement pending): point at the fainted mon so the model stays consistent
            fa = next((i for i, b in enumerate(side.roster) if b in actives), 0)
            ss.act = fa
        sides.append(ss)
    st.sides = (sides[0], sides[1])
    for si in (0, 1):
        side = (ai_side, opp_side)[si]
        a = st.sides[si].mons[st.sides[si].act]
        lg = None
        if si == 0:
            b = handles[(0, st.sides[0].act)]
            if not b.fainted:
                lg = {m.slug: m for m in engine.legal_moves(b)}
        if lg is not None:
            dis = []
            for k, mi in enumerate(a.moves):
                lm = lg.get(mi.slug)
                dis.append(bool(lm.disabled) if lm is not None else False)
            a.disabled = tuple(dis)
    return st, handles


def _mon_from_battler(engine, b, idx: int, *, is_active: bool, memory, info: str, own: bool) -> Mon:
    m = Mon()
    m.idx = idx
    m.bid = b.id
    ident = b.identity
    m.name = ident.species_name
    m.types = tuple(b.effective_types())
    m.level = ident.level
    m.hp = max(0, b.vitals.hp)
    m.maxhp = b.vitals.max_hp
    m.stats = tuple(int(b._raw_stat(k)) for k in ("atk", "def", "spa", "spd", "spe"))
    m.ability = b.effective_ability()
    m.item = b.effective_item()
    m.item_orig = m.item
    m.status = b.vitals.status
    m.status_t = b.vitals.status_turns
    m.tox = b.vitals.toxic_counter
    st = b.stages
    m.boosts = tuple(max(-6, min(6, st.get(k, 0))) for k in STAGE_KEYS)
    slots = b.moves.slots
    m.moves = tuple(move_info(engine, s.move_slug) for s in slots)
    m.pp = tuple(s.pp for s in slots)
    m.disabled = tuple(False for _ in m.moves)
    m.sub = 0
    m.taunt = 0
    m.encore = None
    m.seed = False
    m.conf = 0
    m.recharge = False
    m.lock = b.choice_locked_move if (b.choice_locked_move and m.item in ("Choice Band", "Choice Specs", "Choice Scarf")) else None
    m.protect = b.protect_consecutive_uses
    m.flinch = False
    m.weight = ident.weight_kg
    m.can_evolve = ident.can_evolve
    m.first_turn = b.move_actions == 0
    m.trapped = False
    m.no_status_moves = m.item == "Assault Vest"
    m.used_item = False
    m.switched_in = is_active
    m.dbond = False
    m.yawn = 0
    m.unburden = False
    m.moved = False
    m.perish = 0
    m.roost = False
    m.charging = None
    m.stall_turns = 0
    m.protecting = False
    m.worth = 1.0
    m.last = b.last_move_slug
    return m


def _fill_active_volatiles(engine, b, m: Mon, Substitute, Taunt, Encore, LeechSeed, Confusion, MustRecharge) -> None:
    sub = b.get(Substitute)
    m.sub = sub.hp if sub is not None else 0
    t = b.get(Taunt)
    m.taunt = t.turns_remaining if t is not None else 0
    e = b.get(Encore)
    m.encore = e.move_slug if e is not None else None
    m.seed = b.get(LeechSeed) is not None
    c = b.get(Confusion)
    m.conf = c.turns_remaining if c is not None else 0
    m.recharge = b.get(MustRecharge) is not None
    m.trapped = any(getattr(v, "traps_switching", False) for v in b.effects())
