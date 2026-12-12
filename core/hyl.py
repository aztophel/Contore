from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Union

Value = Union[str, list]

_WS = frozenset(
    "\t\n\x0b\x0c\r \x85\xa0   　"
    + "".join(chr(c) for c in range(0x2000, 0x200B))
)


def _is_ws(ch: str) -> bool:
    return ch in _WS


def _trim(s: str) -> str:
    a, b = 0, len(s)
    while a < b and s[a] in _WS:
        a += 1
    while b > a and s[b - 1] in _WS:
        b -= 1
    return s[a:b]


@dataclass
class Entry:
    key: str
    value: Value
    line: int


@dataclass
class Warning:  # noqa: A001 - mirrors the reference decoder
    line: int
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}"


@dataclass
class Parsed:
    entries: list[Entry] = field(default_factory=list)
    warnings: list[Warning] = field(default_factory=list)
    _index: dict[str, int] = field(default_factory=dict, repr=False)

    def get(self, key: str) -> Value | None:
        i = self._index.get(key)
        return None if i is None else self.entries[i].value

    def text(self, key: str) -> str | None:
        v = self.get(key)
        return v if isinstance(v, str) else None

    def list(self, key: str) -> list[str] | None:
        v = self.get(key)
        return v if isinstance(v, list) else None

    def texts(self) -> dict[str, str]:
        return {e.key: e.value for e in self.entries if isinstance(e.value, str)}

    def __len__(self) -> int:
        return len(self.entries)

    def _insert(self, key: str, value: Value, line: int) -> int:
        i = self._index.get(key)
        if i is not None:
            self.warnings.append(Warning(
                line, f"`{key}` is defined again (it was on line {self.entries[i].line}); the later one is used"))
            self.entries[i].value = value
            self.entries[i].line = line
            return i
        self._index[key] = len(self.entries)
        self.entries.append(Entry(key, value, line))
        return len(self.entries) - 1


# ---- text with escapes -------------------------------------------------------------------------

def _tokens(s: str) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 < n:
                out.append((s[i + 1], True))
                i += 2
            else:
                out.append(("\\", True))  # a lone trailing backslash is itself
                i += 1
        else:
            out.append((c, False))
            i += 1
    return out


def _plain(toks: list[tuple[str, bool]]) -> str:
    start = 0
    while start < len(toks) and not toks[start][1] and _is_ws(toks[start][0]):
        start += 1
    end = len(toks)
    while end > start and not toks[end - 1][1] and _is_ws(toks[end - 1][0]):
        end -= 1
    return "".join(c for c, _ in toks[start:end])


def _unescape(s: str) -> str:
    return _plain(_tokens(s))


def _find_plain(s: str, pred: Callable[[str, int, str], bool]) -> int | None:
    escaped = False
    for i, c in enumerate(s):
        if escaped:
            escaped = False
        elif c == "\\":
            escaped = True
        elif pred(s, i, c):
            return i
    return None


def _split_entry(line: str) -> tuple[str, str] | None:
    at = _find_plain(line, lambda s, i, c: c == ":" and (i + 1 >= len(s) or _is_ws(s[i + 1])))
    if at is None:
        return None
    return line[:at], line[at + 1:]


def _list_items(body: str) -> list[str]:
    items: list[str] = []
    start = 0

    def cut(end: int) -> None:
        item = _unescape(body[start:end])
        if item:
            items.append(item)

    escaped = False
    for i, c in enumerate(body):
        if escaped:
            escaped = False
        elif c == "\\":
            escaped = True
        elif c == ",":
            cut(i)
            start = i + 1
    cut(len(body))
    return items


# ---- parsing -----------------------------------------------------------------------------------

def parse(text: str) -> Parsed:
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # str::lines drops the empty piece after a final newline
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]

    out = Parsed()
    groups: list[str] = []
    last_text: int | None = None
    blanks = 0

    def warn(line: int, message: str) -> None:
        out.warnings.append(Warning(line, message))

    def full_key(key: str) -> str:
        return ".".join(p for p in (*groups, key) if p)

    i = 0
    while i < len(lines):
        raw = lines[i]
        line_no = i + 1
        i += 1
        trimmed = _trim(raw)

        if not trimmed:
            if last_text is not None:
                blanks += 1
            continue
        if trimmed.startswith("--*"):
            rest = trimmed[3:]
            while True:
                if "*--" in rest:
                    break
                if i >= len(lines):
                    warn(line_no, "a block comment is never closed")
                    break
                rest = lines[i]
                i += 1
            last_text, blanks = None, 0
            continue
        if trimmed.startswith("--"):
            last_text, blanks = None, 0
            continue
        if trimmed == "}":
            if not groups:
                warn(line_no, "a `}` closes nothing")
            else:
                groups.pop()
            last_text, blanks = None, 0
            continue

        split = _split_entry(raw)
        if split is None:
            if last_text is not None:
                e = out.entries[last_text]
                if isinstance(e.value, str):
                    e.value += "\n" * (blanks + 1) + _unescape(raw)
            else:
                warn(line_no, "this line isn't a `key: value` line and there's nothing for it to continue")
            blanks = 0
            continue
        key_raw, rest_raw = split
        last_text, blanks = None, 0
        key = _unescape(key_raw)
        rest = _trim(rest_raw)

        if rest == "{":
            if not key:
                warn(line_no, "a group with no name; its keys are named as if it weren't there")
            groups.append(key)
            continue
        if not key:
            warn(line_no, "an entry with no key")

        if rest.startswith("["):
            body = rest[1:]
            closed = _find_plain(body, lambda _s, _i, c: c == "]")
            while closed is None:
                if i >= len(lines):
                    break
                nxt = _trim(lines[i])
                i += 1
                if nxt.startswith("--") or not nxt:
                    continue
                body += " " + nxt
                closed = _find_plain(body, lambda _s, _i, c: c == "]")
            if closed is None:
                warn(line_no, "a list is never closed with `]`")
            items = _list_items(body[: closed if closed is not None else len(body)])
            if key:
                out._insert(full_key(key), items, line_no)
            continue

        if not key:
            continue
        last_text = out._insert(full_key(key), _unescape(rest_raw), line_no)

    if groups:
        warn(len(lines), f"{len(groups)} group(s) are never closed with `}}`")
    return out


def load(path: str | os.PathLike) -> Parsed:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return parse(fh.read())
    except FileNotFoundError:
        return Parsed()


_KEY, _VALUE, _CONT, _ITEM = "key", "value", "continuation", "item"


def escape(s: str, at: str) -> str:
    n = len(s)
    out: list[str] = []
    for i, c in enumerate(s):
        first, last = i == 0, i == n - 1
        edge_space = _is_ws(c) and (first or last)
        if c == "\\":
            needs = True
        elif c == ":":
            needs = at in (_KEY, _CONT)
        elif c in ",]":
            needs = at == _ITEM
        elif c == "[":
            needs = first and at == _VALUE
        elif c == "{":
            needs = first and at == _VALUE and n == 1
        elif c == "}":
            needs = first and at == _CONT and n == 1
        elif c == "-":
            needs = first and s[1:2] == "-" and at in (_KEY, _CONT, _ITEM)
        else:
            needs = edge_space
        if needs:
            out.append("\\")
        out.append(c)
    return "".join(out)


def _single_line(s: str, what: str) -> None:
    if "\n" in s or "\r" in s:
        raise ValueError(f"{what} can't contain a line break: {s!r}")


def text_entry(key: str, value: str) -> str:
    _single_line(key, "a key")
    if not _trim(key):
        raise ValueError("a key can't be empty")
    parts = value.split("\n")
    first = parts[0].rstrip("\r")
    out = escape(key, _KEY) + ":"
    if first:
        out += " " + escape(first, _VALUE)
    for ln in parts[1:]:
        out += "\n" + escape(ln.rstrip("\r"), _CONT)
    return out


def list_entry(key: str, items: Iterable[str]) -> str:
    _single_line(key, "a key")
    if not _trim(key):
        raise ValueError("a key can't be empty")
    items = list(items)
    out = escape(key, _KEY) + ": ["
    for n, item in enumerate(items):
        _single_line(item, "a list item")
        if not _trim(item):
            raise ValueError("a list item can't be empty")
        out += "\n    " + escape(item, _ITEM)
        if n + 1 < len(items):
            out += ","
    return out + "\n]"


def dumps(mapping: Mapping[str, str], header: str = "") -> str:
    chunks: list[str] = []
    if header:
        chunks.append("\n".join("-- " + h if h else "--" for h in header.split("\n")))
    for k, v in mapping.items():
        try:
            chunks.append(text_entry(k, v))
        except ValueError:
            continue
    return "\n".join(chunks) + "\n"


def save(path: str | os.PathLike, mapping: Mapping[str, str], header: str = "") -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps(mapping, header))
    os.replace(tmp, path)
