from __future__ import annotations

import argparse
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .card import CARD_DIR, MAX_PERCENT, card_path, write_card


def _parse_percents(text: str) -> list[int]:
    out: list[int] = []
    for part in text.split(","):
        lo, _, hi = part.strip().partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    if not all(0 <= p <= MAX_PERCENT for p in out):
        raise argparse.ArgumentTypeError(f"percentages must be between 0 and {MAX_PERCENT}")
    return sorted(set(out))


def _render(args: tuple[int, str]) -> int:
    percent, directory = args
    write_card(percent, Path(directory))
    return percent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.ship_card", description=__doc__)
    ap.add_argument("percents", nargs="?", type=_parse_percents, default=list(range(MAX_PERCENT + 1)), help="which cards to build, e.g. 0-100 (default) or 5,40-60")
    ap.add_argument("--out", type=Path, default=CARD_DIR, help=f"output directory (default: {CARD_DIR})")
    ap.add_argument("--force", action="store_true", help="rebuild cards that already exist")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="worker processes (default: all cores)")
    args = ap.parse_args(argv)

    todo = [p for p in args.percents if args.force or not card_path(p, args.out).exists()]
    if not todo:
        print(f"nothing to do, all {len(args.percents)} cards already exist in {args.out}")
        return 0

    start = time.perf_counter()
    jobs = max(1, min(args.jobs, len(todo)))
    print(f"rendering {len(todo)} card(s) into {args.out} with {jobs} worker(s)")
    with ProcessPoolExecutor(jobs) as pool:
        for done, percent in enumerate(pool.map(_render, [(p, str(args.out)) for p in todo]), 1):
            print(f"[{done}/{len(todo)}] {percent}.png")
    print(f"done in {time.perf_counter() - start:.1f}s")
    return 0
