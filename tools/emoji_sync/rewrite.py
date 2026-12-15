from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .detect import scan_literals


@dataclass(frozen=True)
class Edit:
    file: Path
    span: tuple[int, int]
    name: str
    old: int
    new: int


def plan_edits(root: Path, manifest: dict[str, dict]) -> tuple[list[Edit], set[str]]:
    edits, unknown = [], set()
    for lit in scan_literals(root):
        entry = manifest.get(lit.name)
        if entry is None:
            unknown.add(lit.name)
        elif int(entry["id"]) != lit.id:
            edits.append(Edit(lit.file, lit.span, lit.name, lit.id, int(entry["id"])))
    return edits, unknown


def apply_edits(edits: list[Edit]) -> int:
    by_file: dict[Path, list[Edit]] = {}
    for e in edits:
        by_file.setdefault(e.file, []).append(e)
    for path, file_edits in by_file.items():
        text = path.read_bytes().decode("utf-8")
        for e in sorted(file_edits, key=lambda e: e.span[0], reverse=True):
            if text[e.span[0]:e.span[1]] != str(e.old):
                raise RuntimeError(f"{path} changed since it was scanned; re-run")
            text = text[:e.span[0]] + str(e.new) + text[e.span[1]:]
        path.write_bytes(text.encode("utf-8"))
    return len(edits)
