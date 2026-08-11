# Changelog

## V6.2 — the demo becomes a build artefact, and two soundness defects go away

The theme of V6.1 was *a claim nobody outside this repository can check is not
yet infrastructure*. The theme of this release is narrower and less flattering:
**a claim this repository could not check about itself was not yet true.**

Every change below was found by measurement, not by review. The entry point was
`coverage report`, and the three worst numbers in it turned out to be, in order,
the flagship demo, the evidence-pack builder, and the only checker in the system
that issues A2 verdicts.

Test count: **939 → 1054**. Branch coverage: **75% → 81%**. The floor in
`pyproject.toml` moves 75 → 80, ratcheted upward as the file requires.

---

### Soundness — L3 reported intervals narrower than its own stated confidence

`wilson_interval` resolved its z-quantile from a three-entry table and fell back
to a constant `z = 3` for anything else, under the comment *"conservative
fallback: wider interval, never narrower"*.

That comment was false for **every δ < 1/1000**:

| δ | required Φ⁻¹(1−δ/2) | old fallback | consequence |
|---|---|---|---|
| 1/20 | 1.960 | 1.960 (tabulated) | sound |
| 1/1000 | 3.291 | 3.291 (tabulated) | sound |
| 1/10 000 | 3.891 | **3.000** | CI too narrow |
| 1/1 000 000 | 4.892 | **3.000** | CI too narrow |

An interval narrower than the requested confidence justifies can turn an
`INCONCLUSIVE` into a `PASS`. This is an A2 verdict overstating its own evidence
— the precise failure this project exists to oppose — and it got *worse the more
confidence the caller asked for*, so the error was anti-correlated with caution.
That is the same defect shape as the coverage gate already documented in
`pyproject.toml`, which is why it survived review: it looked like a safety
margin.

**Implemented.** `sound_z(delta)` derives the bound instead of guessing it, from
the Chernoff bound on the Gaussian tail:

```
Q(z) ≤ exp(−z²/2)   ⟹   Q(z) ≤ δ/2   whenever   z ≥ √(2·ln(2/δ))
```

Every intermediate is taken from the **upper** end of its rational enclosure, so
the result is a genuine upper bound with no floating point on the path.
Tabulated values are kept as a fast path and are themselves asserted sound.
Verified against published quantiles across nine orders of magnitude of δ, and
verified monotone.

Two further precision defects surfaced while testing it:

- **Float leakage.** `Fraction(2) / 0.95` returns a *float*. A caller passing a
  float δ silently dropped the whole computation out of exact arithmetic.
  `sound_z` now coerces before any rational operation.
- **The zero-observation bound.** The Wilson half-width was rounded *down*,
  leaving the lower bound epsilon **above** zero at k = 0 — the estimator
  credited a strictly positive probability to an event it never observed.
  The half-width is now rounded up (also the sound direction: wider), which
  makes the clamp exact at both k = 0 and k = n.

### Reproducibility — evidence packs could not be re-derived

`build_pack()` embedded `datetime.now(timezone.utc)`. Two runs over
byte-identical inputs therefore produced different packs.

For a DO-178C / IEC 61508 artefact whose entire premise is *"re-derive this
offline and compare"*, this is not cosmetic: the assessor gets a mismatch they
cannot distinguish from tampering, so the instruction is unfollowable.

**Implemented.**
- `resolve_generated_utc()` honours an explicit caller stamp, then
  `SOURCE_DATE_EPOCH` (the reproducible-builds convention every hermetic build
  system already understands), then wall clock.
- `EvidencePack.content_digest` — SHA-256 over the canonical pack body with
  `generated_utc` excluded. Two packs asserting identical evidence about
  identical subjects share a digest even if generated a week apart, so the
  comparison an assessor is asked to make is now a comparison of one field
  rather than of file bytes. Surfaced in the rendered Markdown header.

### Testability — L3 was untestable by construction

A single L3 check ran 20 000 exact-rational Box–Muller draws with no way to ask
for fewer: **~13 minutes**. That is *why* the module sat at 21% coverage. A
component that cannot be run cheaply will not be run often, and a checker that
is not run often is not a checker.

**Implemented.**
- `CheckRequest.samples: Optional[int]` — the budget is now a request parameter,
  recorded in the verdict's replay bundle so lowering it trades interval width
  for time visibly rather than silently. Non-positive budgets raise.
- `_ln_sample()` — the sampling path no longer calls the *sound* logarithm.
  `_ln_f` bisects 80 times against a 60-term Taylor `_exp_bounds`, i.e. several
  thousand exact-rational operations per draw, with denominators compounding
  through the Box–Muller chain. A draw does not need a sound logarithm; it needs
  a **deterministic** one, because the sampling error is already inside the
  reported Wilson interval by construction while replay must be bit-identical
  across machines. Intermediates are quantised onto a fixed 10⁻¹⁵ grid, which
  caps denominator growth without touching libm.
- `sound_z` is `lru_cache`d; it is a pure function of δ.

Net: **~98 ms → ~43 ms per draw (2.3×)**, replay still bit-identical, and the
soundness-critical path untouched. *Residual, stated plainly: 43 ms/draw is
still slow, and a full-budget 20 000-sample check remains ~14 minutes. The
remaining cost is `_cos` at 24 terms and `rational_sqrt` at 20 digits. Not
fixed.*

### The demo is now a build artefact

`showtime.py` — 165 statements — was the **only module in the tree with 0%
coverage**, and it is what the README points at first and what a judge sees. A
change anywhere in ingest, the LRA solver, the repair loop, the trust graph or
the numeral firewall could silently change what the demo demonstrates, and CI
would stay green until it failed live, on stage.

**Implemented.**
- `ShowtimeResult.normalised()` — redacts wall-clock timings, which two full
  runs confirm are the *only* non-deterministic component, yielding a comparable
  artefact. Verified by a test asserting no timing survives redaction.
- `diff_golden()` — field-level structural diff naming `$.acts[2].lines[2]`,
  not "two 40 kB blobs are unequal". Handles scalar change, list length, added
  key, removed key and type change; each class has a test.
- `veritas showtime --check-golden FILE` (exit 1 on drift) and
  `--record-golden FILE`. Real CLI surface, not test scaffolding.
- `tests/golden/showtime.json` and `tests/test_showtime.py`.

**The gate was validated by fault injection, not by assertion.** Changing the
round-1 repair from 160 kg to 140 kg makes it satisfiable, so the solver
*accepts* it and Act 3 loses the only moment that distinguishes this demo from
every other LLM demo. The gate caught it and named the field:

```
$.acts[2].lines[2]: '  round 1  [REJECT] …' -> '  round 1  [ACCEPT] …'
```

The suite is deliberately two-layer, because a golden file alone is a tautology
— it asserts that the code does what the code does. Layer 2 pins what the code
is *for*: Act 3 must show `[REJECT]` **before** `[ACCEPT]`; the unsat core must
be exactly two statements and name the 180/150 pair; Act 1 must be 100%
quote-grounded with zero gate rejections; Act 5's firewall must destroy the
fabricated $4.2M figure; the evidence pack must still declare `NOT_ADDRESSED`
clauses. Re-recording the golden cannot quietly launder any of these away.

### Coverage

| Module | Before | After | Why it mattered |
|---|---|---|---|
| `showtime.py` | **0%** | 98% | the live demo; the highest-consequence path |
| `certification/packs.py` | **0%** | 90% | the artefact a regulator receives |
| `checkers/l5_artifact.py` | 27% | 87% | evidence substitution went untested |
| `checkers/l3_montecarlo.py` | 21% | 68% | the only source of A2 verdicts |
| **total (branch)** | **75%** | **81%** | floor ratcheted 75 → 80 |

New suites: `tests/test_showtime.py` (23), `tests/test_l3_soundness.py` (74),
`tests/test_l5_artifact.py` (18).

The L5 suite covers the failure paths that were entirely unreached: an artifact
nobody submitted (`UNVERIFIABLE`, never a quiet pass), **evidence substituted
after the fact** — a cited locator that is no longer the content's hash — which
must be a `FAIL` on `EVIDENCE_INTEGRITY` rather than a dismissible
`UNVERIFIABLE`, an unknown format, a key absent from the artifact, and the rule
that agreement with a solver's output file is `A3` and never higher. The
extractor contracts (`json` nested-path flattening, `csv` `{row}.{column}` keys,
`kv`) are pinned, including that all three return exact `Fraction`s — a float
there would silently round a solver's output.

### Honesty tooling

`tools/export_web_data.py` and `tools/sync_self_description.py` were re-run;
`test_self_description_is_honest.py` correctly failed the build until they were,
which is the mechanism working as designed. The published test count in
`README.md`, `docs/JUDGES.md`, `docs/DEMO_SCRIPT.md`, `web/index.html` and
`web/data.json` was stale by 115 and is now measured.

---

# Changelog

## V6.1 — the format, and the shop window

Two additions, one theme: a claim nobody outside this repository can check is
not yet infrastructure.

**VCF-1 — the certificate format, specified and given away.** `docs/SPEC/VCF-1.md`
is the normative wire format: canonical encoding, judgment identity, eight rules,
and the ledger commitment. `vcf_verify.py` is an independent verifier — stdlib
only, zero dependencies, Apache-2.0, and sharing **no code** with the engine. It
re-implements the encoder, the lattice, the Merkle promotion scheme and the hash
chain from the specification text. Two implementations that agree are the only
evidence a format is real.

`tests/test_conformance.py` finally exists. `celv/canonical.py` has cited it
since V4 ("the specification is the test suite") and it was never written — a
promised gate that is absent is a claim wearing a green tick, which is the defect
class this project exists to oppose. It now asserts that every emitted
certificate validates under the independent implementation, that a forged badge
fails R2, that a tampered binding fails R1, and that **a rewritten ledger leaf
breaks the hash chain and the Merkle root independently** — which converts the
forgery-resistance claim from prose into a check a stranger can run.

**The Gemini plane, over HTTP.** `GET /api/showtime` and `POST /api/ingest`.
Previously the deployed demo mounted `health`, `check`, `ci` and `compile` —
none of which touch a model — so a reviewer opening the live URL saw the
deterministic core and none of the thing it exists to contain. `showtime` runs
in ~92 ms server-side and reports `live_model` so the page cannot hide which
mode produced it. `ingest` abstains honestly with no key and returns the
deterministic findings anyway, because a verification service that errors when a
model is down has made the model load-bearing.

`api/serverless.py` is now listed in `test_purity.py::GEMINI_IMPORT_ALLOWED`
explicitly. The alternative was to reach the plane transitively through
`showtime`, which the parametrised check would not have flagged — and an
exemption that works by not being noticed is worse than one written down.

**Six stale self-claims, found by a gate that did not previously exist.** The
public page claimed a test count a third below the real one; `docs/JUDGES.md` —
the judge-facing document — reported a stale pass/skip line; `docs/DEMO_SCRIPT.md`
was four tests behind; and the version string was simultaneously `1.0.0`
(`__init__.py`), `5.0.0` (`pyproject.toml`), `"V5"` (`data.js`) and `V6`
(changelog, release artifact). `test_web_data_is_honest.py` guarded the generated
payload and worked perfectly; it simply never looked at prose, and prose is where
humans read.

Fixed at the source: the version is one string, imported rather than retyped, in
`export_web_data.py` and `api/serverless.py` both. Enforced going forward by
`tests/test_self_description_is_honest.py`. Made cheap to satisfy by
`tools/sync_self_description.py`, because a gate that is expensive to satisfy is
a gate somebody eventually switches off — the same argument `gemini/narrate.py`
makes about firewalls that fire on ordinary prose.

None of the six was a wrong verdict. All six were the system describing itself
slightly more favourably, or just more carelessly, than it had checked. The
pattern has now recurred in four consecutive passes, in new code each time.

## V5 — the live plane

The engine was already re-checkable offline; nothing let a stranger check it
*now*, and the one place the project described itself — its own page — was
drifting from the repository it described. V5 closes both, and adds the model
vendor seam without moving the trust boundary a millimetre.

- **OpenAI formalizer** (`compile/formalizers.py`): `OpenAIFormalizer` joins the
  N-version fleet as one UNTRUSTED peer alongside the deterministic framings and
  the Anthropic member. Injectable transport, stdlib-only (no new dependency),
  and every failure seam — absent key, network, malformed or hallucinated JSON —
  is an *abstention*, never an exception. `fleet_with_llms()` composes the online
  fleet and degrades to `default_fleet()` with no keys. Pinned by
  `tests/test_llm_formalizers.py`, including that two same-vendor members do not
  satisfy heterogeneity: correlated models make correlated errors.
- **Serverless plane** (`api/serverless.py`, `/api/*.py`): four functions —
  health, check, ci, compile — as thin shells over the same `Engine` the CLI
  uses, with a stdlib handler factory. The two unswallowable exceptions
  (`ConservativityViolation`, `SoundnessIncident`) are re-raised at the HTTP
  boundary rather than laundered into a tidy 500. Every endpoint has an offline
  equivalent by construction.
- **Live playground** (`web/index.html`): paste a requirement, get a verdict from
  the real engine with its assurance class attached. When the API is unreachable
  it reports `static` mode and prints the offline command — it never fabricates a
  verdict, because a page that fakes a verdict about fake-verdict detection has
  answered the only question about it that matters.
- **Zero-config Vercel deploy**: root `vercel.json`, `requirements.txt`,
  `.vercelignore`. Static page plus Python functions, no build step.
- **Theorem 8 documented** (`docs/THEOREMS.md`): Judgment–Attention Separation
  was machine-checked in the V5 primitives but absent from the theorem document,
  so the site claimed eight while the docs claimed seven. Now eight everywhere.
- **The page can no longer overstate the repository**
  (`tests/test_web_data_is_honest.py`): `data.js` must equal `data.json`, the
  exported theorem count must equal the documented one, every documented theorem
  must have a test pinning it, and the page may not cite a CLI command that does
  not exist. Defect #13: the exporter wrote `data.json` while the page loads
  `data.js`, so a refresh silently updated the file nobody reads — the two were
  correct only by hand-syncing. Both are now written from one payload, and the
  headline counts are measured, with the exporter refusing to write a number it
  could not confirm.

## V4.2 — trust as a dynamical system

An external architecture review said the limiting factor was no longer
implementation quality: the system proved correctness but not survivability,
stored trust but did not maintain it, and optimised nothing explicitly. V4.2
closes every structural gap with mechanisms, each a monotone weakening or a
pure query over the V4.1 core, so Conservativity now holds across the whole
certificate lifecycle and is pinned by `test_decay_never_upgrades`.

- **Lifecycle plane** (`lifecycle/`): shelf lives per assurance class, the
  documented half-life of a proof, frontier supersession capping effective
  assurance at A3, STALE→EVIDENCE_EXPIRED hardening. Deterministic; never reads
  the clock.
- **Operational states** (`resilience/state.py`): seven lawful intermediate
  states between verified and invalid, totally ordered, composed by meet.
- **Failure matrix** (`resilience/failure_matrix.py` → generated
  `docs/FAILURE_MATRIX.md`): every subsystem × failure mode with named
  detection, recovery, degraded state and impact; undetectable failures are
  declared residuals, not omissions.
- **Differential verification** (`resilience/differential.py`): replay proves
  determinism; independent decisive agreement addresses correctness;
  disagreement raises a release-blocking `DifferentialIncident`.
- **Explainable trust** (`explain/`): the weakest-assumption report — meet-
  determining derivation steps, undischarged residuals (perishables first),
  superseded frontier — with deliberately no scalar confidence score.
- **Counterfactual engine** (`graph/counterfactual.py`): pure
  `what_if(revoked)` → blast radius, exact blast fraction, upstream-first
  revalidation order; `rank_by_blast` for fleet risk concentration.
- **Trust gain** (`economics/trust_gain.py`): Bayes over *measured* checker
  operating characteristics; expected uncertainty removed in bits;
  gain-per-cost as the currency for comparing verification strategies.
- **Objective function + scheduler** (`scheduler.py`): maximise criticality-
  weighted expected trust gain under a cost budget; deterministic, hash-
  committed schedules; ½-approximation bound tested against brute-force OPT.
- **Threat model** (`docs/THREAT_MODEL.md`): TCB, adversary capabilities,
  attack surfaces, non-goals, declared residuals — every claim names its
  mechanism or its test.
- CLI: `veritas explain`, `veritas failure-matrix`.
- Suite: 490 → 603 passing tests.

## V4.1 — evidence, the cascade, and the verifier of the verifier

The V4 review said the gap between an international finalist and a winner was no
longer in the code — it was in *evidence*, an *unforgettable demo*, and proof
that the tests would notice the plane being wrong. This release closes those,
and fixes the real defects that hunting for them surfaced.

**Evidence.** `veritas bench` (ClaimBench) is a seeded-fault benchmark that
regenerates bit-identically from a seed and measures the pipeline as an ordinary
detector: 100% precision/recall on four defect classes including the
Mars-Climate-Orbiter unit-conversion class, zero findings on clean documents,
every certificate surviving offline replay, two runs byte-identical. Numbers in
`BENCHMARKS.md`; the honest boundary of the claim (recall *given formalisation*;
wild-document coverage is kill-signal 1 and unmeasured) is stated in the report
itself.

**The theorem layer.** `docs/THEOREMS.md` states seven load-bearing properties;
`tests/test_theorems.py` proves them, the finite ones (the 5-element lattice) by
exhaustive enumeration — a proof, not a sample. T3 (trust amplification is
unrepresentable) is now checked over all 775 derivations of length ≤ 3, and
strengthened: an over-claiming certificate cannot be *constructed*, not merely
detected.

**The cascade.** `veritas demo` runs a three-organisation supply chain, revises
one supplier number, computes the blast radius (8 of 14 conclusions) in one
reachability pass, repairs the single failing judgment, and replays the whole
episode offline — with a self-contained, air-gap-clean HTML trust graph. The
propagation and replay are the production paths; only the numbers are synthetic,
and every one says so.

**The learning plane.** `veritas distill` turns each run's unread sentences into
anonymised coverage motifs and each contradiction into a structural archetype —
the compounding, usage-derived corpus that execution alone cannot copy. Off the
verdict path by construction: deleting it changes no certificate ever emitted.

**Mutation testing — and the defects it found.** `tools/mutate.py` mutates the
five most safety-critical modules and measures whether the tests notice.
Effective score is **100% with zero unexplained survivors** on every module;
each surviving mutant is either killed or carries a written equivalence
argument. Building it found (a) a latent infinite loop in the Merkle root that
power-of-two-only tests missed, and (b) a harness hazard where an interrupted
run could leave a mutant on disk and read a *killed* mutant as a survivor — both
fixed. The essential branch coverage is mirrored into
`tests/test_decision_procedures.py` as a permanent release gate.

**Correctness fixes.** Removed the hard `cbor2` dependency that made judgment
*identity* depend on a third-party package (now an in-tree canonical encoder,
conformance-tested against `cbor2`); the plane runs with zero required
dependencies, verified by a clean-venv install. Fixed **defect #12**: prose the
fleet cannot read was billed to the engineer as `AMBIGUOUS` rather than recorded
as VERITAS coverage — the same over-claiming pattern the project exists to
catch, found months later in new code. Added a plane-angle dimension so
`2 deg <= 5 %` is a dimension error (keeping exactness: `rad` is excluded because
π/180 is irrational).

Test count: **528 passing**, including exhaustive lattice proofs, an adversarial
suite, and the decision-procedure coverage above.

For judges: `docs/JUDGES.md` (five minutes, every claim a command). For the
business: `docs/STRATEGY.md`.

---

## V4.0 — from architecture to substrate

V3 scored 9.2/10 on a CTO review that then listed exactly what the missing 0.8 was.
This release is that list, closed, plus the results of building the thing.

---

## Part 1 — Every feedback item, and where it went

### 1. No unavoidable network effect / moat

**Was:** a platform anyone with nine months and a good team could rebuild.

**Now:** §20. The moat is stated as a mechanism, not a hope: the accumulated
cross-organisational **Judgment Graph**. Every component of VERITAS *is* reproducible
— the LRA is textbook Fourier-Motzkin, the ledger is RFC-6962 — and §20.1 says so
outright. What is not reproducible is 40,000 supplier certificates in one
content-addressed graph with a history a regulator accepts.

The network effect is the `parties − 1` term, which is **the same term as the
economic law** (§17.2). The moat and the business model are one fact seen from two
directions. That is the property every durable infrastructure business has and no
verification tool has ever had.

### 2. Research moat > product moat

**Now:** §20.2. Three questions nobody has answered, stated as the real moat:

1. what fraction of engineering assertions are formalisable at all (§22.1);
2. can schemas be distilled from overrides at a rate that does not scale with
   customer count;
3. what does verified generation look like (§19).

With the loop that makes them uncopyable: the answer is *measured*, measuring needs
the corpus, the corpus needs customers, customers need a decent answer already. It
closes slowly and does not reopen.

### 3. MVP still too large — cut 40%

**Now:** §15, and the cut is real rather than rhetorical. Deferred: external SMT
solvers, the LLM formalizer, multi-tenant SaaS, the automated distillation loop,
cross-org alignment, and **the web UI — possibly forever**, because the PR is the UI
(§21.1). Each deferral names the observation that would reverse it.

The shipped MVP is the smallest honestly-useful thing: `veritas ci` on a Markdown
file. Everything else is underneath it and invisible until someone asks.

### 4. No killer flywheel equation

**Now:** §17.3.

```
value(t+1) = value(t) · coverage_growth(corpus) · (parties(t) − 1)
```

Two independent multiplicative terms. `coverage_growth` compounds **across all
customers** because a `Pattern` is a type that cannot hold customer text — the
privacy guarantee is structural, so the corpus is shareable by construction rather
than by negotiation. `parties − 1` is the network term.

Its honest weakness is named: `coverage_growth` is measured and might be flat. That
is kill-signal 1.

### 5. No economic theorem

**The largest gap, and the one that took the most work.** §17: **The Convincing Cost
Law**, placed alongside the laws under AWS, Snowflake, Stripe and Git.

> Producing a conclusion is paid once. Convincing others of it is paid once per
> party, per revision.

```
review cost      = Θ(claims × parties × revisions)
certificate cost = Θ(claims × revisions) + Θ(parties × replay)
```

`parties` moves from multiplier to addend. Implemented in `economics/theorem.py`:
every parameter disputable, every one carrying a stated source tagged measured /
published / assumed, `breakeven_parties` reported rather than hidden, and
`savings()` returning **exactly zero** convincing benefit at `M = 1` — asserted by a
test, because a model that flatters itself at `M = 1` is a brochure.

It also *predicts the beachhead* (§16.1) rather than rationalising one: the saving
scales with supply-chain density, not company size.

### 6. No emotional hook / one-sentence positioning

**Now:** the first line of the document, the README, and the package docstring:

> **Trust is conserved.**

and §0.1:

> VERITAS is the trust layer for engineering decisions: it makes every claim carry
> its own proof, and makes over-claiming impossible.

§0.2 states the test that decides whether this is infrastructure: whether a supplier
contract one day says *"deliverables include certificates"* in the same unremarkable
tone it now says *"deliverables include a Git repository"*.

### 7. Ontology maintenance cost

**Now:** §3.1 — answered by **deleting the ontologist**. `Ontology.induce` builds the
ontology from the bindings actually used. An entity exists because someone bound a
property of it. Marginal cost for a new project: zero.

The consequence matters more than the trick: obligation schemas trigger on
**properties in the induced ontology, never keywords in prose**, because a schema
that fires on the word "mass" is a grep with a compliance budget. Asserted by a test.

The honest limit is stated rather than glossed: induction makes the ontology free,
not *correct*. Cross-organisation alignment is unsolved and is kill-signal 6.

### 8. Missing enterprise integration chapter

**Now:** §21, built, not described. One decision: **integrate with the standards the
incumbents were compelled to support, not with the incumbents.**

| | |
|---|---|
| **SARIF** | GitHub / GitLab / Azure DevOps PR annotations. The whole product surface for six months |
| **ReqIF 1.x** | DOORS, DOORS Next, Polarion, Codebeamer, Jama, Cameo — all of them speak it |
| **CSV/Excel** | where the mass budget actually is. A budget is a rollup with declared completeness (§4.1) |
| **FastAPI** | six endpoints, every one with an offline equivalent |

Two rules the implementation taught: a clean run says **nothing** (annotating passing
requirements is how a bot gets muted), and unanswerable claims are summarised once,
not annotated each.

### 9. No pricing

**Now:** §18, in code (`economics/theorem.price`). Three meters derived from the law:
`certificate.emitted`, `certificate.accepted`, `library.conformance.annual`. Three
properties, each test-asserted:

1. unit price stable in volume — unpredictable unit cost makes customers ration the
   behaviour the flywheel needs;
2. unit price tracks `parties`, because value does;
3. **nothing per seat** — seat pricing taxes exactly what VERITAS exists to encourage.

The `capture` dial (0.25) is a documented parameter, not a secret.
`veritas price --parties 5` re-derives it on the customer's machine with their
numbers.

### 10. Weak switching costs

**Now:** §20.3 — conceded, and made a *stance*.

- Inward: **one YAML file**. That is why anyone tries it.
- Outward: certificates export cleanly; offline verification is the designed path;
  the API **refuses** `POST /v1/verify` with a 501 (§5.2).

A trust business that locks in its customers has misunderstood what it is selling.
The strongest counter-argument — low switching costs plus a reproducible substrate is
how you get commoditised by a hyperscaler — is stated in §20.3 rather than hedged. It
is the largest strategic risk in the document, and it is bet on, not dodged.

### 11. Reposition: AI verification platform → infrastructure for computational judgment

**Now:** the title, §0.2, and §19. The reframe is load-bearing rather than cosmetic:
it is what makes the judgment a *primitive* (`certify` / `verify` as function calls),
what makes Claim IR worth being neutral about (§16.4), and what makes §19 the natural
next move rather than a feature.

### 12. Reactive → proactive gate (intent → simulation → judgment → verification → execution)

**Now:** §19 — `gate.py`, built with **no new machinery**.

`JudgmentGate.guard(preconditions, action)` executes iff the gate allows; otherwise
`GateRefusal`, carrying enumerated reasons. §19.2: **the refusal is the product.** An
agent told *"you may not act because `Beam_42.margin` is UNVERIFIABLE:
`yield_strength` has no source"* has been given what autonomous systems normally lack
— a reason. Not a probability. Not a hedge.

This is why VERITAS is infrastructure for the agentic era and not a document tool: a
model can be *asked* to be careful; it cannot be *made* to be.

### 13. The missing theorem

**Now:** §1.4, and it is executable.

> No computational decision should increase trust beyond the evidence that supports
> it.

Placed in the lineage of type preservation, the data-processing inequality,
conservation of energy, and semantic security — with the DPI analogy carried far
enough to be useful rather than decorative: reasoning is post-processing;
post-processing cannot add evidence.

It is `lattice.check_conservativity`, it runs in `Certificate.__post_init__`, and it
**raises**. An over-claiming certificate is not rejected by review. It is not
constructable.

---

## Part 2 — What building it changed

Ten defects, in the **design**, not the typing. Full table in §24.

| # | Defect | Consequence |
|---|---|---|
| 1 | L0's PASS selected as the judgment's verdict | `PASS` for an unbound requirement |
| 2 | `SATISFACTION` treated as hypothetical | A proof over a handbook constant reported **A0** |
| 3 | Unsat cores indexed rows by origin label | A confident `FAIL` with a satisfiable core |
| 4 | Undeclared symbol → dimension mismatch | *"Your units are wrong"* meaning *"you never told me the units"* |
| 5 | Affine-unit rule in a docstring, never implemented | `30[degC] + 5[degC]` = 308.15 °C |
| 6 | One-sided refutation | `FAIL` for a requirement that merely was not entailed |
| 7 | Gate presets calibrated against defect 2 | Fixing the bug made `DEFAULT` refuse everything |
| 8 | Supersession collapsed `superseded` into `stale` | Two different facts, one word |
| 9 | CI certified statements in isolation | Missed the contradiction — the finding worth having |
| 10 | One reading from a weak fleet reported `AMBIGUOUS` | Billed the engineer for *our* coverage gap |

**All ten are the same defect**: claiming slightly more than had been earned. Not a
coincidence. Over-claiming is the default state of any system that produces answers,
which is the argument for the `raise`, for proof-checking every proof, and for
`meet_assurance([]) == UNTRUSTED`.

Defect 3 was caught by the independent proof re-checker **before any test existed** —
the system's own paranoia doing its job on the first realistic input.

### Architectural changes these forced

- `Checker.gate_only` — a gate's answer is not a verdict (§7.2)
- `HYPOTHETICAL_KINDS = (CONSISTENCY,)` — everything else is evidential (§2.1)
- Faithfulness joins the meet as a derivation step, not an annotation beside it
- `lra.select_by_core` — cores are label sets, not row indices (§10.1)
- `UndeclaredSymbol`, deliberately *not* a `DimensionError` (§7.2)
- `ast.check_affine_wellformed`, structure-driven so a new node is a loud error (§4.2)
- L2 `_satisfaction` three-valued, with the inconsistent-premises case (§7.1)
- `certificate.audit_payload` — the receiving side answers "no" instead of raising (§1.4)
- Gate presets recalibrated: `min_assurance` is a weak dial; the flags are the real ones
- `_contradictions` in CI — grouped per entity to keep cores minimal and legible
- `CompileResult.ambiguous` vs `insufficient_agreement` — our gap is not their fault

### New in the tree

`economics/`, `gate.py`, `adapters/{sarif,reqif,tabular,ci}.py`, `api/server.py`,
`cli.py`, `profiles/space.py`, `examples.py`, and 386 tests including an AST-level
purity suite that forbids clocks, RNGs, network calls, float literals, and broad
exception handlers in the deterministic plane.

---

## V3.0

Judgment primitive, CEL-V, Conservativity, the VKG, Claim IR v2, the two-plane trust
model, checker levels L0–L5, certificates and the hash-chained ledger, N-version
formalisation, impossibility boundaries. Scored 9.2/10; the gap was everything in
Part 1.

## V5-preview — primitive replacements + deployable demo

- **Weakest-link signatures** (`signature.py`): the multiset of meet-determining
  supports as the carried algebraic object; the lattice becomes its projection.
  Compositional (multiset union), commutative/associative, never-strengthening;
  distinguishes portfolios the scalar collapses. Derivable from every existing
  certificate — a pure addition.
- **Genealogical composition** (`economics/genealogy.py`): evidence channels
  declare ancestry; correlation is an interval bounded by shared descent
  (Fréchet-anchored); Pessimal Composition law — identical genealogy makes a
  second attestation worth exactly zero; `diversification_advice` prices the
  remedy.
- **Sentinel decomposition** (`judgment/sentinel.py`): watched/residue split of
  every claim against a versioned sensor ontology; Residue Monotonicity tested;
  `residue_retired_by` prices instrumenting a new observable in the scheduler's
  currency. Every V4.2 certificate is the degenerate sentinel (S = ∅), stated
  as such.
- **Theorem 8 — Judgment–Attention Separation** (`tests/test_v5_primitives.py`):
  statically checked over the import graph: no path from the learning/
  scheduling/measurement plane into the verdict path.
- **Deployable demo site** (`web/`): static, zero-build, Vercel-ready
  (`cd web && npx vercel`). Fabricates nothing — cascade, blast radius,
  revalidation order, bench numbers, scale curves and the schedule are real
  engine outputs exported by `tools/export_web_data.py`.
- Suite: 615 → 664 passing.

## V6 — the Gemini plane

Gemini proposes. Decision procedures dispose. Five capabilities added, each
paired with a deterministic gate; not one of those gates is a model.

### Added

* `src/veritas/gemini/` — the untrusted plane, below the lattice.
  * `client.py` — one network seam. Every failure is an abstention; content-addressed
    record/replay (`Cassette`) so an evidence pack can carry the model calls that
    produced it; per-model token and cost accounting.
  * `ingest.py` — PDF / scan / photograph / table → candidate statements. Every
    statement must carry a verbatim quote found in the source, and every numeral in
    the statement must appear in that quote. A fabricated requirement cannot enter.
  * `repair.py` — counterexample-driven repair. Gemini proposes edits to an unsat
    core; an exact-rational LRA solver accepts or rejects each one before a human
    sees it, and rejections are fed back. An accepted repair is still `UNTRUSTED`.
  * `narrate.py` — executive summary with a grounding firewall: every numeral in the
    prose must appear in the facts handed to the model, or the draft is destroyed
    and the deterministic template is published instead.
  * `flywheel.py` — adversarial paraphrase generation and corpus mining, gated on an
    SMT equivalence proof.
  * `prefilter.py` — long-context conflict shortlisting in front of the solver, with
    a sound symbol-overlap baseline the model can only add to, and an explicit
    `HEURISTIC` / `EXHAUSTIVE` completeness declaration.
* `showtime.py` and `veritas showtime` — the sixty-second demo, five acts, ~80 ms.
  Act 3 shows a repair proposal being rejected by the solver.
* `certification/` and `veritas evidence-pack` — ISO 26262-6, DO-178C/DO-333,
  IEC 61508-3, EU AI Act. Clauses VERITAS does *not* address are listed by name in
  the same table.
* `action.yml`, `.pre-commit-hooks.yaml`, `.github/workflows/gemini-plane.yml`.
* `GEMINI.md`, `docs/DEMO_SCRIPT.md`, `docs/FLYWHEEL_MEASURED.md`.
* `tools/flywheel_bench.py` — measures whether the corpus compounds.

### Invariants

* `test_the_verdict_plane_cannot_even_import_the_gemini_plane` — there is no import
  edge from the code that emits verdicts into the code that talks to a model. The
  Gemini plane's exemption from the purity rules is compensated by this, not granted.
* `test_the_gemini_plane_cannot_name_a_verdict_type` — no module under `gemini/`
  imports `Verdict`, `VerdictKind`, `Certificate` or `Assurance`.
* `test_no_schema_lets_a_model_emit_a_verdict` — no `responseSchema` exposes a
  verdict, assurance or confidence field for a model to write into.

### Defects found and fixed

* **#13 — the grounding firewall reprinted the figure it rejected.** The rejection
  notice listed the ungrounded numerals, putting "$4.2 million" in front of the
  reader inside its own refusal. Now reports the shape of the violation; tokens are
  retained for audit only.
* **#14 — the firewall fired on prose.** Substring matching read "passing silently"
  as a `PASS` verdict. Word boundaries.
* **#15 — identifier digits were checked as quantities.** `Bus_1` and `A320` caused
  correct transcriptions to be rejected by the ingest gate.
* **#16 — mined patterns matched exactly one string.** Patterns were derived from the
  raw sentence but matched against a form with the trailing period stripped, so no
  mined pattern ever generalised. Found because the measured coverage curve was flat
  rather than noisy.
* **#17 — a relation was chosen by what matched, not what worked.** Framing C
  selected the first relation keyword found rather than the first that produced a
  candidate.
* **#18 — a copula eleven tokens from its value was read as a measurement.**
  "Panel A **is** to be designed such that its dry mass does not go beyond 980 kg"
  was read as `Panel.A = 980[kg]`: a confident wrong equality, not an abstention.
  Invisible to every coverage metric, because a misreading counts as coverage.
  Equality readings now require the value to follow the copula closely.

Defects #16–#18 were found by `tools/flywheel_bench.py`, which was built to measure
the moat and instead measured a flat curve — see below.

### Not shipped: the compounding claim

`docs/FLYWHEEL_MEASURED.md` records a negative result. The equivalence gate holds —
growth has never introduced a wrong reading — but the coverage curve the moat
argument depends on is **flat**, because a verdict needs a semantic majority and
mining lifts hard sentences from zero readers to one. The mechanism ships, the
benchmark ships, and the claim is withdrawn from `README.md` and `GEMINI.md` until
it is measured true. `--assert-declining` turns it into a build failure for whoever
tries next; it is deliberately not wired into CI, because a permanently-red check is
a check everyone learns to ignore.
