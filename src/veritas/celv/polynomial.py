"""
Exact rational polynomials and rational functions over ontology atoms.

This is the algebraic core of canonicalisation (ARCHITECTURE §4.3). Everything
is exact ``Fraction`` arithmetic; no float ever enters.

Design note on completeness
---------------------------
Rational-function normalisation is performed *without* multivariate polynomial
GCD: we normalise content and make the denominator monic in the canonical
monomial order. Two semantically equal rational functions that differ by a
non-trivial polynomial common factor therefore receive different canonical
forms. This is **sound but incomplete** — exactly the property ARCHITECTURE
§4.4 requires us to label. Completeness inside decidable fragments is recovered
by the L2 checker (SMT-style equivalence), never by this module.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Dict, Tuple

#: A monomial: sorted tuple of (atom, exponent) with non-zero rational exponents.
Mono = Tuple[Tuple[str, Fraction], ...]
#: A polynomial: monomial -> non-zero rational coefficient.
Poly = Dict[Mono, Fraction]

ONE_MONO: Mono = ()


class NonPolynomial(Exception):
    """Raised when an operation leaves the rational-function field."""


def poly_const(c: Fraction) -> Poly:
    return {} if c == 0 else {ONE_MONO: Fraction(c)}


def poly_atom(name: str, exp: Fraction = Fraction(1)) -> Poly:
    if exp == 0:
        return poly_const(Fraction(1))
    return {((name, Fraction(exp)),): Fraction(1)}


def poly_is_zero(p: Poly) -> bool:
    return len(p) == 0


def poly_const_value(p: Poly) -> Fraction | None:
    """Return c if p is the constant polynomial c, else None."""
    if not p:
        return Fraction(0)
    if len(p) == 1 and ONE_MONO in p:
        return p[ONE_MONO]
    return None


def _mono_mul(a: Mono, b: Mono) -> Mono:
    acc: Dict[str, Fraction] = dict(a)
    for k, v in b:
        nv = acc.get(k, Fraction(0)) + v
        if nv == 0:
            acc.pop(k, None)
        else:
            acc[k] = nv
    return tuple(sorted(acc.items()))


def _mono_pow(a: Mono, e: Fraction) -> Mono:
    return tuple(sorted(((k, v * e) for k, v in a if v * e != 0)))


def poly_add(a: Poly, b: Poly) -> Poly:
    out: Poly = dict(a)
    for m, c in b.items():
        nc = out.get(m, Fraction(0)) + c
        if nc == 0:
            out.pop(m, None)
        else:
            out[m] = nc
    return out


def poly_neg(a: Poly) -> Poly:
    return {m: -c for m, c in a.items()}


def poly_sub(a: Poly, b: Poly) -> Poly:
    return poly_add(a, poly_neg(b))


def poly_mul(a: Poly, b: Poly) -> Poly:
    out: Poly = {}
    for ma, ca in a.items():
        for mb, cb in b.items():
            m = _mono_mul(ma, mb)
            nc = out.get(m, Fraction(0)) + ca * cb
            if nc == 0:
                out.pop(m, None)
            else:
                out[m] = nc
    return out


def poly_scale(a: Poly, c: Fraction) -> Poly:
    if c == 0:
        return {}
    return {m: v * c for m, v in a.items()}


def poly_pow(a: Poly, e: Fraction) -> Poly:
    """Raise a polynomial to a rational power.

    Integer powers >= 0 expand. Any other exponent is only admissible when `a`
    is a single monomial (so the result stays a monomial) — otherwise the term
    leaves the rational-function field and must be atomised by the caller.
    """
    if e.denominator == 1 and e >= 0:
        result = poly_const(Fraction(1))
        for _ in range(int(e)):
            result = poly_mul(result, a)
        return result
    if len(a) == 1:
        (m, c), = a.items()
        if e.denominator != 1 and c != 1:
            # c^(p/q) is not rational in general.
            raise NonPolynomial(f"rational power of non-unit coefficient {c}")
        return {_mono_pow(m, e): c ** int(e) if e.denominator == 1 else Fraction(1)}
    raise NonPolynomial("non-integer power of a compound polynomial")


def mono_key(m: Mono) -> tuple:
    """Deterministic total order on monomials: degree, then lexicographic."""
    deg = sum((v for _, v in m), Fraction(0))
    return (deg, tuple((k, v.numerator, v.denominator) for k, v in m))


def poly_sorted(p: Poly) -> list:
    return sorted(p.items(), key=lambda kv: mono_key(kv[0]))


def poly_leading(p: Poly) -> Tuple[Mono, Fraction] | None:
    s = poly_sorted(p)
    return s[-1] if s else None


def poly_canonical(p: Poly) -> list:
    """Serialisable canonical encoding: [[[ [atom,num,den], ... ], cnum, cden], ...]."""
    return [
        [
            [[k, v.numerator, v.denominator] for k, v in m],
            c.numerator,
            c.denominator,
        ]
        for m, c in poly_sorted(p)
    ]


def poly_atoms(p: Poly) -> set:
    out = set()
    for m in p:
        for k, _ in m:
            out.add(k)
    return out


# --------------------------------------------------------------------------
# Rational functions
# --------------------------------------------------------------------------


class RatFn:
    """num / den with den != 0, normalised to a deterministic representative."""

    __slots__ = ("den", "num")

    def __init__(self, num: Poly, den: Poly | None = None) -> None:
        den = poly_const(Fraction(1)) if den is None else den
        if poly_is_zero(den):
            raise NonPolynomial("division by the zero polynomial")
        self.num, self.den = _normalise(num, den)

    # -- constructors ---------------------------------------------------

    @staticmethod
    def const(c: Fraction) -> "RatFn":
        return RatFn(poly_const(Fraction(c)))

    @staticmethod
    def atom(name: str) -> "RatFn":
        return RatFn(poly_atom(name))

    # -- algebra --------------------------------------------------------

    def __add__(self, o: "RatFn") -> "RatFn":
        return RatFn(
            poly_add(poly_mul(self.num, o.den), poly_mul(o.num, self.den)),
            poly_mul(self.den, o.den),
        )

    def __sub__(self, o: "RatFn") -> "RatFn":
        return self + (-o)

    def __neg__(self) -> "RatFn":
        return RatFn(poly_neg(self.num), self.den)

    def __mul__(self, o: "RatFn") -> "RatFn":
        return RatFn(poly_mul(self.num, o.num), poly_mul(self.den, o.den))

    def __truediv__(self, o: "RatFn") -> "RatFn":
        if poly_is_zero(o.num):
            raise NonPolynomial("division by zero")
        return RatFn(poly_mul(self.num, o.den), poly_mul(self.den, o.num))

    def pow(self, e: Fraction) -> "RatFn":
        e = Fraction(e)
        if e == 0:
            return RatFn.const(Fraction(1))
        if e < 0:
            return RatFn.const(Fraction(1)) / self.pow(-e)
        return RatFn(poly_pow(self.num, e), poly_pow(self.den, e))

    # -- predicates -----------------------------------------------------

    @property
    def is_polynomial(self) -> bool:
        return poly_const_value(self.den) is not None

    @property
    def const_value(self) -> Fraction | None:
        dn = poly_const_value(self.den)
        nn = poly_const_value(self.num)
        if dn is None or nn is None:
            return None
        return nn / dn

    @property
    def atoms(self) -> set:
        return poly_atoms(self.num) | poly_atoms(self.den)

    @property
    def is_linear(self) -> bool:
        """True iff this is a polynomial of total degree <= 1 with integer
        exponents — i.e. inside the QF_LRA fragment."""
        if not self.is_polynomial:
            return False
        for m in self.num:
            deg = Fraction(0)
            for _, v in m:
                if v.denominator != 1 or v < 0:
                    return False
                deg += v
            if deg > 1:
                return False
        return True

    def canonical(self) -> list:
        return [poly_canonical(self.num), poly_canonical(self.den)]

    def __eq__(self, o: object) -> bool:
        return isinstance(o, RatFn) and self.canonical() == o.canonical()

    def __hash__(self) -> int:
        return hash(repr(self.canonical()))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"RatFn({poly_sorted(self.num)}/{poly_sorted(self.den)})"


def _content(p: Poly) -> Fraction:
    """The rational content: the value that makes coefficients primitive integers."""
    from math import gcd

    if not p:
        return Fraction(1)
    nums = [c.numerator for c in p.values()]
    dens = [c.denominator for c in p.values()]
    g = 0
    for n in nums:
        g = gcd(g, abs(n))
    l = 1
    for d in dens:
        l = l * d // gcd(l, d)
    return Fraction(g, l) if g else Fraction(1)


def _normalise(num: Poly, den: Poly) -> Tuple[Poly, Poly]:
    if poly_is_zero(num):
        return {}, poly_const(Fraction(1))
    dc = poly_const_value(den)
    if dc is not None:
        return poly_scale(num, Fraction(1) / dc), poly_const(Fraction(1))
    # Make denominator monic in the canonical monomial order and content-free.
    lead = poly_leading(den)
    assert lead is not None
    _, lc = lead
    inv = Fraction(1) / lc
    num2, den2 = poly_scale(num, inv), poly_scale(den, inv)
    cn, cd = _content(num2), _content(den2)
    if cd != 0 and cn != 0:
        k = cn / cd
        # Scale so the denominator is content-1 while preserving the ratio.
        num2 = poly_scale(num2, Fraction(1) / cd)
        den2 = poly_scale(den2, Fraction(1) / cd)
        del k
    return num2, den2
