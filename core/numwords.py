"""Spell numerals out as English words (used by haiku detection so "42" counts as five syllables' worth of speech, not zero)."""
from __future__ import annotations

import re

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ("", "thousand", "million", "billion", "trillion", "quadrillion")
_ORDINAL_IRREGULAR = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
    "nine": "ninth", "twelve": "twelfth",
}
_MAX_SPOKEN_DIGITS = 15

# 1,234,567 | 42 | 3.14 | 21st — digits may be glued to letters ("4k"), so the ordinal suffix has its own boundary
NUMERAL_RE = re.compile(r"(?<![\w.])(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<frac>\d+))?(?P<ord>(?:st|nd|rd|th)\b)?", re.IGNORECASE)


def _below_thousand(n: int) -> list[str]:
    words: list[str] = []
    if n >= 100:
        words += [_ONES[n // 100], "hundred"]
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else ""))
    elif n or not words:
        words.append(_ONES[n])
    return words


def int_to_words(n: int) -> str:
    if n < 0:
        return "minus " + int_to_words(-n)
    if n == 0:
        return "zero"
    groups: list[str] = []
    scale = 0
    while n:
        n, chunk = divmod(n, 1000)
        if chunk:
            groups.append(" ".join(_below_thousand(chunk) + ([_SCALES[scale]] if _SCALES[scale] else [])))
        scale += 1
    return " ".join(reversed(groups))


def year_to_words(n: int) -> str:
    """1984 -> "nineteen eighty-four", 1905 -> "nineteen oh five", 2024 -> "twenty twenty-four"."""
    hi, lo = divmod(n, 100)
    if lo == 0:
        return f"{int_to_words(hi)} hundred"
    if lo < 10:
        return f"{int_to_words(hi)} oh {_ONES[lo]}"
    return f"{int_to_words(hi)} {int_to_words(lo)}"


def _looks_like_year(raw: str, n: int) -> bool:
    return len(raw) == 4 and ((1100 <= n <= 1999 and n % 1000 != 0) or 2010 <= n <= 2099)


def to_ordinal(words: str) -> str:
    head, sep, last = words.rpartition(" ")
    last_head, dash, last_tail = last.rpartition("-")
    base = last_tail or last_head
    if base in _ORDINAL_IRREGULAR:
        ordinal = _ORDINAL_IRREGULAR[base]
    elif base.endswith("y"):
        ordinal = base[:-1] + "ieth"
    else:
        ordinal = base + "th"
    last = (last_head + dash if dash else "") + ordinal
    return head + sep + last


def _spell_match(m: re.Match) -> str:
    raw = m.group("int")
    digits = raw.replace(",", "")
    frac, ordinal = m.group("frac"), m.group("ord")
    if len(digits) > _MAX_SPOKEN_DIGITS or (len(digits) > 1 and digits[0] == "0" and not frac):
        words = " ".join(_ONES[int(d)] for d in digits)     # IDs, phone numbers, "007"
    elif "," not in raw and not frac and not ordinal and _looks_like_year(digits, int(digits)):
        words = year_to_words(int(digits))
    else:
        words = int_to_words(int(digits))
    if frac:
        words += " point " + " ".join(_ONES[int(d)] for d in frac)
    elif ordinal:
        words = to_ordinal(words)
    return f" {words} "


def spell_numerals(text: str) -> str:
    return NUMERAL_RE.sub(_spell_match, text)
