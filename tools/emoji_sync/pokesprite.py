from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

REPO_URL = "https://github.com/msikma/pokesprite.git"

POKEMON_DIR = "pokemon-gen8"
MEGA_ICON = "icons/pokemon/mega.png"
EGG_ICON = f"{POKEMON_DIR}/egg.png"
MANAPHY_EGG_ICON = f"{POKEMON_DIR}/egg-manaphy.png"
ITEM_DIR = "items-outline"
TYPE_DIR = "misc/types/gen8"

EXPLICIT: dict[str, str] = {
    "mega_o": MEGA_ICON,
    "egg": EGG_ICON,
    "egg_manaphy": MANAPHY_EGG_ICON
}

SUFFIX_CATEGORIES = { "ball": "_ball", "plate": "_plate", "berry": "_berry", "incense": "_incense", "gem": "_gem", "memory": "_memory" }
NON_PLAIN_CATEGORIES = { "ball", "plate", "berry", "incense", "gem", "memory", "tm", "tr" }
VARIANT_CATEGORIES = { "z-crystals": "--bag" }


def ensure_checkout(cache_dir: Path, *, refresh: bool = False, url: str = REPO_URL) -> Path:
    if (cache_dir / ".git").is_dir():
        if refresh:
            subprocess.run(["git", "-C", str(cache_dir), "pull", "--ff-only", "--depth", "1", "-q"], check=True)
        return cache_dir
    if shutil.which("git") is None:
        raise RuntimeError("git is required to fetch the sprite repos; install it or pass --pokesprite-dir / --gen9-dir")
    cache_dir.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--depth", "1", "-q", url, str(cache_dir)], check=True)
    return cache_dir


class Pokesprite:
    def __init__(self, root: Path):
        self.root = root
        if not (root / POKEMON_DIR).is_dir():
            raise RuntimeError(f"{root} does not look like a pokesprite checkout (no {POKEMON_DIR}/)")
        self._mons = {
            shiny: {p.stem for p in (root / POKEMON_DIR / ("shiny" if shiny else "regular")).glob("*.png")}
            for shiny in (False, True)
        }
        meta = json.loads((root / "data" / "pokemon.json").read_text(encoding="utf-8"))
        self._base_slug: dict[int, str] = {}
        self._alias: dict[tuple[str, str], str] = {}
        for key, entry in meta.items():
            if not entry:
                continue
            slug = entry["slug"]["eng"]
            self._base_slug[int(key)] = slug
            for form, info in (entry.get("gen-8", {}).get("forms") or {}).items():
                if info.get("is_alias_of") and info["is_alias_of"] != "$":
                    self._alias[(slug, form)] = info["is_alias_of"]
        self._items: dict[str, Path] = {}
        self._categories: dict[str, Path] = {}
        for cat in sorted((root / ITEM_DIR).iterdir()):
            if not cat.is_dir():
                continue
            for png in sorted(cat.glob("*.png")):
                self._categories[f"{cat.name}/{png.stem}"] = png
                if cat.name in VARIANT_CATEGORIES:
                    variant = VARIANT_CATEGORIES[cat.name]
                    if png.stem.endswith(variant):
                        self._items.setdefault(png.stem[: -len(variant)], png)
                elif cat.name not in NON_PLAIN_CATEGORIES:
                    self._items.setdefault(png.stem, png)

    def pokemon(self, species_id: int, form_slug: str | None, shiny: bool) -> Path | None:
        base = self._base_slug.get(species_id)
        if base is None:
            return None
        have = self._mons[shiny]
        key = base
        if form_slug:
            tokens = form_slug.split("-")
            key = None
            for i in range(1, len(tokens)):
                rest = "-".join(tokens[i:])
                rest = self._alias.get((base, rest), rest)
                if f"{base}-{rest}" in have:
                    key = f"{base}-{rest}"
                    break
            if key is None:
                return None
        if key not in have:
            return None
        return self.root / POKEMON_DIR / ("shiny" if shiny else "regular") / f"{key}.png"

    def named(self, name: str) -> Path | None:
        if name in EXPLICIT:
            path = self.root / EXPLICIT[name]
            return path if path.is_file() else None
        slug = name.replace("_", "-")
        if name.startswith("type_"):
            path = self.root / TYPE_DIR / f"{name[5:]}.png"
            return path if path.is_file() else None
        if name.startswith("tm_"):
            return self._categories.get(f"tm/{name[3:]}")
        for cat, suffix in SUFFIX_CATEGORIES.items():
            if name.endswith(suffix) and (hit := self._categories.get(f"{cat}/{slug[: -len(suffix)]}")):
                return hit
        return self._items.get(slug)
