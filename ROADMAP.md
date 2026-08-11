# Roadmap

Ordered by dependency, then by what a customer's behaviour has actually earned.
Each item names the observation that promotes the next one — and §16.5's
kill-signals name the observations that stop all of it.

---

## Phase 0 — the substrate · **DONE** (this repository)

Built in dependency order; each layer is useless without the one above it.

| # | Component | Why it is first |
|---|---|---|
| 1 | `lattice.py` | The invariant. Everything else is a consequence |
| 2 | `celv/dimensions` | Units are types. A defect class deleted at parse time |
| 3 | `celv/{ast,typing,parser,canonical}` | The IR and its identity |
| 4 | `celv/{polynomial,lra,encode}` | Exact-rational decision procedure with checked cores |
| 5 | `judgment/{model,certificate,ledger}` | The primitive, its proof, its memory |
| 6 | `checkers/` L0–L5 | The deterministic plane |
| 7 | `planner.py` + `engine.py` | Policy, content-addressed cache, Conservativity at emission |
| 8 | `graph/{vkg,obligations}` | Composition, induced ontology, the closure |
| 9 | `compile/` | The untrusted plane. Last, because nothing depends on it |
| 10 | `economics/`, `gate.py`, `adapters/`, `api/`, `cli.py` | The surfaces |
| 11 | 489 tests | Incl. AST purity, exhaustive lattice proofs (T1–T7), adversarial suite |
| 12 | `bench/`, `demo.py`, `learning/` | Evidence, the cascade, and the flywheel — added after the V4 review |

**Status:** green. `veritas selftest` passes. Ten design defects found and pinned (§24).

---

## Phase 1 — the wedge · weeks 1–8

**Goal: one customer runs `veritas ci` on one repository, unprompted, twice.**

| # | Task | Done when |
|---|---|---|
| 1.1 | GitHub Action, published | A customer adds one YAML file and gets annotations |
| 1.2 | Corpus expansion from 3 real requirement documents | Coverage measured, published, **even if bad** |
| 1.3 | `veritas price` in the first sales conversation | The prospect argues with a parameter |
| 1.4 | Attach-rate telemetry (opt-in, hash-only) | §22.2 is measured, not asserted |
| 1.5 | ReqIF round-trip against a real DOORS export | Findings visible inside the incumbent tool |

**Explicitly not doing:** a UI, a SaaS, an LLM formalizer, a second profile.

**Promotes Phase 2 when:** a customer asks *"can it check against our actual mass
budget?"* — that question is the artifact layer selling itself.

---

## Phase 2 — the artifact · months 3–6

**Goal: certificates about real hardware, not just about documents.**

| # | Task | Depends on |
|---|---|---|
| 2.1 | `tabular` against a real mass budget; double-count findings | 1.5 |
| 2.2 | L5 artifact validation against a real FEA report | 2.1 |
| 2.3 | Library expansion: the standards *this* customer cites | 2.1 |
| 2.4 | The first `MISSING_OBLIGATION` an engineer thanks us for | 2.1–2.3 |
| 2.5 | Override ledger populated | 2.4 |

**Promotes Phase 3 when:** a customer sends a certificate to a *second party*. That
is kill-signal 5 inverted, and it is the single most important event in this document.

---

## Phase 3 — the graph · months 6–12

**Goal: the `parties − 1` term becomes real.**

| # | Task | Notes |
|---|---|---|
| 3.1 | Supplier onboarding: emit certificates, prime re-verifies offline | `audit_payload` is the receiving end |
| 3.2 | Published ledger roots + anchoring | The regulator story, without us alive to be asked |
| 3.3 | Claim IR conformance suite | §16.4 — the format the incumbents' customers ask them to emit |
| 3.4 | First distilled schema from real overrides | The §20.2 question-2 experiment |
| 3.5 | ClaimBench v1 published | Coverage + detection rate, including the embarrassing ones |

**Promotes Phase 4 when:** kill-signals 1–5 have all failed to fire.

---

## Phase 4 — the gate · months 12+

**Goal: VERITAS is a component in a loop, not a report.**

| # | Task |
|---|---|
| 4.1 | The gate in a real agentic engineering loop |
| 4.2 | Verified generation: preconditions judged before emission |
| 4.3 | Federation across two organisations' graphs (kill-signal 6 becomes testable) |
| 4.4 | External SMT solvers as cross-check members — when a paying claim is out of fragment |

---

## The order is the argument

Nobody is asked to believe in the substrate. Each phase is bought by the value of the
previous one:

```
Markdown file  ->  one YAML  ->  one report hash  ->  the thing that saves the mission
   day 1            week 2         month 2                  month 6
```

The obligation layer — the thing that actually prevents an Ariane 501 — is last,
because it is the hardest to believe and the easiest to demonstrate *once the first
three have earned the right to be listened to*.

## What would stop this

| Signal | Window | Kills |
|---|---|---|
| Coverage ≤ 40% and flat | 12 mo | The product is an ambiguity detector |
| Attach rate < 30% | 12 mo | This is a consultancy, not a product |
| Schemas hand-authored, scaling with customers | 12 mo | The ontology objection wins |
| `MISSING_OBLIGATION` overridden > 70% | 6 mo | The schemas encode our taste |
| **No certificate ever crosses an org boundary** | 18 mo | **§17 is wrong. So is everything above** |
| Two customers federate; ontologies do not align | — | §3.1's limit is fatal |

The fifth is the one to watch.
