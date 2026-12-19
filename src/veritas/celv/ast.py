"""
CEL-V abstract syntax (ARCHITECTURE §4.1).

The core is deliberately small. Expressiveness is added through *profiles* with
declared checkers, never through core growth.

Grammar (surface syntax in `parser.py`):

    term ::= rational '[' unit ']'          -- dimensioned literal
           | symbol                          -- ontology symbol
           | term ('+'|'-'|'*'|'/') term
           | term '^' rational
           | fn '(' term,* ')'               -- from FUNCTION_ENVELOPES only

    prop ::= term ('='|'<='|'<'|'>='|'>') term
           | 'P' '[' prop ']' ('>='|'<='|'>'|'<'|'=') rational
           | 'sum' '(' family ')' ('='|'<='|'>=') term
           | 'monotone' '(' symbol ',' term ',' term ')'
           | prop ('and'|'or') prop | 'not' prop | '(' prop ')'
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Tuple, TypeGuard

from .dimensions import Dimension

# --------------------------------------------------------------------------
# Terms
# --------------------------------------------------------------------------


class Term:
    """Base class for CEL-V terms."""

    __slots__ = ()


@dataclass(frozen=True)
class Const(Term):
    """A rational literal already normalised to SI base coordinates."""

    value: Fraction
    dimension: Dimension
    #: The unit as written in the source. Retained for round-trip rendering and
    #: for the certificate's human-auditable view; carries no semantics.
    source_unit: str = "1"


@dataclass(frozen=True)
class Sym(Term):
    """An ontology symbol, e.g. ``Beam_42.yield_strength``.

    The symbol's dimension comes from the ontology (Γ), not from the term.
    """

    name: str


@dataclass(frozen=True)
class Add(Term):
    args: Tuple[Term, ...]


@dataclass(frozen=True)
class Mul(Term):
    args: Tuple[Term, ...]


@dataclass(frozen=True)
class Neg(Term):
    arg: Term


@dataclass(frozen=True)
class Pow(Term):
    base: Term
    exponent: Fraction


@dataclass(frozen=True)
class Fn(Term):
    """A function from the fixed library with declared monotonicity / Lipschitz
    envelopes, required for *sound* interval evaluation (L1/A1)."""

    name: str
    args: Tuple[Term, ...]


# --------------------------------------------------------------------------
# Propositions
# --------------------------------------------------------------------------

CMP_OPS = ("=", "<=", "<", ">=", ">")


class Prop:
    """Base class for CEL-V propositions."""

    __slots__ = ()


@dataclass(frozen=True)
class Cmp(Prop):
    op: str
    lhs: Term
    rhs: Term

    def __post_init__(self) -> None:
        if self.op not in CMP_OPS:
            raise ValueError(f"bad comparison operator {self.op!r}")


@dataclass(frozen=True)
class ProbBound(Prop):
    """``P[φ] ⋈ p`` — a probabilistic bound. Discharged only at A2 (§6.1)."""

    inner: Prop
    op: str
    bound: Fraction


@dataclass(frozen=True)
class Rollup(Prop):
    """``Σᵢ tᵢ ⋈ t`` with *declared completeness* of the index family.

    ``complete=False`` means the index family is not known to enumerate every
    contributor; the checker must then treat the sum as a lower bound only.
    Undeclared completeness is a type error, not a default.
    """

    terms: Tuple[Term, ...]
    op: str
    rhs: Term
    complete: bool
    family: str = "unnamed"


@dataclass(frozen=True)
class Monotone(Prop):
    """``monotone(x, t, direction)`` over a declared range."""

    symbol: str
    expr: Term
    direction: str  # "increasing" | "decreasing"
    lo: Term | None = None
    hi: Term | None = None


@dataclass(frozen=True)
class And(Prop):
    args: Tuple[Prop, ...]


@dataclass(frozen=True)
class Or(Prop):
    args: Tuple[Prop, ...]


@dataclass(frozen=True)
class Not(Prop):
    arg: Prop


@dataclass(frozen=True)
class BoolLit(Prop):
    value: bool


# --------------------------------------------------------------------------
# Function library with sound envelopes (§4.1)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class FnEnvelope:
    """Declared properties that make a function soundly evaluable on intervals."""

    name: str
    arity: int
    #: dimension rule: given argument dimensions, return the result dimension
    #: or raise DimensionError.
    dim_rule: str  # "dimensionless" | "same" | "sqrt" | "abs"
    monotone_in: Tuple[str, ...] = field(default_factory=tuple)


FUNCTION_ENVELOPES = {
    "abs": FnEnvelope("abs", 1, "abs"),
    "min": FnEnvelope("min", 2, "same", ("increasing", "increasing")),
    "max": FnEnvelope("max", 2, "same", ("increasing", "increasing")),
    "sqrt": FnEnvelope("sqrt", 1, "sqrt", ("increasing",)),
    "exp": FnEnvelope("exp", 1, "dimensionless", ("increasing",)),
    "ln": FnEnvelope("ln", 1, "dimensionless", ("increasing",)),
}


# --------------------------------------------------------------------------
# Affine well-formedness
# --------------------------------------------------------------------------


class AffineError(TypeError):
    """An offset-unit literal used where only a vector quantity is meaningful."""


def _is_affine_point(t: object) -> TypeGuard[Const]:
    if not isinstance(t, Const):
        return False
    u = t.source_unit
    if not u:
        return False
    from .dimensions import UNIT_REGISTRY

    unit = UNIT_REGISTRY.get(u)
    return unit is not None and not unit.multiplicative


def check_affine_wellformed(node: object) -> None:
    """Refuse offset-unit literals anywhere but a comparison operand.

    degC and degF name *points* on an affine scale, not *vectors*. The parser
    normalises `30[degC]` to 303.15 K, which makes the arithmetic well defined and
    the meaning wrong: `30[degC] + 5[degC]` evaluates to 581.3 K — 308.15 degC —
    when everyone who writes it means 35 degC. Multiplying a point by a scalar is
    meaningless outright.

    So the rule (stated in `dimensions.Unit` and, until this function existed, not
    actually enforced anywhere): an offset-unit literal may appear only as a direct
    operand of a comparison. The rule is deliberately conservative — it also
    refuses the meaningful `30[degC] + 5[K]` — because the cost of refusing a
    meaningful sentence is an error message, and the cost of accepting a
    meaningless one is a confident wrong verdict. Differences of temperature
    *symbols* are unaffected: bindings normalise to absolute kelvin, so
    `T_hot - T_cold` is a correct delta.
    """
    if isinstance(node, Cmp):
        _reject_affine(node.lhs, top=True)
        _reject_affine(node.rhs, top=True)
        return
    if isinstance(node, (And, Or)):
        for a in node.args:
            check_affine_wellformed(a)
        return
    if isinstance(node, Not):
        check_affine_wellformed(node.arg)
        return
    if isinstance(node, ProbBound):
        check_affine_wellformed(node.inner)
        return
    if isinstance(node, Rollup):
        for term in node.terms:
            _reject_affine(term, top=True)
        _reject_affine(node.rhs, top=True)
        return
    if isinstance(node, Monotone):
        _reject_affine(node.expr)
        return
    if isinstance(node, BoolLit):
        return
    raise AffineError(
        f"affine well-formedness is not defined for {type(node).__name__}. This is "
        f"a fail-closed default: a proposition form this checker does not recognise "
        f"is not thereby exempt from it."
    )


def _subterms(t: object) -> Tuple["Term", ...]:
    """The immediate sub-terms of a term node, by structure rather than by guessed
    attribute names — so that adding an AST node without updating this function is
    a loud error rather than a silent hole in the check."""
    if isinstance(t, (Const, Sym)):
        return ()
    if isinstance(t, (Add, Mul)):
        return tuple(t.args)
    if isinstance(t, Neg):
        return (t.arg,)
    if isinstance(t, Pow):
        return (t.base,)
    if isinstance(t, Fn):
        return tuple(t.args)
    raise AffineError(
        f"affine well-formedness is not defined for term node {type(t).__name__}"
    )


def _reject_affine(t: object, top: bool = False) -> None:
    if _is_affine_point(t):
        if top:
            return  # a comparison operand: the one legal position
        raise AffineError(
            f"{t.source_unit} is a point on an affine scale, not a quantity: it may "
            f"appear only as a direct operand of a comparison. "
            f"`30[{t.source_unit}] * 2` and `30[{t.source_unit}] + 5[{t.source_unit}]` "
            f"are meaningless — write the intended quantity in K, or as a difference "
            f"of temperature symbols, instead."
        )
    for sub in _subterms(t):
        _reject_affine(sub)
