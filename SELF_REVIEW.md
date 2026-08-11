# Self-review

Written to the standard the artifact itself demands: state the boundary, do not
claim more than the evidence supports, and flag every synthetic number. If this
document flatters the work, the work has failed its own test.

---

## What was asked, and what happened

| Asked | Delivered | Honest status |
|---|---|---|
| Treat feedback as source of truth; fill every gap, no TODOs | 13 items closed; §§16–24 new | Done. Grep the tree: no TODO, no placeholder, no stub |
| Update `architecture.md` directly | `docs/VERITAS_V4_ARCHITECTURE.md`, 62k chars, 24 sections + 2 appendices | Done. Supersedes V3 |
| Then **immediately** implement the smallest production-ready MVP, real working code, dependency order | 46 modules, 386 tests green | Done |
| Ordered roadmap | `ROADMAP.md` | Done |
| Changelog mapping each feedback item → improvement | `CHANGELOG.md` Part 1 | Done, item by item |
| Final self-review | this file | — |
| ZIP | attached | — |

---

## The strongest thing here

**The implementation refuted the architecture ten times, and the architecture is
better for it.**

Every one of the ten defects (§24) was the same defect wearing a different costume:
the system claiming slightly more than it had earned. A gate's answer promoted to a
verdict. A proof's assurance detached from its evidence. An unsat core asserted
without being checked. An absence reported as a fault. Non-entailment reported as
refutation.

That is not ten mistakes. It is one observation with ten instances: **over-claiming
is the default state of any system that produces answers**, and it returns the
moment attention lapses. It is the reason the invariant is a `raise` instead of a
principle, why every proof is re-checked by a checker that did not produce it, and
why `meet_assurance([])` is `UNTRUSTED`.

The best evidence for the whole design: **defect 3 was caught by the independent proof
re-checker before any test existed for it.** The system's own paranoia found a
satisfiable "unsat core" on the first realistic input ever run through it. That
mechanism existed because V3 argued for it on principle; it earned its cost within
minutes of meeting reality.

The tenth was found *while writing the section about the other nine* — reporting our
own fleet's weakness as ambiguity in the engineer's sentence. Which is the point,
made at my expense: it does not stop.

A document that had shipped without the code would have shipped all ten.

---

## What I am least confident about

Ranked by how much it would cost to be wrong.

### 1. Coverage — the existential unknown

Nobody, including me, knows what fraction of real engineering assertions are
formalisable in CEL-V. The offline fleet handles clean requirement sentences. Real
requirements documents contain tables, references to figures, "as agreed in the
telecon", and prose that means three things. **If coverage plateaus at 30%, VERITAS
is an expensive ambiguity detector.**

This is stated as kill-signal 1 and measured on every CI run. It is not hedged, and I
have not seen the number. Neither has anyone else. That is the honest state.

### 2. The economics are a model, not a measurement

`CostModel`'s defaults are **assumptions**. `review_hours_per_claim`,
`engineer_cost_per_hour`, `defect_rate` — none is measured from a real programme.
The code tags each source, `explain()` invites the customer to replace every number,
and `savings()` refuses to show a benefit at `M = 1`. But the *shape* of the curve is
the claim, and the shape rests on an assertion — that convincing cost is `Θ(claims ×
parties × revisions)` — which I believe and have not measured.

### 3. Nobody has used this

Zero users. Zero certificates crossing an organisational boundary. The entire
economic argument rests on the `parties − 1` term, and **that term is currently
zero**. Kill-signal 5 exists because this is the load-bearing assumption of the whole
document, and it is untested.

### 4. The six schemas are my taste

They cite real standards and real post-mortems, which makes them arguable from
evidence rather than authority. But an engineer at a real satellite company might
override all six by Tuesday. §20.2's question 2 — can schema #7 come from overrides
rather than an ontologist — is the one that decides whether the profile layer is a
business or a services contract. It is unanswered.

### 5. The moat argument might be dodged rather than answered

§20.3 concedes weak switching costs and calls it a stance. The counter-argument — low
switching costs plus a reproducible substrate is how a hyperscaler commoditises you —
is stated, and then answered by pointing at the research moat. **That answer might be
cope.** It is the largest strategic risk in the document. I have stated it rather
than hedged it, which is not the same as having refuted it.

---

## What I would attack if this were someone else's

**"Your fleet is three regexes."** Correct. `default_fleet()` is three deterministic
formalizers with genuinely different failure profiles, and they will not read a real
requirements document. The `AnthropicFormalizer` exists and is deferred (§15.2). The
N-version *machinery* is real, tested, and produces genuine `AMBIGUOUS` on
disagreement — but the current members are toys, and coverage will be bad until they
are not.

**"Six schemas is not a domain model."** Also correct, and said in `PROFILE_HONESTY`
before anyone else could say it. The claim is not coverage; it is that #7 must be
distilled rather than authored. If it cannot be, the objection wins.

**"`veritas ci` found a contradiction you planted."** Yes. Every number in the
selftest is synthetic and the example prints that in a banner. The contradiction is
real *given* the input; whether real requirement documents contain findable
contradictions at a useful rate is Phase 1, task 1.2, and unmeasured.

**"You wrote the tests that pass."** The AST-level purity suite is the partial
defence — it forbids clocks, RNGs, network calls, float literals, and broad exception
handlers in the deterministic plane by inspection rather than by assertion, so it
constrains code I have not written yet. But mutation testing is `§13.1`, and it is
described rather than run. That is the biggest gap in the verification of the
verifier, and it is exactly the gap this system would flag in someone else.

**"The `_solve` in L2 doubles solver work."** True: three-valued entailment costs two
SAT calls instead of one. That is the price of not reporting `FAIL` when the honest
answer is `INCONCLUSIVE`, and it is the right trade at these problem sizes. At scale
it needs an incremental solver, which is deferred and not costed.

---

## Numbers, and where each comes from

| Number | Status |
|---|---|
| 386 tests passing | **Measured.** `python -m pytest` |
| 10 design defects found | **Measured.** Each has a named regression test |
| Coverage 100% on the selftest | **Measured, and misleading.** It is 3 sentences I wrote |
| Everything in `veritas selftest` | **Synthetic.** Stated in a banner, in the README, and in §15.1 |
| Detection rate (§17.2's `det`) | **Assumed.** No seeded-fault corpus has been run |
| Every `CostModel` default | **Assumed**, and tagged as such in `sources` |
| Beachhead supplier/reviewer counts (§16.1) | **Estimated.** Plausible, not surveyed |
| Merkle proofs verify, sizes 1–17, all leaves | **Measured.** Exhaustive, including tamper rejection |

---

## Score

**8.5/10 as a substrate. 6/10 as a business, because it has no customers.**

The V3 review said 9.2/10 for a document. This is lower on purpose: V3 was a design,
and designs do not have bugs yet. This one met a compiler and lost nine arguments.

What would make it a 9:

1. A measured coverage number, published, even at 30%.
2. One certificate crossing an organisational boundary.
3. Mutation testing actually run against the checker fleet.
4. One schema distilled from real overrides rather than authored by me.

The first two are Phase 1–3 and cannot be shortcut by more code. The third is a
weekend and should have been done here; it is the one omission I would not defend.

---

## The thing I want on the record

The architecture claims that over-claiming is the universal failure mode of systems
that produce answers, and builds machines to catch its own authors doing it.

Then its authors did it. Ten times. The tenth while writing the section about the
other nine, in the same document that argues it is inevitable.

The machines caught them.

That is the strongest available evidence that the design is right, and it is also
the strongest available reason not to trust this document's confidence about
anything it has not yet measured — including this sentence.

*Trust is conserved.*
