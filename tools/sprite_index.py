from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "sprite_files.json"
FOLDERS = [
    ("artwork_shiny", r"^other/official-artwork/shiny/([^/]+)\.png$"),
    ("artwork", r"^other/official-artwork/([^/]+)\.png$"),
    ("back_shiny", r"^back/shiny/([^/]+)\.png$"),
    ("back", r"^back/([^/]+)\.png$"),
    ("shiny", r"^shiny/([^/]+)\.png$"),
    ("sprite", r"^([^/]+)\.png$")
]


def main(checkout: Path) -> None:
    listing = subprocess.run(
        ["git", "-C", str(checkout), "ls-tree", "-r", "--name-only", "HEAD", "sprites/pokemon"],
        check=True, capture_output=True, text=True
    ).stdout.splitlines()

    index: dict[str, set[str]] = { kind: set() for kind, _ in FOLDERS }
    for line in listing:
        path = line.removeprefix("sprites/pokemon/")
        for kind, pattern in FOLDERS:
            if match := re.match(pattern, path):
                stem = match.group(1)
                if re.match(r"^\d+(-.+)?$", stem) and not (stem.isdigit() and int(stem) <= 1025):
                    index[kind].add(stem)
                break
    key = lambda s: (int(re.match(r"\d+", s).group()), s)
    OUT.write_text(json.dumps({ k: sorted(v, key=key) for k, v in index.items() }, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({sum(map(len, index.values()))} stems)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
