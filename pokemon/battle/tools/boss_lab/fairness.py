from __future__ import annotations

import zlib
from dataclasses import replace

from pokemon.battle.ai.profile import AIProfile

from . import arena, teamgen


MAX_GAME_TURNS = 60


def _fast_profile(seed: int) -> AIProfile:
    p = AIProfile.build(1.0, "balanced", seed=seed)
    return replace(p, personality=replace(p.personality, foresight=0.1), mood=0.0)


def mirror_check(pair: dict) -> tuple[bool, str]:
    seed = zlib.crc32(pair["seed"].encode()) % 100000
    r1 = arena.run(pair["ai_team"], pair["player_team"], arena.ctrl_new(_fast_profile(seed)),
                   arena.ctrl_new(_fast_profile(seed + 1)), seed=seed)
    r2 = arena.run(pair["player_team"], pair["ai_team"], arena.ctrl_new(_fast_profile(seed + 2)),
                   arena.ctrl_new(_fast_profile(seed + 3)), seed=seed + 7)
    ai_wins = (r1.winner == "a") + (r2.winner == "b")
    stalled = "draw" in (r1.winner, r2.winner) or max(r1.turns, r2.turns) > MAX_GAME_TURNS
    ok = ai_wins == 1 and not stalled
    return ok, f"AI-team won {ai_wins}/2 mirror games (turns {r1.turns}/{r2.turns}){' STALLED' if stalled else ''}"


def make_fair_pair(base: str, max_tries: int = 20, log=print) -> dict:
    for k in range(max_tries):
        pair = teamgen.make_pair(f"{base}~{k}")
        ok, detail = mirror_check(pair)
        if log:
            log(f"    candidate {k + 1}: {pair['ai_archetype']} vs {pair['player_archetype']}: {detail} -> "
                f"{'ACCEPT' if ok else 'reject'}")
        if ok:
            pair["fairness"] = detail
            pair["tries"] = k + 1
            return pair
    raise RuntimeError(f"no fair pair found for {base} in {max_tries} tries")
