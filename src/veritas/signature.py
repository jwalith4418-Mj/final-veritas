"""
The weakest-link signature (V5 — replaces the assurance scalar as the carried
algebraic object; the lattice becomes its display projection).

The V4 meet collapses a derivation DAG to one lattice point. That is lossy in
the dimension portfolio buyers care about: a certificate with one A3 link among
ten A0 links and a certificate with ten A3 links both display "A3", but a
programme composed of a thousand of each has wildly different risk
concentration. The signature carries what the scalar destroys: the *multiset of
meet-determining supports* — how many links sit at each class, and which stages
they are.

Laws (all tested in test_v5_primitives.py):

  * **Projection consistency.** `sig.assurance == meet of its support classes`.
    The V4 lattice law is preserved as a theorem *about* the projection, so
    every existing certificate reading remains true verbatim.
  * **Compositionality.** `compose(a, b)` is the multiset union: composition
    accumulates weak links instead of forgetting them. Associative and
    commutative by construction.
  * **Monotone display.** Composition can only weaken or preserve the projected
    assurance — Conservativity survives the generalization.

The signature is small (a counter over a 5-symbol alphabet plus stage labels),
content-addressable, and derivable from any existing certificate — so adoption
is a pure addition: V4.2 certificates gain signatures without changing meaning.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

from .celv.canonical import hash_obj
from .judgment.certificate import Certificate
from .lattice import Assurance, DerivationStep


@dataclass(frozen=True)
class WeakestLinkSignature:
    """Multiset of (assurance class -> count) plus the weakest stages by name."""

    #: class value -> number of derivation links at that class
    counts: Tuple[Tuple[str, int], ...]
    #: stage names sitting at the projected (weakest) class
    weakest_stages: Tuple[str, ...]

    # -- projection ------------------------------------------------------

    @property
    def assurance(self) -> Assurance:
        """The V4 lattice verdict, recovered as a projection of the signature."""
        classes = [Assurance(v) for v, n in self.counts if n > 0]
        if not classes:
            return Assurance.UNTRUSTED
        out = classes[0]
        for a in classes[1:]:
            out = out.meet(a)
        return out

    @property
    def concentration(self) -> Tuple[str, int]:
        """(weakest class, how many links sit there) — the risk-concentration
        number the scalar could not express. ('A3', 1) and ('A3', 10) display
        the same badge and are very different portfolios."""
        w = self.assurance
        n = dict(self.counts).get(w.value, 0)
        return (w.value, n)

    @property
    def id(self) -> str:
        return hash_obj({"counts": list(self.counts), "weakest": list(self.weakest_stages)})

    def as_dict(self) -> Dict[str, object]:
        return {
            "counts": {v: n for v, n in self.counts},
            "weakest_stages": list(self.weakest_stages),
            "projected_assurance": self.assurance.value,
            "concentration": list(self.concentration),
        }


def signature_of(derivation: Sequence[DerivationStep]) -> WeakestLinkSignature:
    """Derive the signature from any derivation DAG — including every already-
    emitted V4.2 certificate, which is what makes this a pure addition."""
    c: Counter = Counter(s.assurance.value for s in derivation)
    meet = None
    for s in derivation:
        meet = s.assurance if meet is None else meet.meet(s.assurance)
    weak = tuple(sorted(s.stage for s in derivation if meet is not None and s.assurance == meet))
    return WeakestLinkSignature(
        counts=tuple(sorted(c.items())),
        weakest_stages=weak,
    )


def signature_of_certificate(cert: Certificate) -> WeakestLinkSignature:
    return signature_of(cert.derivation)


def compose(*sigs: WeakestLinkSignature) -> WeakestLinkSignature:
    """Multiset union: composing certificates accumulates their weak links.

    Associative, commutative; the projected assurance of the composition equals
    the meet of the components' projections (tested), so Conservativity extends
    to portfolios without modification.
    """
    total: Counter = Counter()
    for s in sigs:
        total.update(dict(s.counts))
    if not total:
        return WeakestLinkSignature(counts=(), weakest_stages=())
    meet = None
    for v in total:
        a = Assurance(v)
        meet = a if meet is None else meet.meet(a)
    # weakest stages of the composition = union of components' stages that sit
    # at the composed meet. (A previous version computed this with a
    # `dict(s.counts).get(meet.value, 0) or True` filter -- always true, so it
    # unioned *every* stage regardless of the meet, and was in any case
    # immediately overwritten by the assignment below. Removed: it was dead and,
    # had it been live, wrong.)
    weak = tuple(sorted({
        st
        for s in sigs
        for st in (s.weakest_stages if s.assurance == meet else ())
    }))
    return WeakestLinkSignature(counts=tuple(sorted(total.items())), weakest_stages=weak)
