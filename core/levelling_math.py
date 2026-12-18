from __future__ import annotations

import ast
import math
import operator
import random
import re
import threading
from bisect import bisect_right
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from typing import Any, Callable, Union

__all__ = [
    "DEFAULT_FORMULA", "MAX_FORMULA_LENGTH", "MAX_TOTAL_XP", "MAX_TABLE_LEVELS",
    "FormulaError", "LevelMathError", "LevelOutOfRange", "TotalTooLarge",
    "LevelFormula", "parse_formula", "validate_formula", "resolve_formula",
    "quantize_xp", "parse_whole_number"
]

DEFAULT_FORMULA = "level * 100 + 75"
MAX_FORMULA_LENGTH = 200

MAX_BITS = 1 << 14

MAX_TOTAL_XP = 10 ** 400 - 1

MAX_TABLE_LEVELS = 250_000
TABLE_STEP = 256
MAX_DEGREE = 12

PROBE_LEVELS = (0, 1, 2, 3, 5, 10, 25, 50, 100, 1_000, 10_000)

Number = Union[int, Fraction, float]


class FormulaError(Exception):
    def __init__(self, key: str, **fmt: Any):
        super().__init__(key)
        self.key, self.fmt = key, fmt


class LevelMathError(Exception):
    pass


class LevelOutOfRange(LevelMathError):
    def __init__(self, limit: int | None = None):
        super().__init__(limit)
        self.limit = limit


class TotalTooLarge(LevelMathError):
    pass


_FUNCTION_ARITY: dict[str, tuple[int, int | None]] = {
    "abs": (1, 1), "min": (1, None), "max": (1, None), "round": (1, 2), "pow": (2, 2),
    "sqrt": (1, 1), "log": (1, 2), "log2": (1, 1), "log10": (1, 1), "floor": (1, 1), "ceil": (1, 1)
}
_CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e}

_BIN_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv)
_CMP_OPS: dict[type, Callable[[Any, Any], bool]] = {
    ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
    ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne
}


def _check(v: Any) -> Any:
    if isinstance(v, float):
        if v != v or v in (math.inf, -math.inf):
            raise OverflowError("non-finite value")
        return v
    if isinstance(v, Fraction):
        if v.denominator != 1:
            if max(v.numerator.bit_length(), v.denominator.bit_length()) > MAX_BITS:
                raise OverflowError("value too large")
            return v
        v = v.numerator
    if v.bit_length() > MAX_BITS:
        raise OverflowError("value too large")
    return v


def _is_exact(v: Any) -> bool:
    return isinstance(v, (int, Fraction))


def _bits(v: Any) -> int:
    if isinstance(v, Fraction):
        return max(v.numerator.bit_length(), v.denominator.bit_length())
    return v.bit_length()


def _div(a: Any, b: Any) -> Any:
    if _is_exact(a) and _is_exact(b):
        return Fraction(a) / Fraction(b)
    return a / b


def _pow(a: Any, b: Any) -> Any:
    if _is_exact(a) and _is_exact(b):
        if isinstance(b, Fraction) and b.denominator == 1:
            b = b.numerator
        if isinstance(b, int):
            if a not in (0, 1, -1) and _bits(a) * abs(b) > MAX_BITS:
                raise OverflowError("power too large")
            if b >= 0:
                return a ** b
            return Fraction(1) / (Fraction(a) ** -b)
    fa, fb = float(a), float(b)
    if fa < 0 and fb != math.floor(fb):
        raise ArithmeticError("complex result")
    return fa ** fb


def _sqrt(x: Any) -> Any:
    if isinstance(x, int) and x >= 0:
        r = math.isqrt(x)
        if r * r == x:
            return r
    return math.sqrt(float(x))


def _log(x: Any, base: Any = None) -> float:
    x = x if isinstance(x, int) else float(x)
    return math.log(x) if base is None else math.log(x, float(base))


def _log2(x: Any) -> float:
    return math.log2(x if isinstance(x, int) else float(x))


def _log10(x: Any) -> float:
    return math.log10(x if isinstance(x, int) else float(x))


def _round(x: Any, ndigits: Any = None) -> Any:
    if ndigits is None:
        return round(x)
    if isinstance(ndigits, Fraction) and ndigits.denominator == 1:
        ndigits = ndigits.numerator
    if not isinstance(ndigits, int):
        raise ValueError("round() digits must be a whole number")
    return round(x, ndigits)


_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs, "min": min, "max": max, "round": _round, "pow": _pow, "sqrt": _sqrt,
    "log": _log, "log2": _log2, "log10": _log10, "floor": math.floor, "ceil": math.ceil
}


class _Compiler:
    def compile(self, node: ast.AST) -> Callable[[int], Any]:
        method = getattr(self, f"_c_{type(node).__name__}", None)
        if method is None:
            raise FormulaError("levelling.formula.expression", kind=type(node).__name__)
        return method(node)

    def _c_Expression(self, node: ast.Expression):
        return self.compile(node.body)

    def _c_Constant(self, node: ast.Constant):
        v = node.value
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise FormulaError("levelling.formula.constants")
        if isinstance(v, float):
            if v != v or v in (math.inf, -math.inf):
                raise FormulaError("levelling.formula.constants")
            v = Fraction(repr(v))
        v = _check(v)
        return lambda level: v

    def _c_Name(self, node: ast.Name):
        if node.id == "level":
            return lambda level: level
        if node.id in _CONSTANTS:
            c = _CONSTANTS[node.id]
            return lambda level: c
        raise FormulaError("levelling.formula.unknown_name", name=node.id)

    def _c_UnaryOp(self, node: ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise FormulaError("levelling.formula.unary")
        operand = self.compile(node.operand)
        if isinstance(node.op, ast.USub):
            return lambda level: _check(-operand(level))
        return operand

    def _c_BinOp(self, node: ast.BinOp):
        if not isinstance(node.op, _BIN_OPS):
            raise FormulaError("levelling.formula.operator", op=type(node.op).__name__)
        left, right = self.compile(node.left), self.compile(node.right)
        op = type(node.op)
        if op is ast.Add:
            return lambda level: _check(left(level) + right(level))
        if op is ast.Sub:
            return lambda level: _check(left(level) - right(level))
        if op is ast.Mult:
            return lambda level: _check(left(level) * right(level))
        if op is ast.Div:
            return lambda level: _check(_div(left(level), right(level)))
        if op is ast.Mod:
            return lambda level: _check(left(level) % right(level))
        if op is ast.FloorDiv:
            return lambda level: _check(left(level) // right(level))
        return lambda level: _check(_pow(left(level), right(level)))

    def _c_Call(self, node: ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise FormulaError("levelling.formula.functions", functions=", ".join(_FUNCTIONS))
        if node.keywords:
            raise FormulaError("levelling.formula.keywords")
        name = node.func.id
        lo, hi = _FUNCTION_ARITY[name]
        if len(node.args) < lo or (hi is not None and len(node.args) > hi):
            expected = str(lo) if lo == hi else f"{lo}-{hi}" if hi else f"{lo}+"
            raise FormulaError("levelling.formula.arity", name=name, expected=expected)
        args = [self.compile(a) for a in node.args]
        fn = _FUNCTIONS[name]
        return lambda level: _check(fn(*[a(level) for a in args]))

    def _c_Compare(self, node: ast.Compare):
        for op in node.ops:
            if type(op) not in _CMP_OPS:
                raise FormulaError("levelling.formula.comparison")
        first = self.compile(node.left)
        rest = [(_CMP_OPS[type(op)], self.compile(c)) for op, c in zip(node.ops, node.comparators)]

        def run(level: int) -> bool:
            left = first(level)
            for cmp, comparator in rest:
                right = comparator(level)
                if not cmp(left, right):
                    return False
                left = right
            return True
        return run

    def _c_IfExp(self, node: ast.IfExp):
        test, body, orelse = self.compile(node.test), self.compile(node.body), self.compile(node.orelse)
        return lambda level: body(level) if test(level) else orelse(level)


_Poly = list


class _NotPolynomial(Exception):
    pass


def _trim(p: list) -> list:
    while p and p[-1] == 0:
        p.pop()
    return p


def _p_add(a: list, b: list) -> list:
    n = max(len(a), len(b))
    return _trim([(a[i] if i < len(a) else 0) + (b[i] if i < len(b) else 0) for i in range(n)])


def _p_neg(a: list) -> list:
    return [-c for c in a]


def _p_sub(a: list, b: list) -> list:
    return _p_add(a, _p_neg(b))


def _p_mul(a: list, b: list) -> list:
    if not a or not b:
        return []
    if len(a) + len(b) - 2 > MAX_DEGREE:
        raise _NotPolynomial
    out = [Fraction(0)] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return _trim(out)


def _p_eval(p: list, x: int) -> Fraction:
    acc = Fraction(0)
    for c in reversed(p):
        acc = acc * x + c
    return acc


def _sign_at_infinity(p: list) -> int:
    return 0 if not p else (p[-1] > 0) - (p[-1] < 0)


def _iroot_ceil(r: Fraction, e: int) -> int:
    hi = 1
    while hi ** e * r.denominator < r.numerator:
        hi *= 2
    lo = hi // 2
    while lo < hi:
        mid = (lo + hi) // 2
        if mid ** e * r.denominator >= r.numerator:
            hi = mid
        else:
            lo = mid + 1
    return lo


def _stable_after(p: list) -> int:
    p = list(p)
    if len(p) <= 1:
        return 0
    if p[-1] < 0:
        p = _p_neg(p)
    negatives = [(i, -c) for i, c in enumerate(p[:-1]) if c < 0]
    if not negatives:
        return 0 if p[0] > 0 else 1
    k = max(i for i, _ in negatives)
    ratio = max(c for _, c in negatives) / p[-1]
    return _iroot_ceil(ratio, len(p) - 1 - k) + 1


def _mentions_level(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Name) and n.id == "level" for n in ast.walk(node))


class _TailBuilder:
    def __init__(self) -> None:
        self.bound = 0

    def build(self, node: ast.AST) -> list:
        if not _mentions_level(node):
            return self._constant(node)
        method = getattr(self, f"_t_{type(node).__name__}", None)
        if method is None:
            raise _NotPolynomial
        return method(node)

    def _note(self, p: list) -> int:
        self.bound = max(self.bound, _stable_after(p))
        return _sign_at_infinity(p)

    @staticmethod
    def _constant(node: ast.AST) -> list:
        try:
            v = _Compiler().compile(node)(0)
        except Exception:
            raise _NotPolynomial from None
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (int, Fraction)):
            return _trim([Fraction(v)])
        raise _NotPolynomial

    def _whole_exponent(self, node: ast.AST) -> int:
        if _mentions_level(node):
            raise _NotPolynomial
        e = self._constant(node)
        e = e[0] if e else Fraction(0)
        if len(self._constant(node)) > 1 or e.denominator != 1 or not 0 <= e <= MAX_DEGREE:
            raise _NotPolynomial
        return int(e)

    def _power(self, base: list, exponent: int) -> list:
        out: list = [Fraction(1)]
        for _ in range(exponent):
            out = _p_mul(out, base)
        return out

    def _t_Name(self, node: ast.Name) -> list:
        return [Fraction(0), Fraction(1)]

    def _t_UnaryOp(self, node: ast.UnaryOp) -> list:
        operand = self.build(node.operand)
        return _p_neg(operand) if isinstance(node.op, ast.USub) else operand

    def _t_BinOp(self, node: ast.BinOp) -> list:
        op = type(node.op)
        if op is ast.Pow:
            return self._power(self.build(node.left), self._whole_exponent(node.right))
        left, right = self.build(node.left), self.build(node.right)
        if op is ast.Add:
            return _p_add(left, right)
        if op is ast.Sub:
            return _p_sub(left, right)
        if op is ast.Mult:
            return _p_mul(left, right)
        if op is ast.Div and len(right) == 1:
            return [c / right[0] for c in left]
        raise _NotPolynomial

    def _t_Call(self, node: ast.Call) -> list:
        name = node.func.id
        if name == "pow" and len(node.args) == 2:
            return self._power(self.build(node.args[0]), self._whole_exponent(node.args[1]))
        if name in ("min", "max") and len(node.args) >= 2:
            acc = self.build(node.args[0])
            for arg in node.args[1:]:
                nxt = self.build(arg)
                s = self._note(_p_sub(acc, nxt))
                if name == "min":
                    acc = nxt if s > 0 else acc
                else:
                    acc = acc if s >= 0 else nxt
            return acc
        if name == "abs" and len(node.args) == 1:
            a = self.build(node.args[0])
            return a if self._note(a) >= 0 else _p_neg(a)
        raise _NotPolynomial

    def _t_Compare(self, node: ast.Compare) -> list:
        return [Fraction(1)] if self._truth(node) else []

    def _t_IfExp(self, node: ast.IfExp) -> list:
        return self.build(node.body if self._truth(node.test) else node.orelse)

    def _truth(self, node: ast.AST) -> bool:
        if not isinstance(node, ast.Compare):
            return self._note(self.build(node)) != 0
        left = self.build(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            right = self.build(comparator)
            s = self._note(_p_sub(left, right))
            holds = {ast.Lt: s < 0, ast.LtE: s <= 0, ast.Gt: s > 0, ast.GtE: s >= 0,
                     ast.Eq: s == 0, ast.NotEq: s != 0}[type(op)]
            if not holds:
                return False
            left = right
        return True


def _extract_tail(body: ast.AST) -> tuple[list, int] | None:
    builder = _TailBuilder()
    try:
        poly = builder.build(body)
        s = builder._note(_p_sub(poly, [Fraction(1)]))
    except (_NotPolynomial, RecursionError, ArithmeticError):
        return None
    return (poly if s > 0 else [Fraction(1)]), builder.bound


class _Tail:
    __slots__ = ("A", "K", "D", "start")

    def __init__(self, poly: list, start: int, total_at_start: Fraction):
        degree = max(len(poly) - 1, 0)
        values = [_p_eval(poly, x) for x in range(degree + 1)]
        deltas = []
        for _ in range(degree + 1):
            deltas.append(values[0])
            values = [values[i + 1] - values[i] for i in range(len(values) - 1)]
        constant = total_at_start - sum(d * math.comb(start, j + 1) for j, d in enumerate(deltas))
        den = 1
        for fr in (*deltas, constant):
            den = den * fr.denominator // math.gcd(den, fr.denominator)
        self.A = [int(d * den) for d in deltas]
        self.K = int(constant * den)
        self.D = den
        self.start = start

    def scaled_total(self, n: int) -> int:
        acc, c = self.K, 1
        for j, a in enumerate(self.A):
            c = c * (n - j) // (j + 1)
            acc += a * c
        return acc

    def boundary(self, n: int) -> int:
        return -(-self.scaled_total(n) // self.D)

    def level_for(self, total: int) -> int:
        target = total * self.D
        lo, hi = self.start, self.start + 1
        while self.scaled_total(hi) <= target:
            lo, hi = hi, hi * 2
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.scaled_total(mid) <= target:
                lo = mid
            else:
                hi = mid
        return lo


class _Table:
    def __init__(self, cost: Callable[[int], Any], limit: int):
        self._cost = cost
        self.limit = limit
        self._checkpoints: list = [0]
        self.stop: int | None = None
        self.hit_cost_ceiling = False
        self._lock = threading.RLock()

    def _grow(self) -> bool:
        start = (len(self._checkpoints) - 1) * TABLE_STEP
        if start >= self.limit:
            self.stop = self.limit
            return False
        end = min(start + TABLE_STEP, self.limit)
        acc = self._checkpoints[-1]
        for level in range(start, end):
            c = self._cost(level)
            if c is None:
                self.stop, self.hit_cost_ceiling = level, True
                return False
            acc += c
        if end - start < TABLE_STEP:
            self.stop = end
            return False
        self._checkpoints.append(acc)
        return True

    def total(self, n: int) -> Any:
        with self._lock:
            k = n // TABLE_STEP
            while len(self._checkpoints) <= k and self._grow():
                pass
            if self.stop is not None and n > self.stop:
                raise LevelOutOfRange(self.stop)
            k = min(k, len(self._checkpoints) - 1)
            acc = self._checkpoints[k]
            for level in range(k * TABLE_STEP, n):
                acc += self._cost(level)
            return acc

    def level_for(self, total: int) -> int:
        with self._lock:
            while self._checkpoints[-1] <= total and self._grow():
                pass
            k = bisect_right(self._checkpoints, total) - 1
            acc, level = self._checkpoints[k], k * TABLE_STEP
            while True:
                if self.stop is not None and level >= self.stop:
                    return level
                c = self._cost(level)
                if acc + c > total:
                    return level
                acc += c
                level += 1


class _Engine:
    def __init__(self, cost: Callable[[int], Any], tail: tuple[list, int] | None):
        self._poly, self._start = tail if tail else (None, 0)
        self.table = _Table(cost, self._start if tail else MAX_TABLE_LEVELS)
        self._tail: _Tail | None = None
        self._lock = threading.RLock()

    @property
    def instant(self) -> bool:
        return self._poly is not None and self._start <= TABLE_STEP

    def _tail_obj(self) -> _Tail | None:
        if self._poly is None:
            return None
        if self._tail is None:
            with self._lock:
                if self._tail is None:
                    try:
                        self._tail = _Tail(self._poly, self._start, self.table.total(self._start))
                    except LevelOutOfRange:
                        self._poly = None
                        return None
        return self._tail

    def boundary(self, n: int) -> int:
        if n <= 0:
            return 0
        tail = self._tail_obj()
        if tail is not None and n >= tail.start:
            return tail.boundary(n)
        if tail is None and n > MAX_TABLE_LEVELS:
            raise LevelOutOfRange(MAX_TABLE_LEVELS)
        return math.ceil(self.table.total(n))

    def level_for(self, total: int) -> int:
        if total <= 0:
            return 0
        tail = self._tail_obj()
        level = self.table.level_for(total)
        if tail is not None and level >= tail.start:
            return tail.level_for(total)
        return level


class LevelFormula:
    __slots__ = ("source", "_fn", "_tail_spec", "_engine", "__weakref__")

    def __init__(self, source: str, fn: Callable[[int], Any], tail: tuple[list, int] | None = None):
        self.source, self._fn = source, fn
        self._tail_spec = None
        self._engine = _Engine(self._exact_cost, None)
        if tail is not None and tail[1] <= MAX_TABLE_LEVELS and self._tail_matches(tail):
            self._tail_spec = tail
            self._engine = _Engine(self._exact_cost, tail)

    def evaluate(self, level: int) -> Number:
        v = self._fn(level)
        return int(v) if isinstance(v, bool) else v

    def _exact_cost(self, level: int) -> Any:
        try:
            v = self.evaluate(level)
            if isinstance(v, float):
                v = Fraction(v)
        except (ArithmeticError, ValueError, TypeError):
            return None
        return 1 if v < 1 else v

    def _tail_matches(self, tail: tuple[list, int]) -> bool:
        poly, start = tail
        for step in (0, 1, 2, 3, 10, 101, 10_000, 10 ** 7, 10 ** 12):
            level = start + step
            exact = self._exact_cost(level)
            if exact is not None and exact != _p_eval(poly, level):
                return False
        return True

    @property
    def mode(self) -> str:
        if self._tail_spec is None:
            return "iterative"
        return "closed_form" if self._tail_spec[1] == 0 else "prefix"

    @property
    def instant(self) -> bool:
        return self._engine.instant

    def boundary(self, level: int) -> int:
        return self._engine.boundary(level)

    def level_for(self, total_xp: int) -> int:
        return self._engine.level_for(_checked_total(total_xp))

    def position(self, total_xp: int) -> tuple[int, int]:
        total_xp = _checked_total(total_xp)
        level = self._engine.level_for(total_xp)
        return level, total_xp - self._engine.boundary(level)

    def progress(self, total_xp: int) -> tuple[int, int, int | None]:
        level, xp = self.position(total_xp)
        return level, xp, self.cost(level)

    def cost(self, level: int) -> int | None:
        try:
            return self.boundary(level + 1) - self.boundary(level)
        except LevelOutOfRange:
            return None

    def __repr__(self) -> str:
        return f"LevelFormula({self.source!r})"


def _checked_total(total_xp: int) -> int:
    if total_xp > MAX_TOTAL_XP:
        raise TotalTooLarge
    return max(0, int(total_xp))


def parse_formula(source: str) -> LevelFormula:
    source = source.strip()
    if not source or len(source) > MAX_FORMULA_LENGTH:
        raise FormulaError("levelling.formula.length")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as e:
        raise FormulaError("levelling.formula.syntax", error=e) from None
    except (ValueError, RecursionError, MemoryError) as e:
        raise FormulaError("levelling.formula.syntax", error=type(e).__name__) from None
    try:
        fn = _Compiler().compile(tree)
        tail = _extract_tail(tree.body)
    except RecursionError:
        raise FormulaError("levelling.formula.syntax", error="expression is nested too deeply") from None
    return LevelFormula(source, fn, tail)


def validate_formula(source: str) -> LevelFormula:
    formula = parse_formula(source)
    for level in PROBE_LEVELS:
        try:
            formula.evaluate(level)
        except ZeroDivisionError:
            raise FormulaError("levelling.formula.zero_division", level=level) from None
        except (ArithmeticError, ValueError, TypeError) as e:
            raise FormulaError("levelling.formula.failed", level=level, error=e) from None
    return formula


@lru_cache(maxsize=512)
def _cached_formula(source: str) -> LevelFormula:
    return parse_formula(source)


def resolve_formula(source: str | None) -> LevelFormula:
    try:
        return _cached_formula(source or DEFAULT_FORMULA)
    except FormulaError:
        return _cached_formula(DEFAULT_FORMULA)


def quantize_xp(amount: Union[int, float, Fraction, Decimal], rng: random.Random | None = None) -> int:
    if isinstance(amount, int):
        return int(amount)
    if isinstance(amount, float):
        if amount != amount or amount in (math.inf, -math.inf):
            raise ValueError("XP amount must be finite")
    amount = Fraction(amount)
    whole = math.floor(amount)
    frac = amount - whole
    if frac and (rng or random).random() < frac:
        whole += 1
    return int(whole)


_WHOLE_NUMBER = re.compile(r"[+-]?\d+")


def parse_whole_number(text: str, *, max_digits: int = 400) -> int:
    cleaned = re.sub(r"[\s,_]", "", text or "")
    if not _WHOLE_NUMBER.fullmatch(cleaned) or len(cleaned.lstrip("+-")) > max_digits:
        raise ValueError("not a whole number")
    return int(cleaned)
