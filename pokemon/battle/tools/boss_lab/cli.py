"""
    python -m pokemon.battle.tools.boss_lab round new [--goodness 1.0] [--personality random] [--seed N]   # 3 fresh team pairs
    python -m pokemon.battle.tools.boss_lab round status                                                   # results + verdict
    python -m pokemon.battle.tools.boss_lab show   [B]       # teams for battle B (your team in full, boss team preview)
    python -m pokemon.battle.tools.boss_lab state  [B]       # current position + numbered options
    python -m pokemon.battle.tools.boss_lab act    B 1 [3 ...]   # play option number(s) (or "move earthquake" / "switch Skarmory")
    python -m pokemon.battle.tools.boss_lab play   [B]       # interactive session in one process
    python -m pokemon.battle.tools.boss_lab analyze B        # after the battle: what the boss thought each turn

A round is "satisfactory" only if the boss wins all three of its battles.  Every new round uses three brand-new pairs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import time

from pokemon.battle import ai as boss_ai
from pokemon.battle.ai.model import snapshot

from . import teamgen
from .session import LAB_DIR, Battle, Live, clean

ROUNDS = LAB_DIR / "rounds"


def latest_round() -> int | None:
    nums = [int(m.group(1)) for p in ROUNDS.glob("round_*_battle_1.json") if (m := re.search(r"round_(\d+)_", p.name))] \
        if ROUNDS.exists() else []
    return max(nums) if nums else None


def new_round(goodness: float, personality: str, seed: int | None, verify: bool = True) -> int:
    n = (latest_round() or 0) + 1
    base_seed = seed if seed is not None else random.SystemRandom().randrange(10 ** 6)
    if verify:
        from .fairness import make_fair_pair
        pairs = []
        for i in range(3):
            print(f"  building pair {i + 1}/3 (verifying fairness with AI-vs-AI mirror games)...", flush=True)
            pairs.append(make_fair_pair(f"boss-lab:{n}-{base_seed}:{i}"))
    else:
        pairs = teamgen.make_round(f"{n}-{base_seed}")
    for i, pair in enumerate(pairs, 1):
        cfg = {"goodness": goodness, "personality": personality, "seed": base_seed * 10 + i}
        pers = boss_ai.parse_personality(personality, random.Random(cfg["seed"]))
        cfg["personality"] = pers.to_text()
        Battle(n, i, pair, cfg, seed=base_seed * 100 + i).save()
    return n


def round_status(n: int) -> dict:
    res = {}
    for i in (1, 2, 3):
        try:
            b = Battle.load(n, i)
        except FileNotFoundError:
            continue
        res[i] = b
    return res


def print_status(n: int) -> None:
    battles = round_status(n)
    print(f"=== Round {n} ===")
    wins = 0
    for i, b in battles.items():
        state = "in progress" if not b.finished else ("BOSS WON" if b.winner == "boss" else
                                                      "player won" if b.winner == "player" else "draw")
        wins += b.finished and b.winner == "boss"
        print(f" battle {i}: {state:<12} boss={b.pair['ai_archetype']:<14} player={b.pair['player_archetype']:<14}"
              f" turns~{len(b.log) // 2}")
    done = all(b.finished for b in battles.values()) and len(battles) == 3
    if done:
        print("VERDICT:", "SATISFACTORY - boss won 3/3" if wins == 3 else f"NOT satisfactory - boss won {wins}/3")
    else:
        print(f"VERDICT: pending ({wins} boss wins so far)")


BOOST_NAMES = ("Atk", "Def", "SpA", "SpD", "Spe", "Acc", "Eva")


def hp_bar(frac: float, width: int = 12) -> str:
    n = max(0, min(width, round(frac * width)))
    return "[" + "#" * n + "." * (width - n) + "]"


def mon_line(m, *, exact: bool) -> str:
    st = f" {m.status.upper()[:3]}" if m.status else ""
    hp = f"{m.hp}/{m.maxhp}" if exact else f"{round(100 * m.hp / m.maxhp)}%"
    return f"{m.name} {hp_bar(m.hp / m.maxhp)} {hp}{st}"


def boosts_text(m) -> str:
    parts = [f"{BOOST_NAMES[i]}{v:+d}" for i, v in enumerate(m.boosts) if v]
    return " ".join(parts)


def revealed_moves(live: Live) -> dict[str, list[str]]:
    seen: dict[str, list[str]] = {}
    pat = re.compile(r"^(.+?) used (.+?)!")
    for turn in live.turn_logs:
        for line in turn:
            m = pat.match(line.strip())
            if m:
                who = re.sub(r"^(The opposing |Boss's |Foe )", "", m.group(1)).strip()
                seen.setdefault(who, [])
                if m.group(2) not in seen[who]:
                    seen[who].append(m.group(2))
    return seen


def render_state(live: Live, b: Battle, *, show_last: bool = True) -> str:
    e = live.eng
    out: list[str] = []
    if show_last and live.turn_logs:
        out.append("--- last turn ---")
        out.extend("  " + ln for ln in live.recent_log() if ln.strip())
    out.append(f"=== Round {b.round_no} / Battle {b.number} / turn {e.turn_number} ===")
    if e.is_over:
        w = e.winner
        out.append("BATTLE OVER - " + ("you win!" if w is live.player else "the boss wins." if w is live.boss else "draw"))
    st, handles = snapshot(e, live.player, live.boss)
    me_side, foe_side = st.sides
    seen = revealed_moves(live)
    foe = foe_side.active
    fb = handles[(1, foe_side.act)]
    if foe.hp > 0:
        out.append(f"BOSS    : {mon_line(foe, exact=False)}  [{'/'.join(foe.types)}]"
                   + (f"  {boosts_text(foe)}" if any(foe.boosts) else ""))
        mv = seen.get(foe.name)
        if mv:
            out.append(f"          moves seen: {', '.join(mv)}")
    out.append("boss team: " + " | ".join(
        (f"{m.name} {round(100 * m.hp / m.maxhp)}%" + (f" {m.status[:3].upper()}" if m.status else "")) if m.hp > 0
        else f"{m.name} x" for m in foe_side.mons))
    me = me_side.active
    if me.hp > 0:
        out.append(f"YOU     : {mon_line(me, exact=True)}  [{'/'.join(me.types)}] ability={me.ability} item={me.item or '-'}"
                   + (f"  {boosts_text(me)}" if any(me.boosts) else ""))
        out.append("          stats: " + " ".join(f"{k}{v}" for k, v in zip(("Atk", "Def", "SpA", "SpD", "Spe"), me.stats)))
    out.append("your bench: " + " | ".join(
        f"{m.name} {m.hp}/{m.maxhp}" + (f" {m.status[:3].upper()}" if m.status else "")
        for i, m in enumerate(me_side.mons) if i != me_side.act and m.hp > 0) + (
        "  (fainted: " + ", ".join(m.name for m in me_side.mons if m.hp <= 0) + ")" if any(m.hp <= 0 for m in me_side.mons) else ""))
    field_bits = []
    if st.weather:
        field_bits.append(f"weather={st.weather}({st.wturns})")
    if st.troom:
        field_bits.append(f"trick-room({st.troom})")
    if st.terrain:
        field_bits.append(f"terrain={st.terrain}")
    for label, sd in (("your side", me_side), ("boss side", foe_side)):
        bits = []
        if sd.rocks:
            bits.append("rocks")
        if sd.spikes:
            bits.append(f"spikes x{sd.spikes}")
        if sd.tspikes:
            bits.append(f"toxic-spikes x{sd.tspikes}")
        if sd.web:
            bits.append("web")
        for nm, v in (("reflect", sd.reflect), ("light-screen", sd.lscreen), ("aurora-veil", sd.veil), ("tailwind", sd.tailwind)):
            if v:
                bits.append(f"{nm}({v})")
        if bits:
            field_bits.append(f"{label}: " + ", ".join(bits))
    if field_bits:
        out.append("field: " + "; ".join(field_bits))
    if not e.is_over and live.player_must_act():
        opts = live.options()
        out.append("--- your options ---" + ("  (replacement required)" if e.is_awaiting_replacement(live.player) else ""))
        for n, (kind, label, arg) in enumerate(opts, 1):
            if kind == "move":
                slot = next((s for s in me_side.active.moves if s.slug == arg), None)
                if slot is not None:
                    pp = me_side.active.pp[me_side.active.moves.index(slot)]
                    cat = ("phys", "spec", "status")[slot.cat]
                    bp = f" bp{slot.bp}" if slot.bp else ""
                    acc = "" if slot.never_miss else f" acc{round(slot.acc * 100)}"
                    out.append(f"  {n}. {slot.name:<15} {slot.type:<8} {cat}{bp}{acc} pp{pp}")
                else:
                    out.append(f"  {n}. {label}")
            else:
                m = me_side.mons[arg]
                out.append(f"  {n}. switch -> {m.name} {m.hp}/{m.maxhp}{' ' + m.status[:3].upper() if m.status else ''}"
                           f" [{'/'.join(m.types)}] {m.ability}/{m.item or '-'}")
    return "\n".join(out)


def render_teams(b: Battle, reveal: bool = False) -> str:
    out = [f"Round {b.round_no} / Battle {b.number}   boss personality: "
           + (b.profile_cfg['personality'] if reveal else "(hidden)")]
    out.append(f"YOUR TEAM ({b.pair['player_archetype']}):")
    out.append(teamgen.describe_team(b.pair["player_team"]))
    if reveal:
        out.append(f"BOSS TEAM ({b.pair['ai_archetype']}, goodness {b.profile_cfg['goodness']}):")
        out.append(teamgen.describe_team(b.pair["ai_team"]))
    else:
        out.append("BOSS TEAM (preview): " + ", ".join(m["species"] for m in b.pair["ai_team"]))
    out.append("Level 100 all round. Lead = first listed.")
    return "\n".join(out)


def parse_choice(live: Live, tokens: list[str]) -> tuple[str, object]:
    opts = live.options()
    text = " ".join(tokens).strip().lower()
    if text.isdigit():
        n = int(text)
        if not 1 <= n <= len(opts):
            raise ValueError(f"option {n} out of range 1..{len(opts)}")
        k, _, arg = opts[n - 1]
        return k, arg
    m = re.match(r"(move|switch)\s+(.+)", text)
    if m:
        kind, rest = m.group(1), m.group(2).strip()
        for k, label, arg in opts:
            if k != kind:
                continue
            names = {str(label).lower(), str(arg).lower(), str(label).lower().replace(" ", "-")}
            if kind == "switch":
                names.add(live.player.roster[arg].name.lower())
            if rest in names or rest.replace(" ", "-") in names:
                return k, arg
        raise ValueError(f"no such option: {text}")
    raise ValueError("use an option number, 'move <name>' or 'switch <name>'")


async def do_acts(b: Battle, choices: list[str], *, quiet=False) -> Live:
    live = await Live(b).rebuild()
    for ch in choices:
        if live.over or not live.player_must_act():
            break
        kind, arg = parse_choice(live, ch.split())
        await live.submit_player(kind, arg)
        b.save()
        if not quiet and len(choices) > 1 and live.turn_logs:
            print("\n".join("  " + ln for ln in live.turn_logs[-1] if ln.strip()))
            print("  ...")
    b.save()
    return live


def pick_battle(args, default_unfinished=True) -> Battle:
    n = args.round or latest_round()
    if n is None:
        sys.exit("no round yet: run `round new` first")
    num = getattr(args, "battle", None)
    if num is None:
        for i in (1, 2, 3):
            b = Battle.load(n, i)
            if not b.finished:
                return b
        num = 1
    return Battle.load(n, int(num))


async def cmd_state(args) -> None:
    b = pick_battle(args)
    live = await Live(b).rebuild()
    if not live.turn_logs and not b.log:
        print(render_teams(b))
        print()
    print(render_state(live, b))


async def cmd_act(args) -> None:
    b = pick_battle(args)
    ch = args.choices
    choices = [" ".join(ch)] if ch[0].lower() in ("move", "switch") else list(ch)
    live = await do_acts(b, choices)
    print(render_state(live, b))
    if b.finished:
        print()
        print_status(b.round_no)


async def cmd_play(args) -> None:
    b = pick_battle(args)
    live = await Live(b).rebuild()
    print(render_teams(b))
    while True:
        print()
        print(render_state(live, b))
        if live.over:
            break
        try:
            line = input("\nyour choice (number | move X | switch X | quit)> ").strip()
        except EOFError:
            break
        if line in ("q", "quit", "exit"):
            break
        try:
            kind, arg = parse_choice(live, line.split())
        except ValueError as ex:
            print("  !", ex)
            continue
        await live.submit_player(kind, arg)
        b.save()
    print_status(b.round_no)


def cmd_analyze(args) -> None:
    b = pick_battle(args)
    print(f"Round {b.round_no} battle {b.number}: boss {b.profile_cfg['personality']} goodness={b.profile_cfg['goodness']}")
    print(render_teams(b, reveal=True))
    print()
    for note in b.ai_notes:
        opts = ", ".join(f"{n}:{v:+.2f}" for n, v in sorted(note["options"], key=lambda x: -x[1])[:5])
        print(f"[{note['n']:>3}] {note['kind']:<11} -> {note['chosen']:<24} d{note['depth']} "
              f"{note['secs']}s v={note['value']:+.2f} | {opts}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="boss_lab")
    ap.add_argument("--round", type=int, default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("round")
    rs = r.add_subparsers(dest="rcmd", required=True)
    rn = rs.add_parser("new")
    rn.add_argument("--goodness", type=float, default=1.0)
    rn.add_argument("--personality", default="random")
    rn.add_argument("--seed", type=int, default=None)
    rn.add_argument("--no-verify", action="store_true", help="skip the AI-vs-AI fairness check of each pair")
    rs.add_parser("status")
    sh = sub.add_parser("show")
    sh.add_argument("battle", nargs="?")
    sh.add_argument("--reveal", action="store_true")
    for name in ("state", "play", "analyze"):
        p = sub.add_parser(name)
        p.add_argument("battle", nargs="?")
    ac = sub.add_parser("act")
    ac.add_argument("battle")
    ac.add_argument("choices", nargs="+")
    args = ap.parse_args(argv)
    if args.cmd == "round":
        if args.rcmd == "new":
            n = new_round(args.goodness, args.personality, args.seed, verify=not args.no_verify)
            print(f"Created round {n}: three fresh team pairs (boss goodness={args.goodness}).")
            print_status(n)
        else:
            n = args.round or latest_round()
            if n is None:
                sys.exit("no rounds yet")
            print_status(n)
    elif args.cmd == "show":
        b = pick_battle(args)
        print(render_teams(b, reveal=args.reveal))
    elif args.cmd == "state":
        asyncio.run(cmd_state(args))
    elif args.cmd == "act":
        asyncio.run(cmd_act(args))
    elif args.cmd == "play":
        asyncio.run(cmd_play(args))
    elif args.cmd == "analyze":
        cmd_analyze(args)


if __name__ == "__main__":
    main()
