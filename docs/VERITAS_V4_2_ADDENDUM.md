# VERITAS V4.2 — From Verification Engine to Trust Operating System

Addendum to `VERITAS_V4_ARCHITECTURE.md`. V4.1 answered *"is this verified?"*
V4.2 answers the question infrastructure must answer continuously:

> **What is trusted now, why, what changed, and what should be revalidated
> next — under a budget?**

Nothing in V4.1 is weakened. Every V4.2 layer is a **monotone weakening or a
pure query**: it can lower effective trust, order work, or explain structure —
it can never mint trust. Conservativity therefore extends from a per-emission
invariant to a whole-lifecycle invariant, and that extension is *tested*, not
asserted (`test_lifecycle.py::test_decay_never_upgrades`).

## The one governing addition

**Trust is a dynamical system, not a static verdict.** Formally, a
certificate's effective assurance at time *t* is

    eff(c, t) = declared(c) ⊓ decay(class, age) ⊓ frontier(t) ⊓ residuals(t)

with every operand computed by the layers below. `⊓` is the existing lattice
meet — no new algebra, one law.

## Layers (all shipped, all tested)

| § | Layer | Module | Review gap closed |
|---|---|---|---|
| L1 | **Trust lifecycle** — shelf lives per assurance class, half-life of a proof, STALE/EXPIRED hardening | `lifecycle/temporal.py` | "trust is not a living state"; entropy model |
| L2 | **Operational states** — seven lawful states between verified and invalid, total order, meet | `resilience/state.py` | "no degradation strategy"; binary verdicts |
| L3 | **Failure matrix** — machine-readable (subsystem × mode × detection × recovery × state × impact); doc generated from code | `resilience/failure_matrix.py` | "assumes the happy path" |
| L4 | **Differential verification** — replay proves determinism; N-version decisive agreement addresses correctness; disagreement is release-blocking | `resilience/differential.py` | "replay is not enough" |
| L5 | **Explainable trust** — weakest assumption, meet-determining steps, residuals, frontier; deliberately no scalar score | `explain/confidence.py` | "the platform doesn't explain its own confidence" |
| L6 | **Counterfactual engine** — pure `what_if(revoked)` → blast radius, exact blast fraction, upstream-first revalidation order; `rank_by_blast` for risk concentration | `graph/counterfactual.py` | counterfactual reasoning; trust-as-graph |
| L7 | **Trust gain** — Bayes over measured checker operating characteristics; expected uncertainty removed in bits; gain-per-cost as the cross-strategy currency | `economics/trust_gain.py` | information-theoretic view |
| L8 | **Objective function + scheduler** — maximise Σ criticality·expected-gain-bits s.t. cost ≤ B; deterministic, replayable, proven ½-bound (tested against brute-force OPT) | `scheduler.py` | "no system-level objective"; resource allocation; cost model |
| — | **Threat model** — TCB, adversary table, surfaces, declared residuals | `docs/THREAT_MODEL.md` | "no formal threat model"; trust boundary |

## How the layers compose (the operator's loop)

1. A supersession event lands (CVE, revoked library, key compromise).
2. **L6** enumerates the blast radius and the upstream-first revalidation order.
3. **L1/L2** immediately cap every affected certificate at A3 /
   CONDITIONALLY_TRUSTED — the fleet keeps operating, honestly labelled.
4. **L7** prices each recheck by expected bits of uncertainty removed;
   criticality defaults to blast radius, so risk concentration is priced in.
5. **L8** selects the recheck set under the budget, deterministically.
6. Rechecks run through the unchanged V4.1 engine; **L4** corroborates decisive
   verdicts; **L5** renders each result's weakest remaining assumption.
7. Failures feed the existing learning plane (motifs, archetypes) — the
   compounding corpus is unchanged and now also receives incident signatures.

This loop *is* the Continuous Trust Evolution Engine the review asked for — not
a new subsystem beside the architecture, but the existing primitives closed
into a cycle with an explicit objective.

## Why this compounds (business, stated without hype)

- **Marginal cost falls with usage**: incremental rechecking (dirty set) +
  gain-per-cost scheduling means the Nth verification of a stable graph is
  cheaper than the first — the economic feedback loop the review found missing.
- **The irreplaceable asset** is now three corpora, not one: coverage motifs,
  contradiction archetypes, and *measured checker operating characteristics*
  (r, f per defect class). The last is what makes L7's math honest and cannot
  be reproduced without running a fleet.
- **The wedge is unchanged and sharpened**: requirements consistency in
  regulated hardware programmes, sold as certified-hours saved — `veritas
  price` computes the number; L1/L6 add the retention story (the trust graph is
  the system of record you cannot leave without losing your revalidation
  history).
