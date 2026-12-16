from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .bamq import BamqSprites
from .images import disk_to_emoji, pixel_art_to_emoji
from .pokesprite import EXPLICIT, Pokesprite
from .spec import EmojiSpec, Missing, Source

DISK_SUFFIXES = (".png", ".gif", ".webp", ".jpg", ".jpeg")


@dataclass
class Resolver:
    pokesprite: Pokesprite
    emoji_dir: Path
    gen9: BamqSprites | None = None
    root: Path = Path(".")

    def _rel(self, path: Path) -> str:
        for base in (self.pokesprite.root, self.gen9.root if self.gen9 else None, self.root):
            try:
                return str(path.relative_to(base))
            except (ValueError, TypeError):
                continue
        return str(path)

    def _on_disk(self, name: str) -> Source | None:
        for suffix in DISK_SUFFIXES:
            candidate = self.emoji_dir / f"{name}{suffix}"
            if candidate.is_file():
                return Source("disk", self._rel(candidate), path=candidate)
        return None

    def resolve(self, spec: EmojiSpec) -> Source | Missing:
        if spec.pokemon is not None:
            return self._resolve_pokemon(spec)
        if hit := self.pokesprite.named(spec.name):
            return Source("pokesprite", self._rel(hit), path=hit, crop=spec.name in EXPLICIT)
        if source := self._on_disk(spec.name):
            return source
        return Missing(f"no pokesprite icon and no file at {self._rel(self.emoji_dir)}/{spec.name}.png")

    def _resolve_pokemon(self, spec: EmojiSpec) -> Source | Missing:
        key = spec.pokemon
        lookups = [("pokesprite", lambda form: self.pokesprite.pokemon(key.species_id, form, key.shiny))]
        if self.gen9:
            lookups.append(("bamq", lambda form: self.gen9.pokemon(key.species_name, form, key.shiny)))
        for kind, lookup in lookups:
            if hit := lookup(key.form_slug):
                return Source(kind, self._rel(hit), path=hit, crop=True)
        if key.form_slug and (source := self._on_disk(spec.name)):
            return source
        if key.form_slug and any(lookup(None) for _, lookup in lookups):
            return Missing("no distinct icon; bot falls back to the base emoji", optional=True)
        return Missing("no icon in pokesprite or bamq/pokemon-sprites")

    def load(self, source: Source) -> tuple[bytes, bool]:
        if source.kind == "disk":
            return disk_to_emoji(source.path.read_bytes())
        return pixel_art_to_emoji(source.path.read_bytes(), crop=source.crop), False
