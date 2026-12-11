from __future__ import annotations

import argparse
import multiprocessing as mp
import time

from pokemon.battle.ai import AIProfile

from . import arena, teamgen


def _controller(name: str, seed: int):
    import random
    if name.startswith("new"):
        # new[:goodness[:personality]]
        parts = name.split(":")
        g = float(parts[1]) if len(parts) > 1 else 1.0
        pers = parts[2] if len(parts) > 2 else "balanced"
        fore = float(parts[3]) if len(parts) > 3 else None
        prof = AIProfile.build(g, pers, seed=seed)
        if fore is not None:
            from dataclasses import replace
            prof = replace(prof, personality=replace(prof.personality, foresight=fore))
        return arena.ctrl_new(prof)
    if name == "legacy":
        return arena.ctrl_legacy
    if name == "maxdmg":
        return arena.ctrl_maxdmg
    if name == "random":
        return arena.ctrl_random(random.Random(seed))
    raise ValueError(name)


def _job(args):
    subject, opponent, pair_seed, swap, battle_seed = args
    pair = teamgen.make_pair(pair_seed)
    ct_s, ct_o = _controller(subject, battle_seed), _controller(opponent, battle_seed + 1)
    if swap:
        res = arena.run(pair["ai_team"], pair["player_team"], ct_s, ct_o, seed=battle_seed)
        won = res.winner == "a"
    else:
        res = arena.run(pair["player_team"], pair["ai_team"], ct_o, ct_s, seed=battle_seed)
        won = res.winner == "b"
    return won, res.winner == "draw", res.turns, pair_seed, swap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", default="new:1.0:balanced:0.15")
    ap.add_argument("--opponent", default="legacy")
    ap.add_argument("--pairs", type=int, default=10)
    ap.add_argument("--base", default="bench")
    ap.add_argument("--procs", type=int, default=mp.cpu_count())
    a = ap.parse_args()
    jobs = []
    for i in range(a.pairs):
        for swap in (False, True):
            jobs.append((a.subject, a.opponent, f"{a.base}:{i}", swap, 1000 + i * 2 + swap))
    t0 = time.time()
    with mp.Pool(a.procs) as pool:
        out = pool.map(_job, jobs, chunksize=1)
    wins = sum(o[0] for o in out)
    draws = sum(o[1] for o in out)
    print(f"{a.subject} vs {a.opponent}: {wins}/{len(out)} wins ({wins/len(out):.0%}), draws/timeouts={draws}, "
          f"avg turns={sum(o[2] for o in out)/len(out):.1f}, {time.time()-t0:.0f}s")
    for o in out:
        if not o[0]:
            print("  LOSS/DRAW:", o[3], "swap" if o[4] else "", f"turns={o[2]}")


if __name__ == "__main__":
    main()
