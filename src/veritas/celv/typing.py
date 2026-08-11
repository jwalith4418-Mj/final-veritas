"""
Dimension inference for CEL-V (ARCHITECTURE §4.1, §6.3 L0).

This module *is* the L0 checker's engine: unit soundness is decided by type
inference over the free abelian group of SI dimensions. It is total, exact and
terminates in time linear in expression size. Its verdicts are class **A0**
(Proved) because a successful inference is a derivation in the dimension
algebra, and the derivation is emitted as the proof object.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Dict, List, Mapping

from .ast import (
    Add,
    And,
    BoolLit,
    Cmp,
    Const,
    Fn,
    FUNCTION_ENVELOPES,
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
from .dimensions import DIMENSIONLESS, Dimension, DimensionError, UndeclaredSymbol


@dataclass
class Context:
    """Γ — the typed binding context over the project ontology (§2.1, §3)."""

    symbol_dims: Dict[str, Dimension] = field(default_factory=dict)

    def declare(self, name: str, dim: Dimension) -> "Context":
        self.symbol_dims[name] = dim
        return self

    def dim_of(self, name: str) -> Dimension:
        try:
            return self.symbol_dims[name]
        except KeyError:
            raise UndeclaredSymbol(name) from None

    def merge(self, other: "Context") -> "Context":
        merged = dict(self.symbol_dims)
        for k, v in other.symbol_dims.items():
            if k in merged and merged[k] != v:
                raise DimensionError(f"conflicting declared dimension for {k!r}")
            merged[k] = v
        return Context(merged)


@dataclass
class DerivationStep:
    """One step of the dimension derivation — the L0 proof object."""

    rule: str
    node: str
    dimension: str

    def as_dict(self) -> Dict[str, str]:
        return {"rule": self.rule, "node": self.node, "dimension": self.dimension}


class DimensionDeriver:
    """Infers dimensions and records a checkable derivation."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.steps: List[DerivationStep] = []

    # ---- terms ---------------------------------------------------------

    def term(self, t: Term) -> Dimension:
        d = self._term(t)
        return d

    def _emit(self, rule: str, node: str, d: Dimension) -> Dimension:
        self.steps.append(DerivationStep(rule, node, str(d)))
        return d

    def _term(self, t: Term) -> Dimension:
        if isinstance(t, Const):
            return self._emit("const", f"{t.value}[{t.source_unit}]", t.dimension)
        if isinstance(t, Sym):
            return self._emit("sym", t.name, self.ctx.dim_of(t.name))
        if isinstance(t, Neg):
            return self._emit("neg", "-", self._term(t.arg))
        if isinstance(t, Add):
            dims = [self._term(a) for a in t.args]
            first = dims[0]
            for i, d in enumerate(dims[1:], start=1):
                if d != first:
                    raise DimensionError(
                        f"additive dimension mismatch: operand 0 has [{first}], "
                        f"operand {i} has [{d}]"
                    )
            return self._emit("add", "+", first)
        if isinstance(t, Mul):
            acc = DIMENSIONLESS
            for a in t.args:
                acc = acc * self._term(a)
            return self._emit("mul", "*", acc)
        if isinstance(t, Pow):
            base = self._term(t.base)
            return self._emit("pow", f"^{t.exponent}", base.pow(Fraction(t.exponent)))
        if isinstance(t, Fn):
            env = FUNCTION_ENVELOPES.get(t.name)
            if env is None:
                raise DimensionError(
                    f"function {t.name!r} has no declared envelope; functions without "
                    f"monotonicity/Lipschitz envelopes cannot be soundly enclosed (§4.1)"
                )
            if len(t.args) != env.arity:
                raise DimensionError(f"{t.name}/{env.arity} applied to {len(t.args)} args")
            dims = [self._term(a) for a in t.args]
            if env.dim_rule == "dimensionless":
                for i, d in enumerate(dims):
                    if not d.is_dimensionless:
                        raise DimensionError(f"{t.name} arg {i} must be dimensionless, got [{d}]")
                return self._emit("fn", t.name, DIMENSIONLESS)
            if env.dim_rule in ("same", "abs"):
                for _i, d in enumerate(dims[1:], start=1):
                    if d != dims[0]:
                        raise DimensionError(f"{t.name} args must share a dimension")
                return self._emit("fn", t.name, dims[0])
            if env.dim_rule == "sqrt":
                return self._emit("fn", t.name, dims[0].pow(Fraction(1, 2)))
        raise DimensionError(f"unhandled term node {type(t).__name__}")

    # ---- propositions --------------------------------------------------

    def prop(self, p: Prop) -> None:
        if isinstance(p, BoolLit):
            return
        if isinstance(p, Cmp):
            ld, rd = self._term(p.lhs), self._term(p.rhs)
            if ld != rd:
                raise DimensionError(
                    f"comparison {p.op!r} between incompatible dimensions [{ld}] and [{rd}]"
                )
            self.steps.append(DerivationStep("cmp", p.op, str(ld)))
            return
        if isinstance(p, ProbBound):
            self.prop(p.inner)
            self.steps.append(DerivationStep("prob", p.op, "1"))
            return
        if isinstance(p, Rollup):
            dims = [self._term(t) for t in p.terms]
            rhs = self._term(p.rhs)
            for i, d in enumerate(dims):
                if d != rhs:
                    raise DimensionError(
                        f"rollup term {i} has [{d}] but the total has [{rhs}]"
                    )
            self.steps.append(DerivationStep("rollup", p.family, str(rhs)))
            return
        if isinstance(p, Monotone):
            self.ctx.dim_of(p.symbol)
            self._term(p.expr)
            self.steps.append(DerivationStep("monotone", p.symbol, "-"))
            return
        if isinstance(p, (And, Or)):
            for a in p.args:
                self.prop(a)
            return
        if isinstance(p, Not):
            self.prop(p.arg)
            return
        raise DimensionError(f"unhandled prop node {type(p).__name__}")


def infer_prop(p: Prop, ctx: Context) -> List[Dict[str, str]]:
    """Type-check a proposition; return the derivation (proof object).

    Raises DimensionError with a human-readable witness on failure.
    """
    d = DimensionDeriver(ctx)
    d.prop(p)
    return [s.as_dict() for s in d.steps]


def infer_term(t: Term, ctx: Context) -> Dimension:
    return DimensionDeriver(ctx).term(t)


def symbols_of(node: Prop | Term) -> List[str]:
    """Collect ontology symbols in deterministic (sorted, deduplicated) order."""
    out: set[str] = set()
    _collect(node, out)
    return sorted(out)


def _collect(node: object, out: set) -> None:
    if isinstance(node, Sym):
        out.add(node.name)
        return
    if isinstance(node, Monotone):
        out.add(node.symbol)
    for attr in ("args", "terms"):
        seq = getattr(node, attr, None)
        if isinstance(seq, tuple):
            for a in seq:
                _collect(a, out)
    for attr in ("lhs", "rhs", "arg", "base", "inner", "expr", "lo", "hi"):
        child = getattr(node, attr, None)
        if child is not None and not isinstance(child, (str, bool, Fraction, int)):
            _collect(child, out)


def dims_from_mapping(m: Mapping[str, Dimension]) -> Context:
    return Context(dict(m))
