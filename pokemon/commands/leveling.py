from __future__ import annotations


def total_xp_for_level(level: int, growth_rate: str = "medium") -> int:
    n = max(1, min(level, 100))
    gr = growth_rate.lower()
    if gr in ("medium", "medium-fast", "mediumfast"):
        return n ** 3
    if gr == "erratic":
        if n <= 50:
            return int(n**3 * (100 - n) / 50)
        if n <= 68:
            return int(n**3 * (150 - n) / 100)
        if n <= 98:
            return int(n**3 * ((1911 - 10 * n) // 3) / 500)
        return int(n**3 * (160 - n) / 100)
    if gr == "fast":
        return int(4 * n**3 / 5)
    if gr in ("medium-slow", "mediumslow"):
        return max(0, int(6 * n**3 / 5 - 15 * n**2 + 100 * n - 140))
    if gr == "slow":
        return int(5 * n**3 / 4)
    if gr == "fluctuating":
        if n <= 15:
            return int(n**3 * ((n + 1) // 3 + 24) / 50)
        if n <= 35:
            return int(n**3 * (n + 14) / 50)
        return int(n**3 * (n // 2 + 32) / 50)
    return n ** 3


def level_from_xp(xp: float, growth_rate: str = "medium") -> int:
    lo, hi = 1, 100
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if total_xp_for_level(mid, growth_rate) <= xp:
            lo = mid
        else:
            hi = mid - 1
    return lo
