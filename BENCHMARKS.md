# ClaimBench — measured, replayable, seeded-fault benchmark

Every number below was **measured** by `veritas bench` on this machine, on a
corpus that regenerates bit-identically from `--seed 1`. Anyone can
re-run it; the finding digest below is the fixpoint to compare against.

What this measures — and the honest boundary of the claim: the corpus is
generated from phrasings the shipped deterministic fleet can read, so the
recall figures are **recall given formalisation**. Coverage on wild
requirement documents is a different number, is declared kill-signal 1,
and cannot be manufactured by a synthetic benchmark. What a seeded corpus
*can* establish, and does: when a defect is representable, the pipeline
finds it, refuses to invent findings on clean input, and every certificate
it emits survives independent offline replay.

| Metric | Value |
|---|---|
| Corpus | 24 defective + 24 clean documents, seed 1 |
| Statements processed | 575 (432 readable, 143 prose) |
| **Precision** (findings vs seeded truth) | **100.0%** (48 TP / 0 FP) |
| **Recall** (seeded defects found) | **100.0%** (0 missed) |
| False findings on clean documents | 0 of 24 docs |
| Coverage on readable statements | 100.0% |
| Certificates emitted | 624 |
| Certificates surviving offline replay | 624 / 624 |
| Two full runs byte-identical | True |
| Finding digest | `b3:a4f5a7962addfa78682e67210f65c29e` |
| Wall clock | 2.19 s (262 statements/s, single core, pure Python, zero deps) |

## Recall by seeded defect class

| Class | Seeded | Detected | Recall |
|---|---|---|---|
| `bound_conflict` | 12 | 12 | 100.0% |
| `missing_obligation` | 12 | 12 | 100.0% |
| `unit_conversion_violation` | 12 | 12 | 100.0% |
| `value_violates_bound` | 12 | 12 | 100.0% |

`unit_conversion_violation` is the Mars Climate Orbiter class: the stated
value violates the bound **only after exact rational unit conversion**
(lb→kg, lbf·s→N·s, in→mm). A tool that compares numerals misses every one.

## Why these numbers instead of a leaderboard against LLMs

An LLM asked the same questions emits prose, not certificates: no proof
object, no replay bundle, no assurance class, no refusal state. The
comparison VERITAS invites is not "who scores higher" but "whose answer
can a third party re-check offline without trusting the vendor" — and on
that axis the measurable claim is the replay row above. Where a genuine
apples-to-apples exists (requirements-management tools: DOORS, Jama,
Polarion), none executes semantic consistency checking over exact
arithmetic at all; the differential claim is categorical, not numeric,
and is falsifiable by exhibiting one of them finding
`bound_conflict` unaided.

Reproduce: `veritas bench --seed 1 --docs 24 --md BENCHMARKS.md`

*Trust is conserved — including in benchmarks.*

---

## Mutation testing — the verifier of the verifier

The purity suite constrains the plane's *style*; mutation testing measures
whether the tests would notice its *logic* being wrong. `python tools/mutate.py`
applies single-operator mutations (comparison flips, `and`/`or`, `min`/`max`,
`is`/`is not`) to the five modules where a silent logic inversion is most
catastrophic, and re-runs an invariant gate against each. A mutant the gate
still passes is a **survivor** — a real finding (a missing test), unless it is
provably an **equivalent mutant** (a change that cannot alter observable
behaviour), in which case it is recorded in the tool's `EQUIVALENT` registry
with a one-line justification a reviewer can check.

Measured on this repository (reproduce with `python tools/mutate.py`):

| Module | Role | Killed / total | Raw | Effective* | Real survivors |
|---|---|---|---|---|---|
| `lattice.py` | the invariant (meet, Conservativity) | 12 / 15 | 80.0% | **100%** | 0 |
| `graph/vkg.py` | propagation & blast radius | 14 / 14 | 100% | **100%** | 0 |
| `judgment/ledger.py` | tamper-evident history | 19 / 20 | 95.0% | **100%** | 0 |
| `checkers/l1_interval.py` | interval decision procedure | 32 / 33 | 97.0% | **100%** | 0 |
| `celv/lra.py` | Fourier–Motzkin satisfiability | 49 / 67 | 73.1% | **100%** | 0 |
| **total** | | **126 / 149** | **84.6%** | **100%** | **0** |

*\*Effective = killed / (total − documented-equivalent). Both columns are
reported on purpose. The **raw** rate has a denominator the tool does not get to
choose and is the number to distrust first; the **effective** rate reaches 100%
only because every surviving mutant carries a written equivalence argument that
is itself machine-checked (see below). CI gates the raw rate at ≥ 80% precisely
so the effective figure can never be reached by growing the exemption list.*

**The equivalence registry is tamper-evident.** Each exemption is keyed by the
`sha256` fingerprint of the source line it argues about, not by line number. An
earlier line-number keying was silently fragile: inserting a single comment
above the decision procedure rebound sixteen exemptions to unrelated mutants
with no warning. Re-keying by content, plus a `--check-registry` gate that fails
when any exemption matches no live mutant, converts a stale argument into a
build failure. The re-keying also exposed a real survivor the old scheme had
masked — a strict lower bound that a tying non-strict bound could relax, turning
a satisfiable system into a raised `ModelUnsound` — now killed by a regression
test in both `tests/test_decision_procedures.py` and the mutation gate. Totals
above are lower than a naive count because byte-identical duplicate mutants (two
identical operators on one line) are de-duplicated rather than double-counted in
numerator and denominator.

This regime has already earned its keep twice. It surfaced a latent infinite
loop in the Merkle-root construction (`while len(level) >= 1`, which never
terminates on a single node) that power-of-two-only tests missed, and it exposed
a harness hazard where an interrupted run could leave a mutant on disk and make
a *killed* mutant read as a survivor — now fixed by fork-per-mutant isolation
and disabled bytecode caching. Both are the argument for measuring rather than
asserting test strength, made by the tool rather than by this paragraph.

The branch coverage the mutation gate discovered to be essential is mirrored in
`tests/test_decision_procedures.py`, so it is a permanent `pytest` release gate
and not only a mutation-time check. The `celv/lra.py` equivalents are dominated
by the elimination-order *heuristic* (Fourier–Motzkin is sound and complete for
any order, so a reordering mutant changes step count, never the verdict) and by
display formatting — documented one by one in `tools/mutate.py`.

Reproduce any row: `python tools/mutate.py --only <module>`.

---

## Scale curves (V4.2) — graph-plane latency, measured

The docs claim `propagate` is O(|V|+|E|) and `dirty_set` is O(|affected|).
V4.2 measures the claim instead of asserting it: layered synthetic DAGs
(fan-in 2, |E|≈2n, deterministic construction, no RNG), worst-case root
revocation so the blast radius is the entire graph. Single core, CPython.

| n | edges | propagate (ms) | dirty_set root (ms) | what_if root (ms) | propagate µs/node |
|---:|---:|---:|---:|---:|---:|
| 100 | 197 | 0.67 | 0.12 | 0.45 | 6.7 |
| 500 | 997 | 2.86 | 0.56 | 2.09 | 5.72 |
| 1000 | 1997 | 3.57 | 0.82 | 2.33 | 3.57 |
| 5000 | 9997 | 15.02 | 4.15 | 12.83 | 3.0 |
| 10000 | 19997 | 34.46 | 7.89 | 44.68 | 3.45 |

The honest reading: µs/node is flat as n grows 100×, which is what a linear
claim predicts; a 10⁴-judgment programme recomputes every effective verdict in
~35 ms and answers a worst-case "what if this root is revoked?" in ~45 ms.
Absolute numbers are one machine's; the shape is the claim.
Reproduce: `PYTHONPATH=src python tools/scale_bench.py`.
