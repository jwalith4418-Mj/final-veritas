"""
Genealogical composition (V5 Primitive II — the algebra of unobserved
correlation, replacing the independence assumption in evidence combination).

Knight–Leveson: independently *developed* evidence channels fail *dependently*.
V4.2's threat model declared common-mode failure a residual; this module makes
it representable, bounded, and therefore reducible.

Every evidence channel carries a **genealogy**: the set of informational
ancestors it descends from (handbook edition, training corpus, standards body,
parent organisation, compiler lineage). Two channels' failure correlation is
then an **interval**, not a number:

  * lower edge — from observed joint behaviour (the measurement plane's job);
  * upper edge — from structure: shared ancestry caps assumable independence.
    With no joint observations at all, the Fréchet bounds apply — the widest
    joint distribution consistent with the marginals. That part is settled
    mathematics; the design decision is the law below.

**Law (Pessimal Composition).** Composed failure probability is evaluated at
the worst point of the declared correlation polytope. Independence is never
assumed; it is *purchased* — by genealogical separation (lowers the upper
edge) or by contributed joint-failure observations (raises the lower edge).

Consequences, both deliberate and tested:

  * identical genealogy ⇒ correlation pinned to 1 ⇒ the second attestation is
    worth exactly zero. Flaw 4's provenance basis is the degenerate case.
  * ten unmapped attestations compose to barely more than one. That looks like
    a bug and is the incentive engine: the only ways to raise composed trust
    are to diversify genealogy or contribute independence evidence — the exact
    corpora identified as the platform's moat.

Placement: economics/measurement plane. Nothing here touches a verdict; it
prices how much a *portfolio* of evidence is worth, which the lattice alone
cannot see.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Channel:
    """One evidence channel with a declared failure probability and ancestry."""

    channel_id: str
    #: marginal probability this channel is wrong on a given claim
    p_fail: float
    #: informational ancestors — identifiers of upstream sources
    genealogy: FrozenSet[str]
    #: provenance of the p_fail measurement; unmeasured channels are rejected
    measured_by: str

    def __post_init__(self) -> None:
        if not 0.0 <= self.p_fail <= 1.0:
            raise ValueError("p_fail out of [0,1]")
        if not self.measured_by:
            raise ValueError("channel failure rate requires measurement provenance")
        if not self.genealogy:
            raise ValueError("a channel with no declared genealogy is unanalysable; "
                             "declare at least its own id as ancestor")


def genealogical_distance(a: Channel, b: Channel) -> float:
    """1 − Jaccard(ancestry): 0 = identical descent, 1 = fully disjoint."""
    inter = len(a.genealogy & b.genealogy)
    union = len(a.genealogy | b.genealogy)
    return 1.0 - (inter / union if union else 0.0)


@dataclass(frozen=True)
class CorrelationInterval:
    """[lo, hi] on the correlation of two channels' failure events."""

    lo: float
    hi: float

    def __post_init__(self) -> None:
        if not -1.0 <= self.lo <= self.hi <= 1.0:
            raise ValueError("malformed correlation interval")


def structural_interval(a: Channel, b: Channel,
                        observed_lo: Optional[float] = None) -> CorrelationInterval:
    """The declared polytope edge for one pair.

    Upper edge: identical genealogy pins hi = 1 (no independence may be
    claimed); disjoint genealogy still only *permits* independence (hi bounded
    by distance), it does not grant negative correlation. Lower edge: observed
    joint behaviour if contributed, else 0 (we never assume channels hedge each
    other without evidence).
    """
    d = genealogical_distance(a, b)
    hi = 1.0 - d  # shared descent caps assumable independence
    hi = max(hi, 0.0)
    if d == 0.0:
        hi = 1.0
    lo = 0.0 if observed_lo is None else max(0.0, min(observed_lo, hi))
    return CorrelationInterval(lo=lo, hi=hi)


def pessimal_joint_fail(a: Channel, b: Channel,
                        interval: Optional[CorrelationInterval] = None) -> float:
    """Worst-case P(both fail) over the declared polytope.

    At the pessimal (maximal) correlation r, with marginals pa, pb:
        P(both) = min(pa, pb) at r = 1  (comonotone — Fréchet upper bound)
        P(both) = pa·pb       at r = 0  (independence)
    linearly interpolated in r between those anchors — a conservative,
    order-preserving bridge that never exceeds the Fréchet upper bound
    min(pa, pb) and never dips below the independent product for r ≥ 0.
    """
    iv = interval or structural_interval(a, b)
    r = iv.hi  # pessimal point of the polytope
    independent = a.p_fail * b.p_fail
    comonotone = min(a.p_fail, b.p_fail)
    return independent + r * (comonotone - independent)


def portfolio_fail_bound(channels: Sequence[Channel]) -> float:
    """Pessimal P(all channels fail together) for a redundant portfolio.

    Greedy pairwise fold at each step's pessimal correlation. Sound direction:
    the fold never returns less than the true comonotone floor of the weakest
    channel restricted by the most-independent pairing, and never claims more
    diversification than genealogy permits. Deterministic: channels are folded
    in sorted-id order.

    The number a buyer reads: 'your five attestations are, at worst, worth
    this'. If that number disappoints, the remedy is printed by
    `diversification_advice`.
    """
    if not channels:
        raise ValueError("empty portfolio")
    ordered = sorted(channels, key=lambda c: c.channel_id)
    acc = ordered[0]
    p = acc.p_fail
    merged_gen = set(acc.genealogy)
    for c in ordered[1:]:
        virtual = Channel("·acc", p, frozenset(merged_gen), "fold")
        p = pessimal_joint_fail(virtual, c)
        merged_gen |= c.genealogy
    return p


def diversification_advice(channels: Sequence[Channel]) -> Tuple[Tuple[str, str, float], ...]:
    """The pairs whose shared ancestry most caps the portfolio: (id, id,
    distance), ascending — the top rows are where buying one genealogically
    foreign channel most improves the pessimal bound."""
    out = []
    ordered = sorted(channels, key=lambda c: c.channel_id)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            out.append((a.channel_id, b.channel_id, genealogical_distance(a, b)))
    return tuple(sorted(out, key=lambda t: (t[2], t[0], t[1])))
