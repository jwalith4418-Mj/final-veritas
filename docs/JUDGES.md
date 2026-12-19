# VERITAS in five minutes — for judges, reviewers, and skeptics

*Everything below is verifiable from this repository in under ten minutes of
your time. Commands are given; run them.*

---

## Minute 1 — the problem, in money

Engineering organisations produce a claim once and **re-convince** people of it
endlessly: at design review, at the supplier interface, at the audit, and again
after every revision. Aerospace primes re-verify supplier data they already
verified last quarter; certification bodies re-review documents that changed by
one line; the review cost of a programme scales as

```
Θ(claims × parties × revisions)
```

— and the `parties × revisions` product is why a paperwork change can cost a
launch window. Nothing in DOORS, Jama, or Polarion checks whether the
requirements they manage are even *mutually satisfiable*; nothing an LLM emits
can be re-checked by a stranger without trusting the vendor.

## Minute 2 — the idea, in one invariant

**Trust is conserved.** No computational decision may report more trust than
the evidence supports. Mechanically: every certificate's assurance is the
*meet*, over its whole derivation DAG, of a five-class lattice —

```
A0 Proved  >  A1 Enclosed  >  A2 Sampled  >  A3 Attested  >  UNTRUSTED
```

— where everything a language model says enters at UNTRUSTED, forever, and the
only door upward is a named human signature (A3). This is not a policy; it is
eight machine-checked theorems ([docs/THEOREMS.md](THEOREMS.md)), one of which
makes an over-claiming certificate **unconstructable in memory**.

```bash
pip install -e .            # zero required dependencies, air-gap clean
python -m pytest            # 1361 passed, 0 skipped; incl. exhaustive lattice proofs
```

## Minute 3 — the demo

```bash
veritas demo --html trust.html    # 90 seconds; open trust.html after
```

Fourteen certified judgments across a three-organisation supply chain. A
supplier revises one number. Watch the **computed blast radius** — 8 of 14
conclusions, including the prime's flight certification and its insurance
basis, undermined for a printable reason, while mass and power stay green
because the graph undermines *exactly* the dependent cone (a theorem, T4, not
a feature). One repair; the cone re-certifies; the collapse and the recovery
both replay offline. What normally takes a review meeting three weeks to
discover takes one reachability pass.

**Or check it yourself, live.** The deployed page carries a playground wired to
the same `Engine`: paste a requirement and get a verdict with its assurance
class attached. The **Compile** tab is the AI-native seam — a language model
proposes a formalisation as one untrusted voter among deterministic ones, and
the core adjudicates. No verdict is ever emitted by a model; there is no code
path, and `tests/test_llm_formalizers.py` asserts the absence of one. If the API
is unreachable the panel says so and prints the offline command rather than
inventing a verdict.

## Minute 4 — the evidence

```bash
veritas bench --md BENCHMARKS.md   # regenerate every number below yourself
```

Measured on the shipped, seeded-fault corpus ([BENCHMARKS.md](../BENCHMARKS.md)
has the current numbers and the honest boundary of the claim):

* **100% precision / 100% recall** on four seeded defect classes — including
  the Mars-Climate-Orbiter class, where the violation is visible **only after
  exact rational unit conversion** (lb→kg, lbf·s→N·s);
* **zero findings on clean documents** — the corpus includes prose on purpose,
  and reporting prose as a finding is scored as the false positive it is;
* **every certificate survives independent offline replay**; two full runs are
  byte-identical (the benchmark reports its own finding digest);
* mutation testing run against the invariant core, score published, survivors
  listed rather than hidden.

**New in V4.2 — trust as a dynamical system**, each claim verifiable now:

```bash
python -m pytest tests/test_lifecycle.py -q          # decay never upgrades trust (pinned property)
python -m pytest tests/test_trust_gain_scheduler.py -q  # scheduler ½-bound vs brute-force OPT
veritas failure-matrix                                # how it fails, generated from code
PYTHONPATH=src python tools/scale_bench.py            # linear-time claims, measured not asserted
```

* every certificate has a **half-life**: statistical and attested claims go
  STALE then EVIDENCE_EXPIRED on a versioned policy; a superseded dependency
  caps effective assurance at A3 — the lifecycle plane can only *weaken*
  (`lifecycle/`, tested as a property across every class × age);
* `what_if(revoked)` answers "which conclusions die, in what order do we
  revalidate?" in ~45 ms on a worst-case 10⁴-node graph (measured curve in
  BENCHMARKS.md);
* rechecking is scheduled by an **explicit objective** — expected bits of
  uncertainty removed per unit cost, from Bayes over *measured* checker
  operating characteristics (`veritas bench` now emits them) — with a proven,
  tested ½-approximation bound;
* the threat model and failure matrix are documents generated from or pinned
  to code ([THREAT_MODEL.md](THREAT_MODEL.md),
  [FAILURE_MATRIX.md](FAILURE_MATRIX.md)), including declared *undetectable*
  residuals — because a failure mode you hide is a claim you faked.

Every synthetic number in every example says it is synthetic, in a banner. A
verification company that fabricates evidence in its own demo has answered the
only question that matters about it.

## Minute 5 — why this wins on the axes that matter

**Why now.** LLMs just made engineering claims free to produce and expensive to
trust; the ratio of generated-to-verified assertions is the worst it has ever
been and worsening. Simultaneously, certification regimes (ECSS, DO-178, EU AI
Act conformity) are moving toward machine-readable evidence. The substrate that
makes *judgments* portable is the missing layer between both trends.

**Why this approach.** Everyone else adds a smarter judge. VERITAS removes the
need to trust the judge: verdicts come only from deterministic procedures over
exact arithmetic, carry replayable proof, and the LLM boundary is quarantined
by construction (`test_purity` asserts there is *no code path* from model
output to verdict).

**Why it cannot be trivially copied.** The spec is public — copy it, please;
the conformance suite makes copies interoperable, which grows the standard. The
compounding assets are not in the spec: the corpus of coverage motifs and
contradiction archetypes distilled from real usage (`veritas distill` — the
learning plane, off the trust path by construction), the obligation schemas
distilled from engineer overrides rather than authored, and the ledger history
customers accumulate. Execution is copyable; accumulation is not.

**Why customers stay.** The graph becomes the organisation's memory of *why*
every conclusion held: who attested, on what evidence, superseded when, with
tamper-evident history. Leaving is exportable (deliberately — weak lock-in is
the honest kind); abandoning the accumulated judgment history is what is
expensive.

**The honest limits** are in the README, and they are real: coverage on wild
documents is unmeasured (declared kill-signal #1), zero external users, and the
economics are a model whose every parameter invites replacement
(`veritas price`). This repository does not claim otherwise anywhere — which
is, itself, the product working.

---

*One sentence to remember: when one number changes anywhere in a supply chain,
VERITAS computes exactly which conclusions die, proves why, and replays the
repair — instead of a review meeting finding out.*
