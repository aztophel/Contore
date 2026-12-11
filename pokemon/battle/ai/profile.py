"""Boss AI configuration: a *goodness* score and a *personality*.

Goodness answers "how well does the boss play?" and is a single number in [0, 1]:

* ``1.0``  - always plays the best move it can find.
* ``0.5``  - plays at random (every legal move equally likely).
* ``0.0``  - always plays the worst move it can find.

Values in between bend the choice smoothly towards the best (above 0.5) or the worst (below 0.5) option, see
:func:`pick_by_goodness`.

Personality answers "how does the boss like to play?".  It is a handful of 0..1 traits that change what the boss
*values* (so two bosses with the same goodness still play differently) and how it picks between near-equal lines,
which is what keeps fights from being predictable.  0.5 is neutral on every trait.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field, fields, replace

TRAITS: tuple[str, ...] = (
    "aggression", "caution", "switchiness", "setup", "status", "hazards", "risk", "unpredictability",
    "foresight", "read",
)

TRAIT_HELP: dict[str, str] = {
    "aggression": "values damage dealt (and trades) over staying healthy; favours attacking over setting up",
    "caution": "values its own HP and bulk; favours recovery and safe plays",
    "switchiness": "readiness to switch out of bad matchups and to anticipate the opponent doing so",
    "setup": "how much it likes boosting stats (Swords Dance, Calm Mind...) and sweeping",
    "status": "how much it likes status and disruption (burn, paralysis, sleep, taunt...)",
    "hazards": "how much it likes entry hazards, screens and field control",
    "risk": "appetite for gambles - low accuracy moves, coin flips, high-variance lines",
    "unpredictability": "how much it mixes between near-equal options instead of always taking the top one",
    "foresight": "search depth / breadth: how many turns ahead it plans",
    "read": "how much it assumes the opponent will make the obvious greedy play versus a perfect reply",
}


@dataclass(frozen=True)
class Personality:
    aggression: float = 0.5
    caution: float = 0.5
    switchiness: float = 0.5
    setup: float = 0.5
    status: float = 0.5
    hazards: float = 0.5
    risk: float = 0.5
    unpredictability: float = 0.5
    foresight: float = 0.5
    read: float = 0.5

    def __post_init__(self) -> None:
        for name in TRAITS:
            v = getattr(self, name)
            if not isinstance(v, (int, float)) or math.isnan(v):
                raise ValueError(f"personality trait {name!r} must be a number, got {v!r}")
            object.__setattr__(self, name, min(1.0, max(0.0, float(v))))

    def jittered(self, rng: random.Random, amount: float) -> Personality:
        """A per-turn 'mood': every trait nudged by up to +-amount (foresight is left alone)."""
        if amount <= 0:
            return self
        return replace(self, **{
            n: min(1.0, max(0.0, getattr(self, n) + rng.uniform(-amount, amount)))
            for n in TRAITS if n != "foresight"})

    def to_text(self) -> str:
        return ",".join(f"{n}={getattr(self, n):.2f}" for n in TRAITS)

    def as_dict(self) -> dict[str, float]:
        return {n: getattr(self, n) for n in TRAITS}


PRESETS: dict[str, Personality] = {
    "balanced": Personality(),
    "aggressive": Personality(aggression=0.9, caution=0.2, switchiness=0.3, setup=0.6, status=0.3, hazards=0.3,
                              risk=0.7, unpredictability=0.4),
    "hyper-offense": Personality(aggression=0.95, caution=0.1, switchiness=0.25, setup=0.8, status=0.2, hazards=0.5,
                                 risk=0.75, unpredictability=0.35),
    "defensive": Personality(aggression=0.25, caution=0.9, switchiness=0.7, setup=0.4, status=0.7, hazards=0.7,
                             risk=0.2, unpredictability=0.4),
    "stall": Personality(aggression=0.1, caution=0.95, switchiness=0.8, setup=0.3, status=0.95, hazards=0.85,
                         risk=0.1, unpredictability=0.3),
    "tactician": Personality(aggression=0.55, caution=0.55, switchiness=0.75, setup=0.5, status=0.6, hazards=0.65,
                             risk=0.35, unpredictability=0.3, foresight=0.9, read=0.7),
    "gambler": Personality(aggression=0.7, caution=0.3, switchiness=0.4, setup=0.6, status=0.5, hazards=0.4,
                           risk=0.95, unpredictability=0.8),
    "trickster": Personality(aggression=0.4, caution=0.5, switchiness=0.7, setup=0.4, status=0.9, hazards=0.6,
                             risk=0.6, unpredictability=0.85, read=0.3),
    "sweeper": Personality(aggression=0.7, caution=0.3, switchiness=0.35, setup=0.95, status=0.3, hazards=0.3,
                           risk=0.55, unpredictability=0.35),
}

_ALIASES = {
    "default": "balanced", "neutral": "balanced", "offense": "aggressive", "offensive": "aggressive",
    "ho": "hyper-offense", "hyperoffense": "hyper-offense", "defense": "defensive", "wall": "defensive",
    "smart": "tactician", "tricky": "trickster", "setup": "sweeper",
}


def _parse_overrides(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, val in re.findall(r"([a-z_]+)\s*[=:]\s*(-?\d*\.?\d+)", text.lower()):
        key = key.replace("_", "")
        key = {"unpredictable": "unpredictability", "predictability": "unpredictability",
               "hazard": "hazards", "switch": "switchiness", "depth": "foresight"}.get(key, key)
        if key not in TRAITS:
            raise ValueError(f"unknown personality trait {key!r}; valid traits: {', '.join(TRAITS)}")
        out[key] = float(val)
    return out


def random_personality(rng: random.Random, base: Personality | None = None, spread: float = 0.35) -> Personality:
    base = base or Personality()
    vals = {n: min(1.0, max(0.0, getattr(base, n) + rng.uniform(-spread, spread))) for n in TRAITS}
    vals["foresight"] = min(1.0, max(0.35, vals["foresight"] + 0.2))
    return Personality(**vals)


def parse_personality(text: str | Personality | dict | None, rng: random.Random | None = None) -> Personality:
    """Accepts a preset name ("stall"), overrides ("aggression=0.8,caution=0.2"), a preset plus overrides
    ("tactician risk=0.9"), "random" / "random:<preset>", a dict, or an existing Personality."""
    if text is None or text == "":
        return PRESETS["balanced"]
    if isinstance(text, Personality):
        return text
    if isinstance(text, dict):
        return Personality(**{_k: v for _k, v in text.items() if _k in TRAITS})
    raw = str(text).strip().lower()
    tokens = re.split(r"[\s,;]+", raw)
    base = PRESETS["balanced"]
    rest: list[str] = []
    want_random = False
    for tok in tokens:
        if not tok:
            continue
        name, _, arg = tok.partition(":") if tok.startswith("random") else (tok, "", "")
        if name == "random":
            want_random = True
            if arg:
                base = PRESETS[_ALIASES.get(arg, arg)]
            continue
        if "=" in tok or ":" in tok:
            rest.append(tok)
            continue
        key = _ALIASES.get(tok, tok)
        if key not in PRESETS:
            raise ValueError(f"unknown personality preset {tok!r}; presets: {', '.join(PRESETS)}")
        base = PRESETS[key]
    p = random_personality(rng or random.Random(), base) if want_random else base
    over = _parse_overrides(" ".join(rest))
    return replace(p, **over) if over else p


@dataclass(frozen=True)
class AIProfile:
    """Everything configurable about one boss's brain."""
    goodness: float = 1.0
    personality: Personality = field(default_factory=Personality)
    mood: float = 0.06          # per-turn random nudge applied to every trait (keeps the boss from being rote)
    info: str = "full"          # the boss reads the opponent's full moveset/item/ability (like in-game trainer AI)
    seed: int | None = None     # fixes the AI's private RNG (replays); None = nondeterministic
    max_seconds: float = 4.0    # hard wall-clock cap on search; node budget is the normal limiter
    label: str = ""

    def __post_init__(self) -> None:
        g = float(self.goodness)
        if math.isnan(g):
            raise ValueError("goodness must be a number")
        object.__setattr__(self, "goodness", min(1.0, max(0.0, g)))
        if self.info != "full":
            raise ValueError("only info='full' is implemented (the boss reads the opponent's full set)")

    @classmethod
    def build(cls, goodness: float = 1.0, personality: str | Personality | dict | None = None, *,
              seed: int | None = None, **kw) -> AIProfile:
        rng = random.Random(seed)
        return cls(goodness=goodness, personality=parse_personality(personality, rng), seed=seed, **kw)

    def make_rng(self) -> random.Random:
        return random.Random(self.seed) if self.seed is not None else random.Random()

    def describe(self) -> str:
        return f"goodness={self.goodness:.2f} | {self.personality.to_text()} | mood={self.mood:.2f} info={self.info}"


DEFAULT_PROFILE = AIProfile()


def pick_by_goodness(values: list[float], goodness: float, rng: random.Random, sharpness: float = 1.0) -> int:
    """Pick an index from ``values`` (higher = better) so that ``goodness`` 1 -> argmax, 0 -> argmin, 0.5 -> uniform.

    Values are normalised to [0, 1] and sampled from softmax(beta * value) with beta = 4 * tan(pi * (g - 0.5)):
    beta is 0 at g=0.5 (uniform), grows without bound towards g=1 (pure best), and is the mirror image below 0.5
    (pure worst at g=0).  Ties for best/worst are broken randomly."""
    n = len(values)
    if n == 1:
        return 0
    lo, hi = min(values), max(values)
    if hi - lo < 1e-12:
        return rng.randrange(n)
    g = min(1.0, max(0.0, goodness))
    if g >= 1.0 - 1e-9:
        best = [i for i, v in enumerate(values) if v >= hi - 1e-9]
        return rng.choice(best)
    if g <= 1e-9:
        worst = [i for i, v in enumerate(values) if v <= lo + 1e-9]
        return rng.choice(worst)
    beta = 4.0 * math.tan(math.pi * (g - 0.5)) * sharpness
    span = hi - lo
    norm = [(v - lo) / span for v in values]
    top = max(beta * x for x in norm)
    weights = [math.exp(beta * x - top) for x in norm]
    return rng.choices(range(n), weights=weights)[0]
