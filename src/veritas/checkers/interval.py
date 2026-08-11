"""
Sound interval arithmetic over exact rationals (ARCHITECTURE §6.1, §6.3 L1).

"A0/A1 checkers use exact rationals or outward-rounded intervals — no bare
floating point inside the sound classes, eliminating instability as a soundness
threat." Because every bound here is a `Fraction`, outward rounding is the
identity: the enclosure is exact, not merely conservative, for the rational
operations. Irrational functions (`sqrt`, `exp`, `ln`) round outward explicitly
to rational bounds using declared monotonicity envelopes.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Optional, Tuple

INF = None  # unbounded end


@dataclass(frozen=True)
class Interval:
    """[lo, hi] with `None` meaning unbounded. Empty is unrepresentable: the
    constructor raises rather than returning a set that silently satisfies
    everything (fail closed)."""

    lo: Optional[Fraction]
    hi: Optional[Fraction]

    def __post_init__(self) -> None:
        if self.lo is not None and self.hi is not None and self.lo > self.hi:
            raise ValueError(f"empty interval [{self.lo}, {self.hi}]")

    @staticmethod
    def point(v: Fraction) -> "Interval":
        return Interval(Fraction(v), Fraction(v))

    @staticmethod
    def of(lo: Optional[Fraction], hi: Optional[Fraction]) -> "Interval":
        return Interval(None if lo is None else Fraction(lo), None if hi is None else Fraction(hi))

    @property
    def is_point(self) -> bool:
        return self.lo is not None and self.lo == self.hi

    # -- arithmetic ------------------------------------------------------

    def __add__(self, o: "Interval") -> "Interval":
        return Interval(_add(self.lo, o.lo), _add(self.hi, o.hi))

    def __neg__(self) -> "Interval":
        return Interval(_neg(self.hi), _neg(self.lo))

    def __sub__(self, o: "Interval") -> "Interval":
        return self + (-o)

    def __mul__(self, o: "Interval") -> "Interval":
        if self.bounded and o.bounded:
            a, b, c, d = self.lo, self.hi, o.lo, o.hi
            ps = [a * c, a * d, b * c, b * d]  # type: ignore[operator]
            return Interval(min(ps), max(ps))
        # Unbounded operands: only sign-determined cases produce a bound.
        if self.contains_zero or o.contains_zero:
            return Interval(None, None)
        pos = (self.positive and o.positive) or (self.negative and o.negative)
        return Interval(Fraction(0), None) if pos else Interval(None, Fraction(0))

    def inv(self) -> "Interval":
        if self.contains_zero:
            return Interval(None, None)  # sound: 1/x over an interval spanning 0
        assert self.lo is not None or self.hi is not None
        if self.positive:
            lo = None if self.hi is None else 1 / self.hi
            hi = None if self.lo is None else 1 / self.lo
            return Interval(lo, hi)
        lo = None if self.lo is None else 1 / self.lo
        hi = None if self.hi is None else 1 / self.hi
        return Interval(lo, hi)

    def __truediv__(self, o: "Interval") -> "Interval":
        return self * o.inv()

    def pow_int(self, e: int) -> "Interval":
        if e == 0:
            return Interval.point(Fraction(1))
        if e < 0:
            return self.pow_int(-e).inv()
        if not self.bounded:
            if e % 2 == 1:
                return Interval(
                    None if self.lo is None else self.lo**e,
                    None if self.hi is None else self.hi**e,
                )
            return Interval(Fraction(0), None)
        assert self.lo is not None and self.hi is not None
        vals = [self.lo**e, self.hi**e]
        if e % 2 == 0 and self.contains_zero:
            vals.append(Fraction(0))
        return Interval(min(vals), max(vals))

    # -- predicates ------------------------------------------------------

    @property
    def bounded(self) -> bool:
        return self.lo is not None and self.hi is not None

    @property
    def contains_zero(self) -> bool:
        lo_ok = self.lo is None or self.lo <= 0
        hi_ok = self.hi is None or self.hi >= 0
        return lo_ok and hi_ok

    @property
    def positive(self) -> bool:
        return self.lo is not None and self.lo > 0

    @property
    def negative(self) -> bool:
        return self.hi is not None and self.hi < 0

    @property
    def nonpositive(self) -> bool:
        return self.hi is not None and self.hi <= 0

    @property
    def nonnegative(self) -> bool:
        return self.lo is not None and self.lo >= 0

    def __str__(self) -> str:
        lo = "-inf" if self.lo is None else str(self.lo)
        hi = "+inf" if self.hi is None else str(self.hi)
        return f"[{lo}, {hi}]"


def _add(a: Optional[Fraction], b: Optional[Fraction]) -> Optional[Fraction]:
    return None if a is None or b is None else a + b


def _neg(a: Optional[Fraction]) -> Optional[Fraction]:
    return None if a is None else -a


# --------------------------------------------------------------------------
# Outward-rounded irrational functions
# --------------------------------------------------------------------------


def rational_sqrt(x: Fraction, digits: int = 40, up: bool = False) -> Fraction:
    """Rational bound on sqrt(x), rounded outward in the requested direction.

    Uses integer arithmetic only (isqrt), so the bound is exact and independent
    of the floating-point unit.
    """
    from math import isqrt

    if x < 0:
        raise ValueError("sqrt of a negative quantity")
    scale = 10 ** (2 * digits)
    n = x.numerator * scale * x.denominator
    d = x.denominator * x.denominator
    r = isqrt(n // d)
    lo = Fraction(r, 10**digits)
    if up:
        return Fraction(r + 1, 10**digits)
    return lo


def interval_sqrt(i: Interval) -> Interval:
    if i.lo is None or i.lo < 0:
        raise ValueError("sqrt over an interval that may be negative")
    lo = rational_sqrt(i.lo, up=False)
    hi = None if i.hi is None else rational_sqrt(i.hi, up=True)
    return Interval(lo, hi)


def _exp_bounds(x: Fraction, terms: int = 60) -> Tuple[Fraction, Fraction]:
    """Rational [lo, hi] enclosing exp(x) via a truncated Taylor series with an
    explicit remainder bound. Sound for all rational x."""
    if x < 0:
        lo, hi = _exp_bounds(-x, terms)
        return (1 / hi, 1 / lo)
    s = Fraction(0)
    term = Fraction(1)
    for k in range(terms):
        s += term
        term = term * x / (k + 1)
    # Remainder for x >= 0 truncated after `terms` terms is bounded by
    # term * 1/(1 - x/(terms+1)) when x < terms+1.
    if x < terms:
        rem = term / (1 - x / (terms + 1))
    else:  # pragma: no cover - guarded by callers
        raise ValueError("exp argument too large for the declared envelope")
    return (s, s + rem)


def interval_exp(i: Interval) -> Interval:
    lo = None if i.lo is None else _exp_bounds(i.lo)[0]
    hi = None if i.hi is None else _exp_bounds(i.hi)[1]
    return Interval(Fraction(0) if lo is None else lo, hi)


def _ln_bounds(x: Fraction, iters: int = 80) -> Tuple[Fraction, Fraction]:
    """Rational [lo, hi] enclosing ln(x) for x > 0, by bisection against exp."""
    if x <= 0:
        raise ValueError("ln of a non-positive quantity")
    lo, hi = Fraction(-1), Fraction(1)
    while _exp_bounds(lo)[1] > x:
        lo *= 2
    while _exp_bounds(hi)[0] < x:
        hi *= 2
    for _ in range(iters):
        mid = (lo + hi) / 2
        if _exp_bounds(mid)[1] < x:
            lo = mid
        else:
            hi = mid
    return (lo, hi)


def interval_ln(i: Interval) -> Interval:
    if i.lo is None or i.lo <= 0:
        raise ValueError("ln over an interval that may be non-positive")
    lo = _ln_bounds(i.lo)[0]
    hi = None if i.hi is None else _ln_bounds(i.hi)[1]
    return Interval(lo, hi)


def interval_abs(i: Interval) -> Interval:
    if i.nonnegative:
        return i
    if i.nonpositive:
        return -i
    hi = None
    if i.lo is not None and i.hi is not None:
        hi = max(-i.lo, i.hi)
    return Interval(Fraction(0), hi)


def interval_min(a: Interval, b: Interval) -> Interval:
    lo = None if a.lo is None or b.lo is None else min(a.lo, b.lo)
    hi = None if a.hi is None and b.hi is None else (
        b.hi if a.hi is None else a.hi if b.hi is None else min(a.hi, b.hi)
    )
    return Interval(lo, hi)


def interval_max(a: Interval, b: Interval) -> Interval:
    lo = None if a.lo is None and b.lo is None else (
        b.lo if a.lo is None else a.lo if b.lo is None else max(a.lo, b.lo)
    )
    hi = None if a.hi is None or b.hi is None else max(a.hi, b.hi)
    return Interval(lo, hi)
