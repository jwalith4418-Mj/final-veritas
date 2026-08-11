# Strategy — wedge, economics, moat

*The architecture document (§16–§17, §20) argues the market from first
principles; this file is the operator's one-pager. Every number that is an
assumption says so. Where a previous review said "the moat answer might be
cope", this file answers with mechanisms rather than adjectives.*

---

## The one-sentence category

**The judgment plane**: infrastructure that makes engineering conclusions
portable — produced once, carried with their evidence, re-checked by strangers,
invalidated precisely when their premises change.

Not "verification" (a vitamin, bought reluctantly), not "requirements
management" (an incumbent's word), not "AI safety" (a budget that doesn't
exist at the beachhead). The category claim is falsifiable: if certificates
never cross an organisational boundary (kill-signal 5), there is no plane,
only a linter.

## ICP and wedge

**Ideal first customer:** a 30–80 person commercial new-space integrator with
~12 suppliers and ~3 external reviewers. Why exactly this shape: supply-chain
density (the `parties` term) is high relative to programme size, the sales
cycle is weeks not years, engineers hold commit rights over their own CI, and
the pain event (a supplier revision invalidating analysis) recurs monthly.

**The wedge is one YAML file:** `veritas ci` in a pull request, finding
requirement contradictions at A0 with zero integration, zero model of the
spacecraft, zero cloud (air-gap clean by the zero-dependency constraint).
The wedge product is deliberately the *cheapest true thing* the substrate can
say — set-level satisfiability — because it demonstrates the primitive
(certificates) without asking for the workflow change the full graph implies.

**Expansion path is pulled, not pushed** (ROADMAP phases): CI findings → "can
it check our actual mass budget?" (artifact layer) → supplier hands over a
certificate instead of a PDF (the first cross-boundary replay — the moment the
category exists) → the prime requires certificates from all suppliers (the
network effect turns on) → profile distillation makes the ontology
self-funding.

## Pricing

Derived from the Convincing Cost Law rather than a competitor's page
(`veritas price` runs the model on the customer's own numbers and invites them
to argue with every parameter — the pricing conversation *is* the product
demo):

* **Wedge (per-repo CI):** flat per seat-adjacent repo, priced against ~2
  engineer-hours/month — trivially approvable on a card.
* **Substrate (graph + ledger + profiles):** per-programme, priced as a
  fraction of measured review-hours displaced; `savings()` refuses to show a
  benefit at one party, so the quote is honest by construction.
* **Boundary (cross-org certificates):** priced per verifying party, because
  the `parties − 1` term is where the law says the money is. Suppliers verify
  free; primes pay. Free verification is the adoption pump — every verified
  certificate advertises to exactly the next buyer.

## The moat, as mechanisms

Ordered by how much a hyperscaler with the spec and six months would struggle:

1. **Accumulated corpora (the learning plane).** `veritas distill` turns every
   customer's unread sentences into anonymised coverage motifs and every found
   contradiction into a structural archetype. Customer #101 inherits a fleet
   that reads what stumped customers #1–#100. This emerges from usage, cannot
   be recreated from the spec, and compounds. It is off the trust path by
   construction, so it strengthens the product without weakening the
   guarantees.
2. **Distilled schemas.** Obligation schema #7 onward comes from
   `distil_from_overrides` — from watching which findings engineers override
   and why. The schema corpus is congealed customer judgment; an entrant
   starts at six.
3. **Ledger gravity.** Years of tamper-evident decision history — who
   attested what, on which evidence, superseded when — is the organisation's
   engineering memory. Export is deliberately easy (weak lock-in is the honest
   kind and the enterprise-procurable kind); *abandoning the history* is what
   is expensive.
4. **The standard.** The conformance suite makes independent implementations
   interoperable. If the certificate format becomes how supplier data crosses
   boundaries, the network effect belongs to the format — and the reference
   implementation, benchmark (ClaimBench), and distillation corpus sit here.
5. **What is deliberately NOT a moat:** the code. The deterministic plane is
   ~10k lines of readable Python and the theorems are published. Anyone can
   build the engine; nobody can build the accumulated exhaust.

## Competitive posture

* **DOORS / Jama / Polarion:** manage requirement *text*; none decides
  satisfiability, none emits replayable proof. Integration, not war: `reqif`
  round-trips findings into their UI. We are the plane under their documents.
* **LLM copilots (incl. frontier labs):** produce prose at UNTRUSTED — which
  is exactly where VERITAS files them. A better model makes our compile plane
  *better* (higher coverage through N-version agreement) while the trust story
  is unchanged. The frontier-lab attack ("Codex adds this in six months")
  founders on incentives: their product is the judge; ours is not needing one.
* **Formal-methods vendors (SPARK, TLA+ consultancies):** prove programs, at
  program-verification cost, for program-shaped artifacts. The judgment plane
  covers the 95% of engineering claims that are arithmetic over evidence, at
  CI cost.

## Kill-signals (inherited from §16.5, kept in front)

1. Coverage on real documents plateaus below usefulness → the product is an
   ambiguity detector; stop.
2. Attach rate < 30% after year 1 → the event-product framing was wrong.
3. Schemas still hand-authored at customer-count rate after 12 months → the
   profile layer is a services business.
4. No certificate crosses an organisational boundary → there is no plane.
5. `veritas price` loses every argument with real numbers → the law is wrong.

Each is measured by shipped machinery (`--metrics`, `bench`, `distill`,
`price`), not asserted in a deck. A strategy whose failure modes are
unmeasurable is a mood.
