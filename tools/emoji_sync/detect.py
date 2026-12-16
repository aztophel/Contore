from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.emoji import emoji_name

from .spec import EmojiSpec, PokemonKey

LITERAL_RE = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{15,22})>")
NAME_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")
NAMED_RE = re.compile(r"""["']emoji_name["']\s*:\s*["']([A-Za-z0-9_]{2,32})["']""")

SKIP_DIRS = { "__pycache__", ".git", ".venv", "venv", "env", "node_modules", "docs", "logs", "tests", ".emoji_cache", ".pokeapi_cache", "emoji_sync" }
TEXT_SUFFIXES = { ".py", ".hyl" }

RUNTIME_NAMED = { "egg": "pokemon/commands/display.py (load_pokemon_emojis)" }


@dataclass
class Detection:
    specs: dict[str, EmojiSpec] = field(default_factory=dict)
    collisions: list[str] = field(default_factory=list)
    conflicting_ids: dict[str, set[int]] = field(default_factory=dict)

    def add(self, spec: EmojiSpec) -> None:
        have = self.specs.get(spec.name)
        if have is None:
            self.specs[spec.name] = spec
            return
        have.refs |= spec.refs
        have.legacy_ids |= spec.legacy_ids
        have.animated = have.animated or spec.animated
        if spec.group == "literal" and have.group != "literal":
            have.group, have.pokemon = "literal", None

    def ordered(self) -> list[EmojiSpec]:
        return sorted(self.specs.values(), key=lambda s: s.sort_key)


@dataclass(frozen=True)
class Literal:
    file: Path
    name: str
    id: int
    animated: bool
    span: tuple[int, int]


def iter_source_files(root: Path):
    for path in sorted(root.rglob("*")):
        if path.suffix not in TEXT_SUFFIXES or not path.is_file():
            continue
        if SKIP_DIRS & set(path.relative_to(root).parts[:-1]):
            continue
        yield path


def _char_offset(text: str, line_starts: list[int], lineno: int, byte_col: int) -> int:
    line_start = line_starts[lineno - 1]
    line_end = line_starts[lineno] if lineno < len(line_starts) else len(text)
    return line_start + len(text[line_start:line_end].encode("utf-8")[:byte_col].decode("utf-8", "ignore"))


def _const(node: ast.AST | None, kind: type):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, kind) else None


def find_literals(path: Path) -> list[Literal]:
    text = path.read_bytes().decode("utf-8")
    found = [Literal(path, m.group(2), int(m.group(3)), bool(m.group(1)), m.span(3))
             for m in LITERAL_RE.finditer(text)]
    if path.suffix != ".py":
        return found

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return found
    starts = [0]
    for line in text.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))

    def id_span(node: ast.Constant) -> tuple[int, int]:
        return (_char_offset(text, starts, node.lineno, node.col_offset),
                _char_offset(text, starts, node.end_lineno, node.end_col_offset))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "PartialEmoji":
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            name, eid = _const(kw.get("name"), str), kw.get("id")
            if name and NAME_RE.match(name) and _const(eid, int):
                found.append(Literal(path, name, eid.value, bool(_const(kw.get("animated"), bool)), id_span(eid)))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Dict):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "EMOJI_IDS" for t in targets):
                for k, v in zip(node.value.keys, node.value.values):
                    if _const(k, str) and NAME_RE.match(k.value) and _const(v, int):
                        found.append(Literal(path, k.value, v.value, False, id_span(v)))
    return found


def scan_literals(root: Path) -> list[Literal]:
    return [lit for path in iter_source_files(root) for lit in find_literals(path)]


def detect(root: Path, *, include_species: bool = True) -> Detection:
    det = Detection()
    ids_by_name: dict[str, set[int]] = {}

    for lit in scan_literals(root):
        ids_by_name.setdefault(lit.name, set()).add(lit.id)
        det.add(EmojiSpec(lit.name, "literal", refs={str(lit.file.relative_to(root))}, legacy_ids={lit.id}, animated=lit.animated))
    det.conflicting_ids = { n: ids for n, ids in ids_by_name.items() if len(ids) > 1 }

    for name, ref in RUNTIME_NAMED.items():
        det.add(EmojiSpec(name, "literal", refs={ref}))
    for path in iter_source_files(root):
        if path.suffix == ".py":
            for name in NAMED_RE.findall(path.read_text(encoding="utf-8")):
                det.add(EmojiSpec(name, "literal", refs={str(path.relative_to(root))}))

    if include_species:
        _add_species(det, root / "data" / "pokedex.json")
    return det


def _add_species(det: Detection, pokedex_path: Path) -> None:
    owners: dict[str, str] = {}
    for sp in json.loads(pokedex_path.read_text(encoding="utf-8")):
        sid, sname = sp["id"], sp["name"]
        mega_slugs = {f["slug"] for f in sp.get("mega_forms", ())}
        for slug in (None, *(f["slug"] for f in sp.get("forms", ())), *sorted(mega_slugs)):
            base = slug or sname
            for shiny in (False, True):
                name = emoji_name(("s_" if shiny else "") + base)
                label = f"{sname} ({slug or 'base'}{', shiny' if shiny else ''})"
                if name in owners and name not in det.specs:
                    det.collisions.append(f"{name!r}: {owners[name]} vs {label}")
                    continue
                if name in det.specs and name not in owners:
                    det.collisions.append(f"{name!r}: hardcoded emoji vs {label}")
                    continue
                owners[name] = label
                kind = "mega" if slug in mega_slugs else "form"
                group = (f"shiny_{kind}" if shiny else kind) if slug else ("shiny" if shiny else "species")
                det.add(EmojiSpec(name, group, order=sid, refs={"data/pokedex.json"}, pokemon=PokemonKey(sid, sname, slug, shiny)))
