from __future__ import annotations

import re
from pathlib import Path

REPO_URL = "https://github.com/bamq/pokemon-sprites.git"

DEFAULT_FORM = {
    "squawkabilly": "squawkabilly-green-plumage",
    "ogerpon": "ogerpon-teal-mask"
}


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "").replace("é", "e")).strip("-")


class BamqSprites:
    def __init__(self, root: Path):
        self.root = root
        if not (root / "pokemon" / "regular").is_dir():
            raise RuntimeError(f"{root} does not look like a bamq/pokemon-sprites checkout")
        self._have = {
            (shiny, female): { p.stem for p in (root / "pokemon" / ("shiny" if shiny else "regular") / ("female" if female else "")).glob("*.png") }
            for shiny in (False, True) for female in (False, True)
        }

    def pokemon(self, species_name: str, form_slug: str | None, shiny: bool) -> Path | None:
        base = slugify(species_name)
        female = bool(form_slug and form_slug.endswith("-female"))
        key = base if (form_slug is None or female) else form_slug
        if form_slug is None:
            key = DEFAULT_FORM.get(base, base)
        if key not in self._have[(shiny, female)]:
            return None
        sub = Path("pokemon") / ("shiny" if shiny else "regular") / ("female" if female else "")
        return self.root / sub / f"{key}.png"
