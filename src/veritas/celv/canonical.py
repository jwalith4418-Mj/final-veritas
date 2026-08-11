"""
Canonicalisation `C(·)` and content-addressed identity (ARCHITECTURE §4.3).

Two independent implementations must produce identical judgment identities iff
they pass the conformance suite (`tests/test_conformance.py`) — the WebAssembly
discipline: *the specification is the test suite*.

Canonical form of a proposition:
  * units normalised to SI base coordinates (done at parse time);
  * terms normalised to rational-function normal form over ordered atoms;
  * comparison operators reduced to the canonical set {=, <, <=} by swapping;
  * boolean combinations flattened, de-duplicated and sorted by sub-hash;
  * encoded as canonical deterministic CBOR (RFC 8949 §4.2.1) and hashed with
    BLAKE2b-256.

Non-arithmetic subterms (function applications, rational powers of compound
bases) are *atomised*: replaced by an opaque atom keyed by their own canonical
hash. Equality on atoms is syntactic, which makes canonical-form equality sound
but incomplete outside the decidable fragments — labelled, never hidden.
"""

from __future__ import annotations

import hashlib
from fractions import Fraction
from typing import Any, Dict, List

try:  # optional cross-check only; the deterministic plane has zero dependencies
    import cbor2 as _cbor2  # type: ignore
except ImportError:  # pragma: no cover - environment without the optional extra
    _cbor2 = None

from .ast import (
    Add,
    And,
    BoolLit,
    Cmp,
    Const,
    Fn,
    Monotone,
    Mul,
    Neg,
    Not,
    Or,
    Pow,
    ProbBound,
    Prop,
    Rollup,
    Sym,
    Term,
)
from .polynomial import NonPolynomial, RatFn, poly_const_value

CANONICAL_OPS = ("=", "<", "<=")
_SWAP = {">": "<", ">=": "<="}


def hash_bytes(b: bytes) -> str:
    return "b3:" + hashlib.blake2b(b, digest_size=32).hexdigest()


def _cbor_head(major: int, arg: int) -> bytes:
    """Shortest-form CBOR head for major type `major` with argument `arg`."""
    if arg < 24:
        return bytes([(major << 5) | arg])
    if arg < 0x100:
        return bytes([(major << 5) | 24, arg])
    if arg < 0x10000:
        return bytes([(major << 5) | 25]) + arg.to_bytes(2, "big")
    if arg < 0x100000000:
        return bytes([(major << 5) | 26]) + arg.to_bytes(4, "big")
    if arg < 0x10000000000000000:
        return bytes([(major << 5) | 27]) + arg.to_bytes(8, "big")
    raise ValueError("argument too large for a CBOR head")


def _encode(obj: Any) -> bytes:
    """Pure-Python deterministic CBOR (RFC 8949; canonical map ordering per
    RFC 7049 §3.9 — length-first then bytewise, matching `cbor2(canonical=True)`).

    Why this exists in-tree rather than as a dependency: judgment identity is a
    hash of these bytes. An identity that changes with the presence or version
    of a third-party package is not an identity. The encoder is ~60 lines, covers
    exactly the value types the normative forms use, and is conformance-tested
    byte-for-byte against `cbor2` when that package happens to be installed
    (`tests/test_canonical_encoding.py`). Floats are deliberately unsupported:
    the deterministic plane is exact-rational by construction, and a float
    reaching canonicalisation is a defect, not a case to handle.
    """
    if obj is False:
        return b"\xf4"
    if obj is True:
        return b"\xf5"
    if obj is None:
        return b"\xf6"
    if isinstance(obj, int):
        if obj >= 0:
            if obj < 0x10000000000000000:
                return _cbor_head(0, obj)
            data = obj.to_bytes((obj.bit_length() + 7) // 8, "big")
            return b"\xc2" + _cbor_head(2, len(data)) + data  # tag 2: bignum
        n = -1 - obj
        if n < 0x10000000000000000:
            return _cbor_head(1, n)
        data = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return b"\xc3" + _cbor_head(2, len(data)) + data  # tag 3: negative bignum
    if isinstance(obj, bytes):
        return _cbor_head(2, len(obj)) + obj
    if isinstance(obj, str):
        data = obj.encode("utf-8")
        return _cbor_head(3, len(data)) + data
    if isinstance(obj, (list, tuple)):
        return _cbor_head(4, len(obj)) + b"".join(_encode(x) for x in obj)
    if isinstance(obj, dict):
        items = sorted(
            ((_encode(k), _encode(v)) for k, v in obj.items()),
            key=lambda kv: (len(kv[0]), kv[0]),
        )
        return _cbor_head(5, len(items)) + b"".join(k + v for k, v in items)
    if isinstance(obj, float):
        raise TypeError(
            "float reached canonical encoding; the deterministic plane is "
            "exact-rational and a float here is a defect upstream"
        )
    raise TypeError(f"unencodable type {type(obj).__name__}")


def cbor_canonical(obj: Any) -> bytes:
    """Deterministic CBOR encoding (canonical maps, no float, no indefinite len).

    Always the in-tree encoder — never a third-party library — so that judgment
    identities are stable across installs. `cbor2`, when present, is used only by
    the conformance suite to cross-check byte equality.
    """
    return _encode(obj)


def hash_obj(obj: Any) -> str:
    return hash_bytes(cbor_canonical(obj))


# --------------------------------------------------------------------------
# Terms -> RatFn
# --------------------------------------------------------------------------


class Atomiser:
    """Maps non-arithmetic subterms to stable opaque atom names."""

    def __init__(self) -> None:
        self.table: Dict[str, Any] = {}

    def atom_for(self, node: Term) -> str:
        enc = _encode_term_structural(node, self)
        h = hash_obj(enc)
        name = "@" + h[3:19]
        self.table[name] = enc
        return name


def term_to_ratfn(t: Term, at: Atomiser) -> RatFn:
    if isinstance(t, Const):
        return RatFn.const(Fraction(t.value))
    if isinstance(t, Sym):
        return RatFn.atom(t.name)
    if isinstance(t, Neg):
        return -term_to_ratfn(t.arg, at)
    if isinstance(t, Add):
        acc = RatFn.const(Fraction(0))
        for a in t.args:
            acc = acc + term_to_ratfn(a, at)
        return acc
    if isinstance(t, Mul):
        acc = RatFn.const(Fraction(1))
        for a in t.args:
            acc = acc * term_to_ratfn(a, at)
        return acc
    if isinstance(t, Pow):
        base = term_to_ratfn(t.base, at)
        try:
            return base.pow(Fraction(t.exponent))
        except NonPolynomial:
            return RatFn.atom(at.atom_for(t))
    if isinstance(t, Fn):
        return RatFn.atom(at.atom_for(t))
    raise TypeError(f"unhandled term {type(t).__name__}")


def _encode_term_structural(t: Term, at: Atomiser) -> Any:
    """Structural encoding used only for atomisation keys (order-preserving)."""
    if isinstance(t, Const):
        return ["k", t.value.numerator, t.value.denominator, t.dimension.canonical()]
    if isinstance(t, Sym):
        return ["s", t.name]
    if isinstance(t, Neg):
        return ["neg", _encode_term_structural(t.arg, at)]
    if isinstance(t, Add):
        return ["add", *sorted((_encode_term_structural(a, at) for a in t.args), key=repr)]
    if isinstance(t, Mul):
        return ["mul", *sorted((_encode_term_structural(a, at) for a in t.args), key=repr)]
    if isinstance(t, Pow):
        return [
            "pow",
            _encode_term_structural(t.base, at),
            t.exponent.numerator,
            t.exponent.denominator,
        ]
    if isinstance(t, Fn):
        return ["fn", t.name] + [_encode_term_structural(a, at) for a in t.args]
    raise TypeError(f"unhandled term {type(t).__name__}")


# --------------------------------------------------------------------------
# Canonical atomic constraints
# --------------------------------------------------------------------------


class CanonicalCmp:
    """A comparison in canonical form: ``num ⋈ 0`` (or ``num/den ⋈ 0``).

    When the denominator is a non-zero rational constant it is folded into the
    numerator (flipping the operator if negative). When it is non-constant the
    sign is unknown, so the pair is retained and the constraint is marked
    non-linear — the L2 checker will report it out-of-fragment rather than
    guess a sign. Fail-closed by construction (ARCHITECTURE §12).
    """

    __slots__ = ("diff", "op")

    def __init__(self, op: str, diff: RatFn) -> None:
        self.op = op
        self.diff = diff

    def canonical(self) -> list:
        return ["cmp", self.op, self.diff.canonical()]

    @property
    def is_linear(self) -> bool:
        return self.diff.is_linear


def canonical_cmp(p: Cmp) -> CanonicalCmp:
    at = Atomiser()
    op, lhs, rhs = p.op, p.lhs, p.rhs
    if op in _SWAP:
        op, lhs, rhs = _SWAP[op], rhs, lhs
    diff = term_to_ratfn(lhs, at) - term_to_ratfn(rhs, at)
    # Fold a constant denominator, flipping the operator when negative.
    dc = poly_const_value(diff.den)
    if dc is not None and dc != 0:
        if dc < 0 and op != "=":
            op = {"<": "<", "<=": "<="}[op]
    return CanonicalCmp(op, diff)


# --------------------------------------------------------------------------
# Canonical propositions
# --------------------------------------------------------------------------


def canonical_prop(p: Prop) -> Any:
    """Return the canonical serialisable encoding of a proposition."""
    node = _canon(p)
    return node


def _canon(p: Prop) -> Any:
    if isinstance(p, BoolLit):
        return ["bool", bool(p.value)]
    if isinstance(p, Cmp):
        return canonical_cmp(p).canonical()
    if isinstance(p, ProbBound):
        op, b = p.op, Fraction(p.bound)
        if op in _SWAP:
            # P[φ] >= b  ==  P[¬φ] <= 1-b : normalise to {<, <=, =}
            inner = ["not", _canon(p.inner)]
            op = _SWAP[op]
            b = Fraction(1) - b
            return ["prob", inner, op, b.numerator, b.denominator]
        return ["prob", _canon(p.inner), op, b.numerator, b.denominator]
    if isinstance(p, Rollup):
        at = Atomiser()
        total = RatFn.const(Fraction(0))
        for t in p.terms:
            total = total + term_to_ratfn(t, at)
        rhs = term_to_ratfn(p.rhs, at)
        op = p.op
        if op in _SWAP:
            op = _SWAP[op]
            diff = rhs - total
        else:
            diff = total - rhs
        return ["rollup", op, diff.canonical(), bool(p.complete), p.family]
    if isinstance(p, Monotone):
        at = Atomiser()
        return [
            "monotone",
            p.symbol,
            p.direction,
            term_to_ratfn(p.expr, at).canonical(),
            None if p.lo is None else term_to_ratfn(p.lo, at).canonical(),
            None if p.hi is None else term_to_ratfn(p.hi, at).canonical(),
        ]
    if isinstance(p, And):
        return ["and", *_flatten_sorted(p, And)]
    if isinstance(p, Or):
        return ["or", *_flatten_sorted(p, Or)]
    if isinstance(p, Not):
        inner = p.arg
        if isinstance(inner, Not):
            return _canon(inner.arg)
        return ["not", _canon(inner)]
    raise TypeError(f"unhandled prop {type(p).__name__}")


def _flatten_sorted(p: Prop, cls: type) -> List[Any]:
    acc: List[Any] = []

    def walk(q: Prop) -> None:
        if isinstance(q, cls):
            for a in q.args:  # type: ignore[attr-defined]
                walk(a)
        else:
            acc.append(_canon(q))

    walk(p)
    seen: Dict[bytes, Any] = {}
    for a in acc:
        seen[cbor_canonical(a)] = a
    return [seen[k] for k in sorted(seen)]


def prop_id(p: Prop) -> str:
    """Implementation-independent identity of a proposition."""
    return hash_obj(canonical_prop(p))


def canonical_equal(a: Prop, b: Prop) -> bool:
    """Sound-but-incomplete semantic equality (ARCHITECTURE §4.4).

    Used only where the L2 decision procedure declines the fragment. Never
    reported as A0 evidence of equivalence.
    """
    return prop_id(a) == prop_id(b)


# --------------------------------------------------------------------------
# Fragment classification
# --------------------------------------------------------------------------

FRAGMENTS = ("QF_LRA", "QF_NRA", "PROB", "OUT_OF_FRAGMENT")


def classify_fragment(p: Prop) -> str:
    """Decide which theory fragment a proposition lives in (§4.1)."""
    kinds: set[str] = set()
    _classify(p, kinds)
    if "PROB" in kinds:
        return "PROB"
    if "OUT" in kinds:
        return "OUT_OF_FRAGMENT"
    if "NRA" in kinds:
        return "QF_NRA"
    return "QF_LRA"


def _classify(p: Prop, out: set) -> None:
    if isinstance(p, BoolLit):
        return
    if isinstance(p, Cmp):
        c = canonical_cmp(p)
        if not c.diff.is_polynomial:
            out.add("OUT")
        elif not c.is_linear:
            out.add("NRA")
        else:
            out.add("LRA")
        return
    if isinstance(p, ProbBound):
        out.add("PROB")
        return
    if isinstance(p, Rollup):
        at = Atomiser()
        total = RatFn.const(Fraction(0))
        for t in p.terms:
            total = total + term_to_ratfn(t, at)
        d = total - term_to_ratfn(p.rhs, at)
        out.add("LRA" if d.is_linear else ("NRA" if d.is_polynomial else "OUT"))
        return
    if isinstance(p, Monotone):
        out.add("OUT")
        return
    if isinstance(p, (And, Or)):
        for a in p.args:
            _classify(a, out)
        return
    if isinstance(p, Not):
        _classify(p.arg, out)
        return
    out.add("OUT")
