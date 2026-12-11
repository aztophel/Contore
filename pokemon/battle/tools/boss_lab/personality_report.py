from __future__ import annotations

import logging
import re
import sys
from dataclasses import replace

from pokemon.battle.ai import PRESETS, AIProfile
from pokemon.battle.ai.model import KIND_ATTACK, KIND_HAZARD, KIND_SETUP, KIND_AILMENT, move_info

from .world import build_engine, registries

from . import arena, teamgen


def fingerprint(name: str, pairs: int, foresight: float = 0.15) -> dict:
    logging.disable(logging.CRITICAL)
    wins = n = sw = setup = status = hazard = atk = 0
    for i in range(pairs):
        pair = teamgen.make_pair(f"pers:{i}")
        for swap in (False, True):
            prof = AIProfile.build(1.0, name, seed=i * 2 + swap)
            prof = replace(prof, personality=replace(prof.personality, foresight=foresight))
            moves = {m["species"]: {} for m in pair["ai_team"]}
            ai_team, op_team = pair["ai_team"], pair["player_team"]
            if swap:
                r = arena.run(ai_team, op_team, arena.ctrl_new(prof), arena.ctrl_legacy, seed=900 + i, keep_log=True)
                won = r.winner == "a"
            else:
                r = arena.run(op_team, ai_team, arena.ctrl_legacy, arena.ctrl_new(prof), seed=900 + i, keep_log=True)
                won = r.winner == "b"
            wins += won
            names = {m["species"]: {mv for mv in m["moves"]} for m in ai_team}

            reg = registries()
            for line in r.log:
                line = re.sub(r"\*\*", "", line).strip()
                m = re.match(r"(.+?) used (.+?)!", line)
                if m and m.group(1) in names:
                    slug = next((s for s in names[m.group(1)] if reg.moves.spec(s).display_name == m.group(2)), None)
                    if slug is None:
                        continue
                    n += 1
                    spec = reg.moves.spec(slug)
                    cat = spec.category.name.lower()
                    if cat == "status":
                        if slug in ("stealth-rock", "spikes", "toxic-spikes", "sticky-web"):
                            hazard += 1
                        elif spec.stat_changes and spec.target.name in ("USER",):
                            setup += 1
                        else:
                            status += 1
                    else:
                        atk += 1
                if re.match(r"(Boss|Player) sent out", line) and line.startswith("Boss") and swap is False:
                    sw += 1
                elif re.match(r"(Boss|Player) sent out", line) and line.startswith("Player") and swap is True:
                    sw += 1
    games = pairs * 2
    return dict(name=name, win=wins / games, switches=sw / games, attack=atk / max(n, 1), setup=setup / max(n, 1),
                status=status / max(n, 1), hazard=hazard / max(n, 1), moves=n / games)


if __name__ == "__main__":
    pairs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    print(f"{'preset':<14}{'win%':>6}{'sent-out/g':>11}{'attack%':>9}{'setup%':>8}{'status%':>9}{'hazard%':>9}")
    for name in PRESETS:
        f = fingerprint(name, pairs)
        print(f"{f['name']:<14}{f['win']:>6.0%}{f['switches']:>11.1f}{f['attack']:>9.0%}{f['setup']:>8.0%}"
              f"{f['status']:>9.0%}{f['hazard']:>9.0%}", flush=True)
