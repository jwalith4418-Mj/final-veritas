# The theorem layer

> A design principle is an opinion. A theorem with a machine-checked proof is a
> property. This document upgrades the eight load-bearing claims of VERITAS from
> the first kind to the second.

Every theorem below is **machine-checked on every test run** by a named test —
T1–T7 in [`tests/test_theorems.py`](../tests/test_theorems.py) and the V5
separation theorem T8 in
[`tests/test_v5_primitives.py`](../tests/test_v5_primitives.py). Where the underlying
structure is finite — and the assurance lattice has exactly five elements — the
"test" enumerates *every case* and is therefore a proof, not a sample. Where the
structure is infinite (graphs, ledgers), the theorem is proved by the argument
given here and checked over deterministic instance families that regenerate
identically on any machine.

This is the discipline of the WebAssembly specification applied to a trust
calculus: **the specification is the test suite**, and an independent
implementation is conformant iff it passes it.

---

## T1 — Composition is lawful

**Theorem.** `(Assurance, meet)` and `(Support, meet)` are meet-semilattices:
idempotent, commutative, associative.

**Why it matters.** Associativity is what makes assurance *order-independent*:
a certificate's class does not depend on the order in which its evidence was
considered. Without T1, two auditors walking the same derivation in different
orders could compute different trust — and the entire notion of "the" assurance
of a claim would be undefined.

**Proof.** Enumeration: 5 + 25 + 125 cases for assurance, 3 + 9 + 27 for
support. All checked, every run.
Pinned by `test_T1_meet_is_a_semilattice_exhaustively`.

## T2 — Trust cannot be created from nothing

**Theorem.** `UNTRUSTED` is absorbing (`x ⊓ UNTRUSTED = UNTRUSTED` for all `x`),
the empty meet is `UNTRUSTED`, and the meet is monotone in additional inputs:
`⨅(X ∪ {a}) ≤ ⨅X`.

**Why it matters.** The absorbing property is the mathematical form of "one
untrusted input poisons the composition" — the reason a language model's output
can participate in the pipeline without ever strengthening a conclusion. The
empty meet failing closed means *absence of evidence is the weakest state*, not
a neutral one. Monotonicity means learning more can only lower or preserve
claimed trust — the calculus is incapable of optimism.

**Proof.** Enumeration over all multisets of size ≤ 3 with every possible added
element. Pinned by `test_T2_*`.

## T3 — Trust amplification is unrepresentable

**Theorem.** `check_conservativity(declared, D)` raises exactly when
`declared > ⨅D`, and any derivation containing a silent lossy step is rejected
regardless of assurance.

**Why it matters.** This is the governing invariant — *trust is conserved* — as
an executable total function rather than a principle. Building the system found
the same defect eleven times (§24 and defect #12): a component claiming
slightly more than it earned. T3 is the machine that catches the twelfth.

**Proof.** Enumeration over every derivation of length ≤ 3 over the full
lattice against every declarable assurance: 775 cases, exhaustive, every run.
The stronger form — an over-claiming *certificate cannot be constructed at
all*, because `Certificate.__post_init__` re-checks T3 — is pinned by the
adversarial suite (`test_attack_inflate_the_assurance`).

## T4 — Propagation is monotone

**Theorem.** Adding a dependency edge to the judgment graph never raises any
node's effective support; staling a node undermines exactly its forward cone —
no more, no less.

**Why it matters.** "No more" is what makes the blast radius *credible* (the
graph does not panic); "no less" is what makes it *safe* (nothing dependent
stays silently green). This pair is the entire value of `veritas demo`'s second
act, and of incremental re-verification generally: the dirty set is not a
heuristic, it is the exact frontier of what a change can touch.

**Proof sketch.** Effective support is a meet over premises' effective states
(§7.2); by T2's monotonicity, adding a premise can only lower the meet, and by
induction over topological order the effect propagates forward only. Checked
over every legal single-edge addition on five deterministic 8-node DAGs (100+
graph pairs) plus the exact-cone corollary.
Pinned by `test_T4_*`.

## T5 — Certification is a pure function

**Theorem.** Two independent engine instances produce normatively identical
certificates (same id, verdict, assurance) for the same judgment, and each
replays offline.

**Why it matters.** This is the portability theorem: a certificate's meaning is
a function of its bytes, not of who ran it, when, or on what machine. It is the
formal content of the business claim that review cost moves from a multiplier
to an addend — replay is only additive if replay means the same thing
everywhere.

**Proof.** By construction — the purity suite bans clocks, RNGs, floats and
network from the plane at the AST level — and checked end-to-end.
Pinned by `test_T5_certification_is_a_pure_function_of_the_judgment`.

## T6 — History is tamper-evident

**Theorem.** Mutating any field of any ledger leaf breaks the hash chain, and
an inclusion proof verifies only against the root of the tree that produced it.

**Why it matters.** Supersession and revocation are only meaningful if they
cannot be quietly un-happened. T6 is why "nothing is deleted" is a guarantee
rather than a policy.

**Proof.** Exhaustive over every leaf × every mutable field of a 9-leaf ledger
(54 tamper cases), plus cross-tree replay rejection over all leaves.
Pinned by `test_T6_*`.

## T7 — The provenance ceiling holds end-to-end

**Theorem.** Through the production engine — planner, checkers, verdict
selection, emission — a verdict's assurance never exceeds the class of its
weakest evidence: an exact proof over a handbook constant emits A3, never A0.

**Why it matters.** T3 proves the lattice arithmetic; T7 proves the *system*
routes every real derivation through it with no bypass. It is the difference
between "we have an invariant" and "the invariant is on the only path to the
customer".

**Proof.** End-to-end execution with mixed-provenance evidence, asserting the
emitted assurance equals the meet of the emitted derivation.
Pinned by `test_T7_provenance_ceiling_caps_emitted_assurance`.

---

## T8 — Judgment and attention are separated

**Theorem.** No module on the verdict path imports from the attention plane
(measurement/allocation/learning). All learning accumulates outside the
judgment plane; the verdict path is frozen and replayable, so a certificate
emitted today re-derives bit-identically tomorrow regardless of what the
learning plane has since observed.

**Why it matters.** A verifier that quietly learns from its own outputs will
eventually launder a model's opinion into a verdict — the exact failure the
UNTRUSTED boundary exists to prevent, arriving through a side door instead of
the front one. T8 makes the separation a property of the *import graph*, not a
convention a future commit can erode: adding an attention-plane import to a
judgment-plane module fails the build.

**Proof.** A static analysis over the source: every judgment-plane module is
parsed and its imports checked to contain no attention-plane module. The dual
assertion — that the attention plane exists and is non-empty — keeps the
separation meaningful rather than vacuous. Pinned by
`test_theorem8_no_attention_imports_in_judgment_plane` and
`test_theorem8_attention_plane_exists_and_is_nonempty`.

---

## What is deliberately *not* claimed

Stated per the house rule — the boundary, out loud:

* **No completeness theorem.** T3 guarantees VERITAS never claims too much; no
  theorem guarantees it claims everything it could. Incompleteness is the safe
  direction, and coverage is measured (`veritas bench`, kill-signal 1), not
  proved.
* **No faithfulness theorem.** That a formalisation matches the engineer's
  intent is A3 territory — a human said so — and is *provably not provable*
  inside the system, which is why the natural-language boundary is UNTRUSTED
  by construction, forever.
* **Semantic equality is sound, not complete**, outside the decidable
  fragments (atomisation, §4.3). Two syntactically different but semantically
  equal atoms may fail to be identified; the failure direction is AMBIGUOUS or
  INCONCLUSIVE, never a wrong PASS.
* **These proofs are about the model.** T1–T8 constrain the code that ran the
  tests; a hostile build of VERITAS is out of scope of mathematics and in
  scope of pinned builds and independent conformance implementations (the
  reason the conformance suite exists).

*Trust is conserved — and now that sentence has a proof obligation attached.*
