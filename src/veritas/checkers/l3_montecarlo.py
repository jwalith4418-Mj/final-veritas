"""
L3 — seeded Monte Carlo / QMC. Class **A2** (Statistical) (ARCHITECTURE §6.3).

Guarantee, precisely: ``P[φ] ⋈ p`` at confidence 1−δ **under the declared input
distributions**, with reported estimator variance. Never convertible upward: a
million samples is still A2 (Conservativity, §1.2).

Two disciplines are enforced here rather than documented:

1. **Bracketing (§6.3 redundancy rule).** Every L3 estimate is bracketed by an
   L1 enclosure where expressible. If the sound enclosure and the sampled
   estimate disagree, the enclosure wins and the estimator is quarantined — a
   `SoundnessIncident`, not a data point (§12).
2. **CI straddling the threshold → INCONCLUSIVE**, never a guess (§12).

The RNG is a counter-based generator seeded from (seed, judgment id, symbol):
sampling is therefore a pure function of the certificate's replay bundle, and
replay is bit-identical across machines and Python versions.
"""

from __future__ import annotations

import hashlib
import struct
from functools import lru_cache
from fractions import Fraction
from typing import Optional, Tuple, TypedDict

from ..celv.ast import ProbBound
from ..judgment.model import Distribution, Judgment, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, inconclusive, register, unverifiable
from .interval import Interval
from .l1_interval import OutsideEnvelope, eval_prop, resolve_intervals
from .l2_smt import SoundnessIncident

DEFAULT_SAMPLES = 20000
DEFAULT_DELTA = Fraction(1, 100)  # 99% confidence


def _u01(seed: int, jid: str, symbol: str, i: int) -> Fraction:
    """Counter-based uniform in [0,1) with 53 bits of entropy, exactly rational.

    Deterministic across platforms: derived from BLAKE2b, not from any host RNG.
    """
    h = hashlib.blake2b(
        f"{jid}|{symbol}|{i}".encode(), key=struct.pack("<Q", seed & ((1 << 64) - 1)), digest_size=8
    ).digest()
    n = int.from_bytes(h, "big") >> 11  # 53 bits
    return Fraction(n, 1 << 53)


def _sample(d: Distribution, u: Fraction, u2: Fraction) -> Fraction:
    p = dict(d.params)
    if d.family == "uniform":
        return p["lo"] + (p["hi"] - p["lo"]) * u
    if d.family == "triangular":
        lo, hi = p["lo"], p["hi"]
        mode = p.get("mode", (lo + hi) / 2)
        fc = (mode - lo) / (hi - lo)
        if u < fc:
            return lo + _sqrt_f(u * (hi - lo) * (mode - lo))
        return hi - _sqrt_f((1 - u) * (hi - lo) * (hi - mode))
    if d.family == "normal":
        return p["mean"] + p["sd"] * _box_muller(u, u2)
    if d.family == "lognormal":
        z = _box_muller(u, u2)
        return _exp_f(p["mu"] + p["sigma"] * z)
    raise OutsideEnvelope(f"undeclared distribution family {d.family!r}")


def _sqrt_f(x: Fraction) -> Fraction:
    from .interval import rational_sqrt

    return rational_sqrt(x, digits=20)


def _exp_f(x: Fraction) -> Fraction:
    from .interval import _exp_bounds

    lo, hi = _exp_bounds(x)
    return (lo + hi) / 2


def _ln_f(x: Fraction) -> Fraction:
    from .interval import _ln_bounds

    lo, hi = _ln_bounds(x)
    return (lo + hi) / 2


#: Grid the sampling path quantises intermediates onto (see `_ln_sample`).
_SAMPLE_GRID = 10**15


def _q(x: Fraction) -> Fraction:
    """Quantise onto `_SAMPLE_GRID`. Deterministic; caps denominator growth."""
    return Fraction(round(x * _SAMPLE_GRID), _SAMPLE_GRID)


def _ln_sample(x: Fraction) -> Fraction:
    """ln(x) for the *sampling* path only, at sampling precision.

    `_ln_f` bisects for 80 iterations against a 60-term Taylor `_exp_bounds`,
    i.e. several thousand exact-rational operations per draw, with denominators
    compounding through the Box-Muller chain. That cost is what made a single
    20 000-sample L3 check take minutes and left the checker effectively
    untestable.

    A draw does not need a *sound* logarithm: it needs a deterministic one. The
    sampling error is already inside the reported Wilson interval by
    construction (L3 is A2), whereas replay must be bit-identical across
    machines. So this keeps exact rational arithmetic -- no libm, no platform
    dependence -- and buys speed by asking for 15 significant digits instead of
    80 bisection steps, then quantising so denominators cannot compound.

    Precision is far tighter than the sampling noise it feeds: with 10**15
    granularity the induced error in a draw is many orders of magnitude below
    the 1/sqrt(n) width of any interval this checker can report.
    """
    from .interval import _ln_bounds

    lo, hi = _ln_bounds(x, iters=52)
    return _q((lo + hi) / 2)


def _box_muller(u1: Fraction, u2: Fraction) -> Fraction:
    """Rational Box–Muller. Exact-rational trig via a truncated series; the
    result is an *estimate*, which is admissible because L3 is A2 by
    construction — the sampling error is inside the reported CI."""

    if u1 == 0:
        u1 = Fraction(1, 1 << 53)
    r2 = -2 * _ln_sample(u1)
    r = _q(_sqrt_f(r2))
    theta = _q(2 * _PI * u2)
    return _q(r * _cos(theta))


_PI = Fraction(314159265358979323846264338327950288419716939937510, 10**50)


def _cos(x: Fraction, terms: int = 24) -> Fraction:
    # Range-reduce to [-pi, pi]
    two_pi = 2 * _PI
    k = (x / two_pi).__floor__()
    x = x - k * two_pi
    if x > _PI:
        x -= two_pi
    s = Fraction(0)
    term = Fraction(1)
    for n in range(terms):
        s += term
        term = -term * x * x / ((2 * n + 1) * (2 * n + 2))
    return s


@lru_cache(maxsize=256)
def _sound_z_cached(delta: Fraction) -> Fraction:
    return _sound_z_impl(delta)


def sound_z(delta: Fraction) -> Fraction:
    """Cached front door. `_sound_z_impl` carries the argument and the proof."""
    if not isinstance(delta, Fraction):
        delta = Fraction(delta).limit_denominator(10**12)
    return _sound_z_cached(delta)


def _sound_z_impl(delta: Fraction) -> Fraction:
    """A rational **upper** bound on the two-sided normal quantile z = Φ⁻¹(1−δ/2).

    Rounding z upward widens the interval, which is the sound direction: a wider
    CI can only make a decision INCONCLUSIVE, never make a false one confident.

    For tabulated δ the tabulated value (already rounded up) is used. For any
    other δ the bound is *derived*, not guessed, from the Chernoff bound on the
    Gaussian upper tail::

        Q(z) ≤ exp(−z²/2)   for z ≥ 0

    so Q(z) ≤ δ/2 is implied by z ≥ √(2·ln(2/δ)). Every intermediate quantity is
    taken from the *upper* end of its rational enclosure, so the result is a
    genuine upper bound with no floating point anywhere on the path.

    This replaces a constant fallback of z = 3, which was documented as
    "conservative ... never narrower" and was in fact **unsound for every
    δ < 1/1000**: at δ = 10⁻⁴ the required quantile is 3.891 and at δ = 10⁻⁶ it
    is 4.892. The old fallback therefore reported a CI *narrower* than the
    requested confidence justifies, at assurance A2 -- and it failed harder the
    more confidence the caller asked for, so the error was anti-correlated with
    caution. That is the same defect shape this project exists to oppose.
    """
    # Callers (and older tests) may pass a float. Coerce before any rational
    # arithmetic: `Fraction(2) / 0.95` silently returns a *float*, which would
    # then be handed to the rational enclosure helpers and blow up -- or worse,
    # quietly reintroduce floating point onto a soundness-critical path.
    delta = Fraction(delta).limit_denominator(10**12) if not isinstance(delta, Fraction) else delta
    if delta <= 0 or delta >= 1:
        raise ValueError(f"delta must lie in (0, 1); got {delta}")
    tabulated = _Z_TABLE.get(delta)
    if tabulated is not None:
        return tabulated
    from .interval import _ln_bounds, rational_sqrt

    # upper bound on ln(2/δ) -> upper bound on 2·ln(2/δ) -> upper bound on its sqrt
    ln_hi = _ln_bounds(Fraction(2) / delta)[1]
    if ln_hi <= 0:  # δ ≥ 2: excluded by the guard above, but never divide by trust
        return Fraction(1)
    z = rational_sqrt(2 * ln_hi, digits=30, up=True)
    # Quantise UP onto a fixed grid. The bisection in `_ln_bounds` yields
    # denominators around 2**80; squaring that inside Wilson makes the exact
    # rational arithmetic explode (seconds per interval, growing without bound).
    # Rounding up onto a 10**9 grid costs at most 1e-9 of extra width -- always
    # in the sound direction -- and keeps every downstream denominator small.
    return _ceil_grid(z, _Z_GRID)


#: Denominator of the grid `sound_z` quantises onto. 1e-9 of slack is far below
#: any width that could change a decision, and bounds the arithmetic cost.
_Z_GRID = 10**9


def _ceil_grid(x: Fraction, grid: int) -> Fraction:
    """Smallest multiple of 1/grid that is >= x. Never rounds down."""
    return Fraction(-((-x.numerator * grid) // x.denominator), grid)


def wilson_interval(k: int, n: int, delta: Fraction) -> Tuple[Fraction, Fraction]:
    """Wilson score interval — valid at small n and near 0/1, unlike the normal
    approximation. z is a rational **upper** bound on the (1-δ/2) normal quantile,
    so the interval is never narrower than the requested confidence justifies."""
    if n <= 0:
        raise ValueError("wilson_interval requires n > 0")
    if not 0 <= k <= n:
        raise ValueError(f"hits {k} outside [0, {n}]")
    z = sound_z(delta)
    p = Fraction(k, n)
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    inner = p * (1 - p) / n + z2 / (4 * n * n)
    # Round the half-width UP. Two reasons, both soundness:
    #   - a wider interval can only turn a decision INCONCLUSIVE, never turn a
    #     wrong decision confident;
    #   - at k=0 (resp. k=n) the exact Wilson bound is exactly 0 (resp. 1), and
    #     a half-width rounded *down* leaves the bound epsilon inside the unit
    #     interval, so the estimator reports a strictly positive probability for
    #     an event it never observed. Rounding up makes the clamp exact.
    from .interval import rational_sqrt
    # Quantise `inner` UP before taking its root: z**2 carries a 10**18
    # denominator and the exact sqrt of that is both enormous and pointless.
    # Enlarging `inner` can only enlarge the half-width, so the direction is
    # sound; the grid bounds the arithmetic.
    inner = _ceil_grid(inner, _Z_GRID)
    half = _ceil_grid((z * rational_sqrt(inner, digits=20, up=True)) / denom, _Z_GRID)
    lo = max(Fraction(0), centre - half)
    hi = min(Fraction(1), centre + half)
    return lo, hi


#: Rational upper bounds on normal quantiles (rounded *up* -> wider CI -> sound).
_Z_TABLE = {
    Fraction(1, 20): Fraction(1960, 1000),
    Fraction(1, 100): Fraction(2576, 1000),
    Fraction(1, 1000): Fraction(3291, 1000),
}


class _CheckerFields(TypedDict):
    interval: tuple[str, str]
    checker: str
    checker_version: str


class L3MonteCarloChecker:
    id = "L3.mc"
    version = "1.0.0"
    level = "L3"
    gate_only = False
    assurance = Assurance.A2

    def admits(self, j: Judgment) -> bool:
        return isinstance(j.proposition, ProbBound)

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        if j.missing:
            return unverifiable(j, "MISSING_BINDINGS", self)
        p = j.proposition
        if not isinstance(p, ProbBound):
            return unverifiable(j, "NOT_A_PROBABILISTIC_BOUND", self)
        dists = {b.symbol: b for b in j.bindings if b.distribution is not None}
        if not dists:
            return unverifiable(j, "NO_DECLARED_DISTRIBUTIONS", self)

        n = req.samples if req.samples is not None else DEFAULT_SAMPLES
        if n <= 0:
            raise ValueError(f"sample budget must be positive; got {n}")
        hits = 0
        fixed = {
            b.symbol: Interval.point(value)
            for b in j.bindings
            if (value := b.si_value) is not None
        }
        for b in j.bindings:
            if b.interval is not None:
                iv = b.si_interval
                assert iv is not None
                fixed[b.symbol] = Interval.of(iv[0], iv[1])
        try:
            for i in range(n):
                env = dict(fixed)
                for sym, b in sorted(dists.items()):
                    from ..celv.dimensions import lookup_unit

                    u1 = _u01(req.seed, j.id, sym, i)
                    u2 = _u01(req.seed, j.id, sym + "#2", i)
                    assert b.distribution is not None
                    raw = _sample(b.distribution, u1, u2)
                    env[sym] = Interval.point(lookup_unit(b.unit).to_si(raw))
                r = eval_prop(p.inner, env)
                if r is True:
                    hits += 1
                elif r is None:
                    return inconclusive("SAMPLE_INCONCLUSIVE", self, Assurance.A2)
        except OutsideEnvelope as e:
            return unverifiable(j, f"OUTSIDE_ENVELOPE:{e}", self)

        lo, hi = wilson_interval(hits, n, DEFAULT_DELTA)
        bound = Fraction(p.bound)
        op = p.op
        self._bracket_check(j, lo, hi)

        decided = _decide(op, lo, hi, bound)
        ci = (str(lo), str(hi))
        common: _CheckerFields = dict(
            interval=ci,
            checker=self.id,
            checker_version=self.version,
        )
        if decided is None:
            return Verdict(
                VerdictKind.INCONCLUSIVE,
                Assurance.A2,
                reason="CI_STRADDLES_THRESHOLD",
                proof=None, **common,
            )
        est = {
            "type": "monte_carlo",
            "samples": n,
            "hits": hits,
            "point_estimate": str(Fraction(hits, n)),
            "confidence": str(1 - DEFAULT_DELTA),
            "method": "wilson_score",
            "seed": req.seed,
        }
        if decided:
            return Verdict(VerdictKind.PASS, Assurance.A2, witness=None, proof=est, **common)
        return Verdict(VerdictKind.FAIL, Assurance.A2, witness=est, proof=None, **common)

    def _bracket_check(self, j: Judgment, lo: Fraction, hi: Fraction) -> None:
        """§6.3 redundancy rule: bracket the estimate by an L1 enclosure where
        expressible. If the enclosure proves the inner proposition always holds
        (or never holds), the sampled CI must contain 1 (or 0)."""
        p = j.proposition
        assert isinstance(p, ProbBound)
        try:
            env = resolve_intervals(j)
            enclosed = eval_prop(p.inner, env)
        except (OutsideEnvelope, ValueError):
            return
        if enclosed is True and hi < 1:
            raise SoundnessIncident(
                f"L1 enclosure proves the inner proposition always holds, but the L3 "
                f"estimate's CI is [{lo}, {hi}] which excludes 1. The enclosure wins "
                f"(Conservativity); the estimator is quarantined (ARCHITECTURE §12)."
            )
        if enclosed is False and lo > 0:
            raise SoundnessIncident(
                f"L1 enclosure proves the inner proposition never holds, but the L3 "
                f"estimate's CI is [{lo}, {hi}] which excludes 0. The enclosure wins "
                f"(Conservativity); the estimator is quarantined (ARCHITECTURE §12)."
            )


def _decide(op: str, lo: Fraction, hi: Fraction, bound: Fraction) -> Optional[bool]:
    if op == ">=":
        if lo >= bound:
            return True
        if hi < bound:
            return False
        return None
    if op == ">":
        if lo > bound:
            return True
        if hi <= bound:
            return False
        return None
    if op == "<=":
        if hi <= bound:
            return True
        if lo > bound:
            return False
        return None
    if op == "<":
        if hi < bound:
            return True
        if lo >= bound:
            return False
        return None
    if op == "=":
        return None  # a point probability is never decidable from a CI
    return None


CHECKER = register(L3MonteCarloChecker())
