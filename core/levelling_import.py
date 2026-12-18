"""Reading levelling data from CSV / TSV / JSON files (no Discord or database imports).

A file lists members and their progress.  Column names are case-insensitive and a few common
aliases are understood:

    user_id   (also: id, user, member, member_id, uid, discord_id)     required
    level     (also: lvl)                                              level the member is at
    xp        (also: exp, xp_in_level, current_xp)                     XP into that level
    total_xp  (also: total, lifetime_xp, xp_total)                     XP earned in total

``total_xp`` is a member's lifetime XP and is used as it is.  A file with only ``level`` (+ optional
``xp``) has it turned into a total first (see ``resolve_rows``), and an ``xp`` column with no ``level`` is
read as total XP.  Levels are always derived from the total under the server's formula.  JSON may be a list of such objects, an object holding that list under a key such as
``levels`` / ``users`` / ``members``, or a mapping of user id -> object (or -> total XP).
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any, Iterable

from core.levelling_math import LevelFormula, LevelMathError

__all__ = [
    "MAX_FILE_BYTES", "MAX_ROWS", "ImportFileError", "ImportRow", "RowProblem", "ParsedImport",
    "Resolved", "Unresolved", "parse_import", "resolve_rows"
]

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_ROWS = 200_000
MAX_KEPT_PROBLEMS = 15

_ALIASES = {
    "user_id": ("user_id", "userid", "id", "uid", "user", "member", "member_id", "memberid", "discord_id"),
    "level": ("level", "lvl", "lv"),
    "xp": ("xp", "exp", "xp_in_level", "current_xp", "level_xp"),
    "total_xp": ("total_xp", "totalxp", "total", "lifetime_xp", "xp_total", "total_exp", "totalexp")
}
_LIST_KEYS = ("levels", "users", "members", "players", "entries", "data", "leaderboard", "rows")
_MENTION = re.compile(r"<@!?(\d+)>")
_DECIMAL = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?")


class ImportFileError(Exception):
    def __init__(self, key: str, **fmt: Any):
        super().__init__(key)
        self.key, self.fmt = key, fmt


@dataclass
class ImportRow:
    user_id: int
    level: int | None = None
    xp: int | None = None
    total_xp: int | None = None
    line: int = 0


@dataclass
class RowProblem:
    line: int
    key: str
    fmt: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedImport:
    rows: list[ImportRow]
    problems: list[RowProblem]
    problem_count: int
    fmt: str
    has_level: bool
    has_total: bool


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise ImportFileError("levelling.import.unreadable") from None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFileError("levelling.import.unreadable") from None


def _norm_header(name: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(name).strip().lower())


def _canonical(name: str) -> str | None:
    for canon, aliases in _ALIASES.items():
        if name in aliases:
            return canon
    return None


def _detect(text: str, filename: str | None) -> str:
    name = (filename or "").lower()
    if name.endswith(".json"):
        return "json"
    if name.endswith(".tsv"):
        return "tsv"
    if name.endswith(".csv"):
        return "csv"
    head = text.lstrip()[:1]
    if head in ("[", "{"):
        return "json"
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    return "tsv" if first.count("\t") > first.count(",") else "csv"


def _records_from_json(text: str) -> list[tuple[int, dict[str, Any]]]:
    try:
        doc = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise ImportFileError("levelling.import.bad_json") from None

    if isinstance(doc, dict):
        listed = next((doc[k] for k in _LIST_KEYS if isinstance(doc.get(k), list)), None)
        if listed is not None:
            doc = listed
        else:
            out = []
            for i, (key, value) in enumerate(doc.items(), 1):
                if isinstance(value, dict):
                    out.append((i, { "user_id": key, **{ _norm_header(k): v for k, v in value.items() }}))
                else:
                    out.append((i, { "user_id": key, "total_xp": value }))
            return out
    if not isinstance(doc, list):
        raise ImportFileError("levelling.import.bad_json")
    out = []
    for i, item in enumerate(doc, 1):
        if isinstance(item, dict):
            out.append((i, {_norm_header(k): v for k, v in item.items()}))
        else:
            out.append((i, {}))
    return out


def _records_from_table(text: str, delimiter: str) -> list[tuple[int, dict[str, Any]]]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header: list[str] | None = None
    out: list[tuple[int, dict[str, Any]]] = []
    try:
        for line_no, row in enumerate(reader, 1):
            if not any(cell.strip() for cell in row):
                continue
            if header is None:
                header = [_norm_header(c) for c in row]
                continue
            out.append((line_no, dict(zip(header, row))))
    except csv.Error:
        raise ImportFileError("levelling.import.unreadable") from None
    if header is None:
        raise ImportFileError("levelling.import.empty")
    return out


def _user_id(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int):
        n = value
    elif isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise ValueError
        n = int(value)
    elif isinstance(value, str):
        text = value.strip()
        m = _MENTION.fullmatch(text)
        text = m.group(1) if m else text
        if not text.isascii() or not text.isdigit():
            raise ValueError
        n = int(text)
    else:
        raise ValueError
    if not 0 < n < 2 ** 63:
        raise ValueError
    return n


def _whole(value: Any, max_digits: int = 400) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, int):
        n = value
    elif isinstance(value, (Decimal, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError
        if isinstance(value, Decimal) and not value.is_finite():
            raise ValueError
        n = math.floor(Fraction(value) + Fraction(1, 2))
    elif isinstance(value, str):
        text = re.sub(r"[\s,_]", "", value)
        if not text:
            return None
        if not _DECIMAL.fullmatch(text) or len(text) > max_digits:
            raise ValueError
        n = math.floor(Fraction(text) + Fraction(1, 2))
    else:
        raise ValueError
    if n < 0 or len(str(n)) > max_digits:
        raise ValueError
    return n


def parse_import(data: bytes, filename: str | None = None) -> ParsedImport:
    if len(data) > MAX_FILE_BYTES:
        raise ImportFileError("levelling.import.too_big", limit=MAX_FILE_BYTES // (1024 * 1024))
    text = _decode(data)
    fmt = _detect(text, filename)
    records = _records_from_json(text) if fmt == "json" else _records_from_table(text, "\t" if fmt == "tsv" else ",")
    if not records:
        raise ImportFileError("levelling.import.empty")
    if len(records) > MAX_ROWS:
        raise ImportFileError("levelling.import.too_many_rows", limit=MAX_ROWS)

    columns: dict[str, str] = {}
    for _, rec in records:
        for key in rec:
            canon = _canonical(key)
            if canon and canon not in columns:
                columns[canon] = key
    if "user_id" not in columns:
        raise ImportFileError("levelling.import.no_user_column")
    if not { "level", "xp", "total_xp" } & columns.keys():
        raise ImportFileError("levelling.import.no_data_columns")

    has_level = "level" in columns
    has_total = "total_xp" in columns or (not has_level and "xp" in columns)

    rows: dict[int, ImportRow] = {}
    problems: list[RowProblem] = []
    problem_count = 0

    def problem(line: int, key: str, **fmt_: Any) -> None:
        nonlocal problem_count
        problem_count += 1
        if len(problems) < MAX_KEPT_PROBLEMS:
            problems.append(RowProblem(line, key, fmt_))

    for line, rec in records:
        try:
            uid = _user_id(rec.get(columns["user_id"]))
        except ValueError:
            problem(line, "levelling.import.row.bad_user")
            continue
        vals: dict[str, int | None] = {}
        bad = None
        for canon in ("level", "xp", "total_xp"):
            if canon not in columns:
                continue
            try:
                vals[canon] = _whole(rec.get(columns[canon]))
            except ValueError:
                bad = columns[canon]
                break
        if bad is not None:
            problem(line, "levelling.import.row.bad_number", column=bad)
            continue

        if has_level:
            if vals.get("level") is None:
                problem(line, "levelling.import.row.no_level")
                continue
            row = ImportRow(uid, vals["level"], vals.get("xp") or 0, vals.get("total_xp"), line)
        else:
            total = vals.get("total_xp") if "total_xp" in columns else vals.get("xp")
            if total is None:
                problem(line, "levelling.import.row.no_total")
                continue
            row = ImportRow(uid, None, None, total, line)
        rows[uid] = row

    if not rows:
        raise ImportFileError("levelling.import.no_valid_rows")
    return ParsedImport(list(rows.values()), problems, problem_count, fmt, has_level, has_total)


@dataclass
class Resolved:
    user_id: int
    level: int
    xp: int
    total_xp: int


@dataclass
class Unresolved:
    user_id: int
    reason: str


def _resolve_one(row: ImportRow, formula: LevelFormula, *, rescale: bool, source: LevelFormula | None) -> Resolved:
    total = row.total_xp
    if total is None:
        if row.level is None or (rescale and source is None):
            raise ValueError("needs_total")
        total = (source if rescale else formula).boundary(row.level) + (row.xp or 0)
    level, xp = formula.position(total)
    return Resolved(row.user_id, level, xp, total)


def resolve_rows(
    rows: Iterable[ImportRow], formula: LevelFormula, *, rescale: bool = False,
    source: LevelFormula | None = None, time_limit: float = 25.0
) -> tuple[list[Resolved], list[Unresolved]]:
    deadline = time.monotonic() + time_limit
    done: list[Resolved] = []
    failed: list[Unresolved] = []
    for row in rows:
        if time.monotonic() > deadline:
            failed.append(Unresolved(row.user_id, "timeout"))
            continue
        try:
            done.append(_resolve_one(row, formula, rescale=rescale, source=source))
        except LevelMathError:
            failed.append(Unresolved(row.user_id, "out_of_range"))
        except ValueError:
            failed.append(Unresolved(row.user_id, "needs_total"))
    return done, failed
