from __future__ import annotations


def modify(value: int, multiplier: float) -> int:
    modifier = int(multiplier * 4096)
    return (int(value * modifier) + 2047) // 4096


def modify_raw(value: int, numerator: int, denominator: int = 4096) -> int:
    return (int(value * numerator * 4096 // denominator) + 2047) // 4096


def chain_mod(current: int, numerator: int, denominator: int = 4096) -> int:
    nxt = numerator * 4096 // denominator
    return (current * nxt + 2048) >> 12
