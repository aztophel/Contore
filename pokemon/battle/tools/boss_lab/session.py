"""A boss-lab battle as an append-only action log that can be replayed deterministically.

Because the engine's only randomness is the global ``random`` module, re-creating the engine, seeding ``random``
and feeding the same submissions reproduces a battle exactly.  The AI's chosen actions are *recorded* (not
recomputed on replay), so replay is exact and cheap, and each CLI invocation can be a fresh process.
"""
from __future__ import annotations

import json
import os
import random
import re
from dataclasses import dataclass, field
from pathlib import Path

from pokemon.battle import ai as boss_ai
from pokemon.ui.actions import MoveAction, SwitchAction

from .world import build_engine

LAB_DIR = Path(os.environ.get("BOSS_LAB_DIR", Path(__file__).resolve().parents[2] / ".boss_lab"))
PLAYER, BOSS = "a", "b"
TURN_CAP = 300


def clean(text: str) -> str:
    return re.sub(r"\*\*|__", "", text)


@dataclass
class Battle:
    round_no: int
    number: int                      # 1..3
    pair: dict
    profile_cfg: dict                # {"goodness":..., "personality":..., "seed":...}
    seed: int
    log: list = field(default_factory=list)          # [["a","move","earthquake"], ["b","switch",2], ...]
    ai_notes: list = field(default_factory=list)
    finished: bool = False
    winner: str | None = None

    # ---- persistence
    @property
    def path(self) -> Path:
        return LAB_DIR / "rounds" / f"round_{self.round_no:03d}_battle_{self.number}.json"

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "round": self.round_no, "number": self.number, "pair": self.pair, "profile": self.profile_cfg,
            "seed": self.seed, "log": self.log, "ai_notes": self.ai_notes, "finished": self.finished,
            "winner": self.winner}, indent=1))

    @classmethod
    def load(cls, round_no: int, number: int) -> Battle:
        p = LAB_DIR / "rounds" / f"round_{round_no:03d}_battle_{number}.json"
        d = json.loads(p.read_text())
        return cls(d["round"], d["number"], d["pair"], d["profile"], d["seed"], d["log"], d["ai_notes"],
                   d["finished"], d["winner"])

    def profile(self):
        c = self.profile_cfg
        return boss_ai.AIProfile.build(c["goodness"], c["personality"], seed=c["seed"])


class Live:
    """A battle's live engine, rebuilt from its log."""

    def __init__(self, battle: Battle):
        self.battle = battle
        self.eng = None
        self.player = None
        self.boss = None
        self.turn_logs: list[list[str]] = []       # engine log per resolution
        self.turn_marks: list[int] = []            # len(battle.log) at each resolution
        self.profile = battle.profile()

    async def rebuild(self) -> Live:
        b = self.battle
        random.seed(b.seed)
        self.eng, self.player, self.boss = build_engine(b.pair["player_team"], b.pair["ai_team"],
                                                        name_a="Player", name_b="Boss")
        await self.eng.start()
        self.turn_logs = []
        self.turn_marks = []
        for side_tag, kind, arg in b.log:
            side = self.player if side_tag == PLAYER else self.boss
            await self.eng.submit_action(side, self._to_action(side, kind, arg))
            await self._maybe_resolve()
        return self

    def _to_action(self, side, kind, arg):
        active = next(x for x in side.active if x is not None and not x.fainted) if kind == "move" else None
        if kind == "move":
            return MoveAction(user=active, move_slug=arg)
        vacated = None
        slots = self.eng._awaiting_replacement.get(id(side))
        if slots:
            vacated = side.active[slots[0]]
        else:
            vacated = next(x for x in side.active if x is not None)
        return SwitchAction(user=vacated, replacement=side.roster[arg])

    async def _maybe_resolve(self) -> None:
        if self.eng.ready_to_resolve and not self.eng.is_over:
            await self.eng.resolve_turn()
            self.turn_logs.append([clean(x) for x in self.eng.log[self.eng.log_start:]])
            self.turn_marks.append(len(self.battle.log))

    def recent_log(self) -> list[str]:
        """Everything that happened since the player's last submission (a turn may span several resolutions)."""
        last = max((i for i, e in enumerate(self.battle.log) if e[0] == PLAYER), default=-1)
        out: list[str] = []
        for mark, lines in zip(self.turn_marks, self.turn_logs):
            if mark > last:
                out.extend(lines)
        return out or (self.turn_logs[-1] if self.turn_logs else [])

    # ---- queries
    @property
    def over(self) -> bool:
        return self.eng.is_over

    def player_must_act(self) -> bool:
        e = self.eng
        if e.is_over or e.has_pending(self.player):
            return False
        if e._awaiting_replacement:
            return e.is_awaiting_replacement(self.player)
        return True

    def options(self) -> list[tuple[str, str, object]]:
        """[(kind, label, arg)] for the player: moves first, then switches."""
        e, side = self.eng, self.player
        out = []
        if e.is_awaiting_replacement(side):
            for b in e.legal_switches(side):
                out.append(("switch", b.name, side.roster.index(b)))
            return out
        me = next(x for x in side.active if x is not None and not x.fainted)
        legal = e.legal_moves(me)
        if legal and all(m.disabled for m in legal) and not any(m.reason == "Must recharge" for m in legal if hasattr(m, "reason")):
            out.append(("move", "Struggle", "struggle"))
        for m in legal:
            if not m.disabled:
                out.append(("move", m.slug, m.slug))
        for b in e.legal_switches(side):
            out.append(("switch", b.name, side.roster.index(b)))
        return out

    # ---- stepping
    async def submit_player(self, kind: str, arg) -> None:
        b = self.battle
        side = self.player
        act = self._to_action(side, kind, arg)
        await self.eng.submit_action(side, act)
        b.log.append([PLAYER, kind, arg])
        await self._maybe_resolve()
        await self._boss_acts()

    async def _boss_acts(self) -> None:
        """Let the boss submit whatever it owes (after the player has committed), then settle."""
        e, b = self.eng, self.battle
        for _ in range(12):
            if e.is_over:
                break
            owes = (not e.has_pending(self.boss) and self.boss.has_any_left() and
                    (e.is_awaiting_replacement(self.boss) if e._awaiting_replacement else True))
            if e._awaiting_replacement and not e.is_awaiting_replacement(self.boss):
                owes = False
            # the boss only commits once the player has (or the player has nothing to decide)
            player_ready = e.has_pending(self.player) or not (
                (e.is_awaiting_replacement(self.player) if e._awaiting_replacement else True)
                and self.player.has_any_left())
            if not owes or not player_ready:
                break
            from pokemon.battle.ai.policy import decide, decide_replacement
            if e.is_awaiting_replacement(self.boss):
                acts, d = decide_replacement(e, self.boss, self.player, self.profile)
            else:
                act, d = decide(e, self.boss, self.player, self.profile)
                acts = [act]
            for a in acts:
                await e.submit_action(self.boss, a)
                if isinstance(a, MoveAction):
                    b.log.append([BOSS, "move", a.move_slug])
                else:
                    b.log.append([BOSS, "switch", self.boss.roster.index(a.replacement)])
            b.ai_notes.append({"n": len(b.log), "kind": d.kind, "chosen": d.chosen, "depth": d.depth,
                               "value": round(d.value, 3), "nodes": d.nodes, "secs": round(d.seconds, 2),
                               "options": [(n, round(v, 3)) for n, v in d.options]})
            await self._maybe_resolve()
        if e.is_over and not b.finished:
            w = e.winner
            b.finished = True
            b.winner = "player" if w is self.player else "boss" if w is self.boss else "draw"
        elif len(b.log) > TURN_CAP * 2 and not b.finished:
            b.finished, b.winner = True, "draw"
