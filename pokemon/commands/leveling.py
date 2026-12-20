from __future__ import annotations


def _erratic(n: int) -> int:
    if n <= 50:
        return int(n**3 * (100 - n) / 50)
    if n <= 68:
        return int(n**3 * (150 - n) / 100)
    if n <= 98:
        return int(n**3 * ((1911 - 10 * n) // 3) / 500)
    return int(n**3 * (160 - n) / 100)


def _fluctuating(n: int) -> int:
    if n <= 15:
        return int(n**3 * ((n + 1) // 3 + 24) / 50)
    if n <= 35:
        return int(n**3 * (n + 14) / 50)
    return int(n**3 * (n // 2 + 32) / 50)


_CURVES = {
    "erratic": _erratic,
    "fast": lambda n: int(4 * n**3 / 5),
    "medium-fast": lambda n: n**3,
    "medium-slow": lambda n: max(0, int(6 * n**3 / 5 - 15 * n**2 + 100 * n - 140)),
    "slow": lambda n: int(5 * n**3 / 4),
    "fluctuating": _fluctuating
}


def total_xp_for_level(level: int, growth_rate: str) -> int:
    n = max(1, min(level, 100))
    return 0 if n == 1 else _CURVES[growth_rate](n)


def level_from_xp(xp: float, growth_rate: str) -> int:
    lo, hi = 1, 100
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if total_xp_for_level(mid, growth_rate) <= xp:
            lo = mid
        else:
            hi = mid - 1
    return lo
