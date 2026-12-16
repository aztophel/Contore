from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

import config
from core.emoji import EMOJI_SERVER_PREFIX

from . import discord_ops, rewrite, state
from .detect import Detection, detect
from .plan import Plan, make_plan
from .pokesprite import Pokesprite, ensure_checkout
from .bamq import REPO_URL as BAMQ_URL, BamqSprites
from .sources import Resolver
from .spec import Missing

ROOT = Path(__file__).resolve().parents[2]
SLOTS_PER_SERVER = 50


def add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--root", type=Path, default=ROOT, help="Contore checkout to scan (default: this one)")
    p.add_argument("--emoji-dir", type=Path, help="folder of hand-made emojis, <name>.png (default: data/emojis)")
    p.add_argument("--cache-dir", type=Path, help="download cache (default: .emoji_cache)")
    p.add_argument("--pokesprite-dir", type=Path, help="use this pokesprite checkout instead of cloning one")
    p.add_argument("--refresh-pokesprite", action="store_true", help="git pull the cached sprite repo clones")
    p.add_argument("--skip-groups", nargs="*", default=[], choices=["form", "shiny_form", "mega", "shiny_mega", "shiny", "species", "literal"], help="don't sync these groups")
    p.add_argument("--server-prefix", default=EMOJI_SERVER_PREFIX, help="name prefix that marks an emoji server")
    p.add_argument("--gen9-dir", type=Path, help="use this bamq/pokemon-sprites checkout instead of cloning one")


def build(args) -> tuple[Detection, Resolver]:
    root = args.root.resolve()
    cache = (args.cache_dir or root / ".emoji_cache").resolve()
    checkout = args.pokesprite_dir or ensure_checkout(cache / "pokesprite", refresh=args.refresh_pokesprite)
    gen9 = args.gen9_dir or ensure_checkout(cache / "pokemon-sprites", refresh=args.refresh_pokesprite, url=BAMQ_URL)
    det = detect(root)
    for name in [n for n, sp in det.specs.items() if sp.group in args.skip_groups]:
        del det.specs[name]
    resolver = Resolver(Pokesprite(checkout), (args.emoji_dir or root / "data" / "emojis").resolve(), gen9=BamqSprites(gen9), root=root)
    return det, resolver


def summarize(det: Detection, resolver: Resolver) -> list:
    pairs = [(s, resolver.resolve(s)) for s in det.ordered()]
    counts: Counter = Counter()
    for spec, res in pairs:
        counts[(spec.group, "optional" if isinstance(res, Missing) and res.optional else "MISSING" if isinstance(res, Missing) else res.kind)] += 1
    print(f"Contore needs {len(pairs)} emojis:")
    for (group, kind), n in sorted(counts.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        print(f"  {group:<11} {kind:<10} {n:>5}")
    for spec, res in pairs:
        if isinstance(res, Missing) and not res.optional and spec.pokemon is None:
            print(f"  missing: {spec.name:<22} {res.reason}")
    gaps = [s for s, r in pairs if isinstance(r, Missing) and not r.optional and s.pokemon is not None]
    if gaps:
        print(f"  missing: {len(gaps)} Pokémon icons, e.g. {gaps[0].name} ({gaps[0].pokemon.species_name}): "
              f"{next(r for s, r in pairs if s is gaps[0]).reason}")
    for line in det.collisions:
        print(f"  name collision: {line}")
    for name, ids in det.conflicting_ids.items():
        print(f"  {name} is hardcoded with several ids: {sorted(ids)}")
    return pairs


def print_plan(plan: Plan, inv: discord_ops.Inventory, prefix: str) -> None:
    print(f"\nApplication emojis: {len(inv.app_emojis)}/2000.  Emoji servers found: {len(inv.servers)}"
          f"  (free static slots: {sum(s.static_free for s in inv.servers)})")
    for gid in inv.unreachable:
        print(f"  emoji server {gid} (EMOJI_GUILD_IDS): cannot read it; is Contore in it?")
    print(f"Already present: {len(plan.present)}   To upload now: {len(plan.uploads)}   "
          f"No slot left: {len(plan.overflow)}   No image available: {len(plan.unavailable)}")
    if plan.overflow:
        need = plan.servers_needed(SLOTS_PER_SERVER)
        print(f"\nNot enough room for {len(plan.overflow)} emojis -> create {need} more server(s) by hand, named "
              f"'{prefix} <number>' (50 emoji slots each), then add Contore to each.")
        print("  Alternatively, rerun with --skip-groups form shiny_form mega shiny_mega (those fall back to the base emoji).")


def contore_token() -> str:
    if not config.DISCORD_TOKEN:
        sys.exit("DISCORD_TOKEN is not set (it is read from .env)")
    return config.DISCORD_TOKEN


def cmd_detect(args) -> int:
    det, resolver = build(args)
    summarize(det, resolver)
    return 0


def cmd_export(args) -> int:
    det, resolver = build(args)
    args.out.mkdir(parents=True, exist_ok=True)
    wanted = args.names
    written = 0
    for spec in det.ordered():
        if wanted and not any(spec.name == w or spec.name.startswith(w) for w in wanted):
            continue
        res = resolver.resolve(spec)
        if isinstance(res, Missing):
            continue
        data, animated = resolver.load(res)
        (args.out / f"{spec.name}.{'gif' if animated else 'png'}").write_bytes(data)
        written += 1
        if args.limit and written >= args.limit:
            break
    print(f"wrote {written} files to {args.out}")
    return 0


async def run_sync(args, *, dry_run: bool) -> int:
    det, resolver = build(args)
    specs = det.ordered()
    summarize(det, resolver)
    client = await discord_ops.connect(contore_token())
    try:
        inv = await discord_ops.read_inventory(client, args.server_prefix)
        plan = make_plan(specs, resolver.resolve, set(inv.by_name()), inv.targets(), limit=args.limit)
        print_plan(plan, inv, args.server_prefix)
        if dry_run:
            return 0
        result = await discord_ops.upload(client, inv, plan, resolver.load)
        print(f"\nUploaded {len(result.uploaded)}, failed {len(result.failed)}, "
              f"left without a slot {len(result.stranded)}")
        for name, why in result.failed:
            print(f"  failed {name}: {why}")
        if result.retry_in is not None:
            print(f"Discord is rate limiting emoji uploads; run sync again in about {discord_ops.fmt_wait(result.retry_in)}.")

        known = inv.by_name()
        known.update({name: (where, emoji) for name, emoji, where in result.uploaded})
        manifest = {name: {"id": emoji.id, "animated": emoji.animated, "where": str(where)}
                    for name, (where, emoji) in known.items() if name in det.specs}
        path = args.root.resolve() / "data" / "emoji_manifest.json"
        state.save_manifest(path, manifest)
        print(f"Wrote {path.relative_to(args.root.resolve())} ({len(manifest)} emojis). "
              f"Next: `python -m tools.emoji_sync rewrite-ids` to update ids hardcoded in the source.")
        return 1 if result.failed or result.stranded else 0
    finally:
        await client.close()


def cmd_rewrite(args) -> int:
    root = args.root.resolve()
    manifest = state.load_manifest(root / "data" / "emoji_manifest.json")
    edits, unknown = rewrite.plan_edits(root, manifest)
    files = sorted({str(e.file.relative_to(root)) for e in edits})
    print(f"{len(edits)} hardcoded id(s) out of date across {len(files)} file(s)")
    for e in edits[:15]:
        print(f"  {e.file.relative_to(root)}: {e.name} {e.old} -> {e.new}")
    if len(edits) > 15:
        print(f"  ... and {len(edits) - 15} more")
    if unknown:
        print(f"{len(unknown)} emoji name(s) in the source are not in the manifest and were left alone: "
              f"{', '.join(sorted(unknown)[:12])}{'...' if len(unknown) > 12 else ''}")
    if args.apply:
        rewrite.apply_edits(edits)
        print("applied")
    elif edits:
        print("dry run; add --apply to write the changes")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.emoji_sync", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("detect", help="list every emoji Contore needs and where its image comes from (offline)")
    add_common(p)
    p.set_defaults(fn=cmd_detect)

    p = sub.add_parser("export", help="write the processed images to a folder so you can look at them")
    add_common(p)
    p.add_argument("out", type=Path)
    p.add_argument("names", nargs="*", help="only these emoji names / prefixes")
    p.add_argument("--limit", type=int)
    p.set_defaults(fn=cmd_export)

    for name, helptext, dry in (
        ("status", "show what is uploaded, what is missing and how many servers are needed", True),
        ("sync", "upload every missing emoji (application list first, then emoji servers)", False)
    ):
        p = sub.add_parser(name, help=helptext)
        add_common(p)
        p.add_argument("--limit", type=int, help="upload at most this many")
        if not dry:
            p.add_argument("--dry-run", action="store_true")
        p.set_defaults(fn=lambda a, d=dry: asyncio.run(run_sync(a, dry_run=d or getattr(a, "dry_run", False))))

    p = sub.add_parser("rewrite-ids", help="update ids hardcoded in the source to the uploaded emojis")
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    p.set_defaults(fn=cmd_rewrite)

    args = parser.parse_args(argv)
    return args.fn(args)
