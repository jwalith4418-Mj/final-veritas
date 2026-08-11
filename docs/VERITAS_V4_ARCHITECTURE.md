# VERITAS — Infrastructure for Computational Judgment

**Version 4.0** · supersedes V3.0 · status: architecture ratified, MVP implemented and green

---

> **Trust is conserved.**
>
> No computational decision may increase trust beyond the evidence that supports it.

That sentence is the product. Everything below is its consequences.

---

## 0. Abstract

Every engineering organisation runs on claims: *the beam holds*, *the mass closes*,
*the link budget has margin*. Claims are produced once and then **re-convinced**
endlessly — at design review, at the supplier interface, at the customer audit, at
the regulator, and again after every revision. The producing is engineering. The
re-convincing is overhead, and it is the majority of the work.

The overhead exists because a claim, as it moves between people, loses everything
that made it credible. A number in a slide has no derivation, no provenance, no
sensitivity, and no statement of what it assumed. The receiving engineer has one
option: redo it, or believe it. Both are expensive. One is worse.

**VERITAS is a substrate for producing, composing, and preserving machine-checkable
judgments about engineering artifacts.** A judgment carries its own evidence, its own
derivation, and — crucially — its own honest statement of how much it is worth. It
can be handed to a stranger, a regulator, or a future employee, and re-checked on
their hardware, offline, without trusting us and without asking us.

The design is four commitments:

| | |
|---|---|
| **One primitive** | the judgment `J = ⟨Γ; Δ; κ; φ⟩` |
| **One IR** | CEL-V, with a denotational semantics over the Verified Knowledge Graph |
| **One invariant** | **Conservativity** — assurance never increases across a derivation |
| **One honest boundary** | natural language → formal is `UNTRUSTED` by construction, forever |

What changed in V4 is not the mathematics. V3 described a verification platform.
V4 describes what that platform is *for*, states the economic law that makes it
worth money, names the asset that compounds, and — most consequentially — moves
the system from **reactive** (auditing what was decided) to **proactive** (a gate
that decisions pass through). It also contains the results of actually building the
thing, which found nine real defects in the design as specified. Those are in §24,
because a document that describes an implementation it has not written is a wish.

### 0.1 The one sentence

> **VERITAS is the trust layer for engineering decisions: it makes every claim
> carry its own proof, and makes over-claiming impossible.**

### 0.2 Why this is infrastructure and not a tool

A tool is bought to do a job. Infrastructure is adopted because everything else
starts assuming it exists.

Git is not "a tool for version control"; it is the thing every other developer tool
now assumes. S3 is not "a place to put files"; it is the thing that let a generation
of software stop thinking about durability. Stripe is not "a payments tool"; it made
"charge a card" a function call, and then every business plan on earth quietly
started assuming that function call existed.

Each of those did the same thing: **took an unavoidable, universally-paid,
badly-done cost, and made it a primitive.**

The unavoidable, universally-paid, badly-done cost in engineering is *convincing
someone your number is right*. It is paid by every engineer, in every discipline, in
every company, on every revision, forever. It is currently done by making slides.

VERITAS makes it a primitive: `certify(judgment) -> certificate`, and
`verify(certificate) -> bool` that anyone can run, offline, without us.

The test of whether this is infrastructure is not whether the API is elegant. It is
whether, five years in, a supplier contract says *"deliverables include certificates"*
in the same unremarkable tone that a contract today says *"deliverables include a
Git repository"*. §16 and §17 are the argument that this is reachable; §16.5 is the
list of observations that would prove it is not.

### 0.3 What is new in V4

| § | Addition | Why it exists |
|---|---|---|
| 1.4 | **The Missing Theorem**, executable | The invariant, stated as the thing it is |
| 3.1 | **Induced ontology** | The ontology-maintenance objection, answered by deleting the ontologist |
| 16 | **Beachhead, wedge, kill-signals** | V3 had a market. It did not have a *first* customer |
| 17 | **The Convincing Cost Law** | V3 had no economic theorem. This is it |
| 18 | **Pricing** | "Contact sales" is not a pricing model |
| 19 | **The Judgment Gate** | Reactive → proactive: from auditor to component |
| 20 | **The Judgment Graph** | The moat, the flywheel, and honest switching costs |
| 21 | **Enterprise integration** | SARIF, ReqIF, spreadsheets. Where the work actually lives |
| 22 | **Metrics that bind** | Numbers that can embarrass us, published |
| 24 | **What the implementation found** | Nine real defects. The document is downstream of the code |

---

## 1. Design Principles and the Governing Invariant

### 1.1 Principles

1. **One primitive.** Everything in the system is a judgment or a fact about a
   judgment. Not "checks", "rules", "tests", "lints", and "policies" — those are
   five words for one thing, and the five-word version is why verification tools
   accrete into unusable sprawl.

2. **One IR with a semantics.** CEL-V means something independent of the code that
   evaluates it (§4). If the IR is defined by its implementation, then "the same
   claim" means "the same version of our binary", and the certificate is worthless
   the day we ship a patch.

3. **Unrepresentable, not forbidden.** The bad state should be impossible to say,
   not merely against the rules. An unregistered unit is not a validation error; it
   is a `DimensionError` at parse time, because a system that *can* express
   `3 smoots` will eventually be persuaded to. Likewise trust amplification: it is
   not policed, it is unconstructable (§1.4).

4. **The boundary is stated, not hidden.** Every certificate names its own trust
   boundary in the sentence a human reads. A verification system that is coy about
   its limits is not a verification system; it is a confidence generator, and
   confidence generators are why we are here.

5. **Fail closed, loudly.** Every ambiguity resolves toward "I cannot answer".
   Every internal contradiction raises rather than degrades. A crash is loud and
   gets fixed; a wrong answer is quiet and ships.

### 1.2 The lattice

Assurance is a total order, and it is deliberately short:

```
A0  Proved      a theorem of the declared theory, with an independently
                checkable proof object
A1  Enclosed    a sound over-approximation: the answer is inside these bounds
A2  Sampled     a statistical statement with a stated seed, sample count, and
                confidence interval
A3  Attested    a human or an institution has put their name to it
UNTRUSTED       everything else, including everything a language model said
```

`meet` is the maximum rank — the *worst* input wins. Four classes and a floor is
not a simplification; it is the observation that engineers already reason in exactly
these categories and have never needed a fifth.

### 1.3 Conservativity

> **Conservativity.** For any judgment `J` derived from steps `s₁…sₙ`,
>
> ```
> assurance(J) ⊑ meet(assurance(s₁), …, assurance(sₙ))
> ```
>
> A derivation may lose assurance. It may never gain it.

The meet is taken over the whole derivation DAG: every checker, every binding used
as evidence, and the faithfulness of the natural-language bridge if one was crossed.

### 1.4 The missing theorem, and why it is a `raise`

State it plainly:

> **No computational decision should increase trust beyond the evidence that
> supports it.**

This is the theorem the current generation of AI systems violates constantly and
structurally. A language model reads a document of uncertain provenance and emits a
fluent paragraph. The paragraph is more confident than the document. Nothing in the
system records that the confidence was manufactured rather than derived — and
because fluency reads as authority, the manufactured confidence is *more*
persuasive than the honest uncertainty it replaced. That is not a bug in a model.
It is the absence of a conservation law.

Every mature computational field has one:

| Field | Conserved | Consequence |
|---|---|---|
| Type systems | Well-typedness | `preservation`: evaluation cannot make a term ill-typed |
| Information theory | Information | Post-processing cannot increase mutual information |
| Thermodynamics | Energy | No perpetual motion |
| Cryptography | Secrecy | Computation on ciphertext cannot reveal the key |
| **Judgment** | **Trust** | **No derivation can out-claim its evidence** |

The data-processing inequality is the closest analogue, and the analogy is exact
enough to be useful: `I(X;Z) ≤ I(X;Y)` for any Markov chain `X → Y → Z`. You cannot
learn more about the world by thinking harder about a fixed observation. Trust obeys
the same shape. Reasoning is post-processing. Post-processing cannot add evidence.

In VERITAS this is not a principle in a document. It is `lattice.check_conservativity`,
it runs in `Certificate.__post_init__`, and it raises `ConservativityViolation`. An
over-claiming certificate is not rejected by review — it is **not constructable**.
The test suite asserts this structurally, and the implementation caught the design
violating its own theorem twice (§24).

One deliberate asymmetry: on the *emitting* path a violation must raise, because a
caught violation is a wrong answer that ships. On the *auditing* path — a certificate
that arrived from a supplier — it must be a finding, because a verifier that crashes
on a malformed input has answered "is this sound?" with a stack trace instead of
"no", and is a denial-of-service surface besides. `audit_payload` never raises;
`Certificate.__post_init__` always does. Both are the same principle pointed in
opposite directions.

---

## 2. The Computational Primitive: The Judgment

```
J = ⟨ Γ ; Δ ; κ ; φ ⟩

Γ   context      the entities, their properties, their declared dimensions
Δ   bindings     symbol -> value | interval | distribution, each with provenance
κ   kind         the question being asked
φ   proposition  a CEL-V formula
```

`id(J) = H(C(J))` — content-addressed over the canonical form. Two engineers who
write the same requirement in a different order, in different words, through
different formalizers, get the same identity. This is load-bearing: it is what makes
the cache sound, the ledger meaningful, and cross-organisation deduplication
possible without anyone sharing a database.

(The implementation initially failed this: the certificate's *derivation* iterated
bindings in authoring order while the normative form sorted them, so the same
judgment produced three different certificate ids depending on typing order. §24.)

### 2.1 The kinds

| Kind | The question | Bindings are |
|---|---|---|
| `CONSISTENCY` | Can these propositions all be true at once? | hypotheses |
| `SATISFACTION` | Does the artifact state entail the requirement? | evidence |
| `PLAUSIBILITY` | With what probability, under this declared uncertainty? | evidence |
| `COMPLIANCE` | Does this conform to the named standard clause? | evidence |
| `DISCHARGE` | Is this obligation met? | evidence |

The hypotheses/evidence column is not decoration. `CONSISTENCY` asks a question
about the *propositions*; the provenance of the numbers is irrelevant to whether two
statements contradict, so an UNSAT result is a theorem at A0 regardless of where the
numbers came from. Every other kind asserts something about a real artifact *using*
its bindings as testimony — so their provenance is in the meet, and a claim resting
on a handbook constant is A3 no matter how clean the arithmetic.

V3 got this wrong, the implementation shipped the bug, and the test suite caught it:
"Beam 42 meets a 1.5 factor of safety" was emitted as **PASS at A0** — the badge
meaning *proved* — on the strength of a handbook number and a value scraped from an
FEA report, with the provenance filed in a footnote called "conditions". That is
precisely the trust-laundering this system exists to prevent, performed by this
system, in this system's own vocabulary. Conservativity is not a footnote (§24, defect 2).

### 2.2 Verdicts

```
PASS           entailed
FAIL           refuted — the negation is entailed
INCONCLUSIVE   the evidence admits both outcomes
UNVERIFIABLE   the question cannot be reached: something is missing
AMBIGUOUS      the statement has more than one reading and we will not pick
```

The five-way split is the product. Collapsing `INCONCLUSIVE` into `FAIL` is the
most tempting and most expensive error available: it sends an engineer to redesign a
part that may be fine, and the second false alarm is the one that gets the tool
switched off. Collapsing `UNVERIFIABLE` into `FAIL` teaches engineers that the tool
cries wolf. Collapsing `AMBIGUOUS` into anything at all means a machine picked which
of two readings you meant — which is a language model emitting a verdict with extra
steps.

**`MISSING_OBLIGATION` is not in this list**, because it is not a verdict about a
judgment. It is the finding that a judgment *you never wrote* was required (§9). It
is the most valuable output in the system and it is structurally invisible to every
tool that only checks what you wrote down.

### 2.3 Provenance

```
DOC(locator, span)          a human wrote it, here
LIBRARY(entry, version)     a standard says it, with a citation
ARTIFACT(content_hash)      a tool produced it, and this is the tool's output hash
MISSING(symbol)             nothing supplies this
```

There is no unsourced constructor. A binding without provenance cannot be built —
`MISSING` is a provenance, and it is the one that makes a judgment `UNVERIFIABLE`
and names exactly what would fix it. "I don't have a value for this" and "the value
is 0" are different statements, and every system that has confused them has produced
a spectacular failure eventually.

---

## 3. The Verified Knowledge Graph

Nodes are judgments. Edges are:

```
depends_on    this claim's premise
discharges    this claim satisfies that obligation
refines       this claim is a sharper version of that one
contradicts   these two cannot both hold
supersedes    this claim replaces that one
```

The VKG is append-only. Nothing is deleted, because *currency* and *history* are
different queries and a system that answers only the first cannot answer "what did we
believe in March, and on what basis?" — which is the question every accident
investigation opens with.

Supersession marks the replaced judgment `superseded` and its forward cone `stale`.
Those are different facts prompting different actions: one is finished, the other
needs re-checking. (The implementation marked the whole cone `stale`, losing the
distinction — §24, defect 8.)

### 3.1 The ontology is induced, not authored

The standard objection to any knowledge graph is correct: **ontology maintenance
becomes unbearable at scale.** Someone must decide that `Beam_42.yield_strength` and
`beam42.yield` are the same property, and that someone becomes a department, and the
department becomes the reason the project is abandoned.

VERITAS does not have that person, because the ontology is a **projection of the
bindings that were actually used**:

```python
Ontology.induce(judgments)   # entity, property, unit — read off Δ
```

An entity exists because someone bound a property of it. A property exists because
someone gave it a unit. Nothing is declared in advance; nothing is maintained; the
marginal cost of the ontology for a new project is zero, and the ontology is
automatically exactly as complete as the work that has been formalised — never more,
which is the failure mode of authored ontologies, and never less, which is the
failure mode of not having one.

What this buys is what obligation schemas trigger on (§9): **properties in the
induced ontology, never keywords in prose.** A schema that fires on the word "mass"
is a grep with a compliance budget. A schema that fires on *"an entity that has a
`mass` property in kilograms and a `mass_limit`, and no discharged judgment about
its `mass_growth_allowance`"* is a statement about the graph, and is exactly as
checkable as the graph is.

The honest limit: this makes the ontology free, not *correct*. If two suppliers call
the same bolt different names, the induced ontology contains two bolts and VERITAS
will not notice. Alignment across organisations is a real problem, it is unsolved
here, and §16.5 lists it as a kill-signal rather than pretending the induction trick
disposes of it.

### 3.2 Propagation

Effective status is a meet over the dependency DAG, `O(|V| + |E|)`:

```
support(J) = meet over dependencies d of:
    SUPPORTED     if effective(d) = PASS
    UNDERMINED    if effective(d) ∈ {INCONCLUSIVE, UNVERIFIABLE, AMBIGUOUS}
    UNSUPPORTED   if effective(d) = FAIL
```

and `effective(J) = (local(J), support(J))`, displayed pessimistically. A downstream
`PASS` above a failed premise renders **`PASS/UNSUPPORTED`** — locally valid,
globally unusable — which is the correct engineering meaning: *the calculation is
right; its premise is dead.*

Note the deliberate asymmetry with §1.3, which looks like an inconsistency and is
not. `meet_assurance([])` is `UNTRUSTED`: an empty derivation means nothing was
checked, so it must yield the bottom. `meet_support([])` is `SUPPORTED`: no
dependencies means no dead premises, so it must yield the top. Same word, opposite
unit. Making them agree would either declare unchecked things proved, or declare
every root claim unsupported. The test suite pins both, because the "consistency"
fix is the tempting one.
---

## 4. CEL-V: Syntax, Semantics, Canonical Form

CEL-V is small on purpose. Every construct earns its place by naming a defect class
that engineers actually ship.

```
term  ::= rational | symbol | term op term | fn(term…) | rational[unit]
prop  ::= term ⋈ term            ⋈ ∈ {=, ≤, <, ≥, >}
        | P[prop] ⋈ rational      probabilistic bound
        | rollup(terms, ⋈, term, complete|partial, family)
        | monotone(symbol, term, ↑|↓, lo, hi)
        | prop ∧ prop | prop ∨ prop | ¬prop
```

**Rationals, never floats.** `0.1 + 0.2 == 0.3` is true in CEL-V. A verification
tool that inherits binary floating point inherits a defect class it exists to
detect, and the test suite forbids float literals in the deterministic plane by AST
inspection rather than by asking nicely.

**Units are types.** Dimensions form a free abelian group over exact `Fraction`
exponents. `lookup_unit` raises on anything unregistered — a system that can express
`3 smoots` will eventually be talked into it. The registry includes `lbf` and `lbf_s`
*precisely so that the Mars Climate Orbiter defect is representable and therefore
catchable*: 1 lbf ≔ 0.45359237 kg × 9.80665 m/s², exactly, not 4.448.

`N_m` is deliberately **absent**. Torque is dimensionally energy and is not energy;
CEL-V cannot express that distinction, so it declines to offer a unit that would
imply it can.

### 4.1 Rollups and the completeness declaration

```
rollup([m₁ … mₙ], ≤, limit, complete, family)
```

The `complete` flag is the whole point. **The sum of the rows you have is not the
sum of the contributors.** A rollup whose index family is not declared complete
cannot bound anything from above, and `encode.rollup_to_cmp` *refuses* to emit an
upper bound for a partial family rather than quietly assuming closure.

This is the single most valuable refusal in the system, because it is exactly the
defect the spreadsheet cannot detect about itself. `tabular.to_judgment` will not
accept `complete=True` without a stated basis — *"CAD BOM export rev C, 41 of 41
parts"* — because undeclared completeness is a type error, not a default.

### 4.2 Affine scales

`degC` and `degF` name **points** on an affine scale, not quantities. The parser
normalises `30[degC]` to 303.15 K, which makes the arithmetic well-defined and the
meaning wrong: `30[degC] + 5[degC]` evaluates to 581.3 K — 308.15 °C — when everyone
who writes it means 35 °C.

So: an offset-unit literal may appear only as a direct operand of a comparison. The
rule is deliberately conservative (it also refuses the meaningful `30[degC] + 5[K]`)
because the cost of refusing a meaningful sentence is an error message, and the cost
of accepting a meaningless one is a confident wrong verdict. Differences of
temperature *symbols* are unaffected — bindings normalise to absolute kelvin, so
`T_hot - T_cold` is a correct delta and the thermal-expansion schema still works.

V3 asserted this rule in a docstring and never implemented it (§24, defect 5).

### 4.3 Canonical form and fragments

`C(·)` gives content-addressed identity via BLAKE2b over canonical CBOR.
`classify_fragment` returns `QF_LRA`, `QF_NRA`, `PROB`, or `OUT_OF_FRAGMENT` — and
`OUT_OF_FRAGMENT` is an honest, common, non-embarrassing answer. Normalisation is
sound-but-incomplete (no multivariate GCD) and says so.

---

## 5. Claim IR v2: The Interchange Format

Claim IR is the serialised judgment: version, kind, canonical proposition,
bindings with provenance, assumptions, profile. It is the thing that crosses
organisational boundaries.

### 5.1 Identity

`id(J) = H(C(J))`, implementation-independent. Two organisations that never share a
database can discover they hold the same claim.

### 5.2 Verification is offline, by design

A certificate is verified by **re-executing the checker on the replay bundle**, on
the verifier's own hardware. A supplier hands a prime a bundle; the prime re-verifies
locally, trusting the mathematics and its own machine — not the supplier, and **not
VERITAS**.

The API therefore *refuses* `POST /v1/verify` and returns 501 pointing at
`veritas verify`. Asking VERITAS whether a VERITAS certificate is valid defeats the
purpose. This is not a missing feature; it is the feature.

The corollary is a business decision made explicitly in §20.3: certificates export,
and export cleanly. We are deliberately not holding the data hostage. A trust
business that locks in its customers has misunderstood what it is selling.

---

## 6. Trust Model and the Soundness Boundary

### 6.1 Two planes

```
COMPILATION PLANE (untrusted)          DETERMINISTIC PLANE (trusted)
─────────────────────────────          ────────────────────────────
NL -> CEL-V candidates                 CEL-V -> verdict
may call the network                   no clock, no RNG, no network
may use language models                pure functions of the request
produces PROPOSALS                     produces VERDICTS
                     └── attest() ──> (opens exactly A3 wide)
```

**No verdict is ever emitted by a language model.** Not "we try not to". There is no
code path. The test suite asserts the absence of one, and asserts by AST inspection
that the deterministic plane imports no `random`, no `requests`, no clock.

L3's Monte Carlo is the interesting case: it is *stochastic* but not
*nondeterministic*, because it draws from a counter-based BLAKE2b hash rather than a
PRNG's internal state. The same seed gives the same samples on any machine, any
Python build, next year. A statistical verdict that cannot be reproduced is not
evidence; it is an anecdote.

### 6.2 Attestation

`attest(judgment, role, signer, signature)` is the **only** door out of the
compilation plane, and it opens **exactly A3 wide**. Nothing discharges the
faithfulness condition at A0–A2, ever. Roles are gated: `design_authority`,
`responsible_engineer`, `chief_engineer`, `quality_assurance`,
`supplier_authorised_signatory`. The intern who was nearby is not a role.

This is the honest boundary. Three heterogeneous formalizers agreeing that
*"the yield strength of Beam 42 shall not exceed 250 MPa"* means
`Beam_42.yield_strength <= 250[MPa]` is **evidence**, and it is not proof. Agreement
never lifts the ceiling. If it could, the boundary would be a suggestion.

---

## 7. Verdict Semantics

### 7.1 Entailment is three-valued

The subtle, dangerous, and *very* tempting mistake is to test only whether `Γ ∧ ¬φ`
is satisfiable and report `FAIL` when it is. A model of `Γ ∧ ¬φ` demonstrates
**non-entailment**, not refutation.

Given a declared uncertainty of `x ∈ [5,15]` and a requirement `x ≤ 10`, such a
model exists (`x = 15`) and yet the requirement may well hold. So:

```
Γ ∧ ¬φ  UNSAT  ->  PASS          φ is entailed
Γ ∧  φ  UNSAT  ->  FAIL          ¬φ is entailed: genuinely refuted
both    SAT    ->  INCONCLUSIVE  with a witness for each side
neither SAT    ->  UNVERIFIABLE  the premises are self-contradictory:
                                 the requirement is not at fault
```

The last row matters: contradictory bindings entail everything. Reporting `FAIL`
there blames the requirement for a defect in the evidence and sends the engineer to
fix the wrong artifact.

V3 specified one-sided refutation. The implementation shipped it, and it was the
flagship over-claim in the system (§24, defect 6).

### 7.2 A gate is not a verdict

L0 answers *"is this proposition well-typed?"* — not *"does it hold?"*. Its PASS may
never be selected as the judgment's verdict; its FAIL is decisive, because a
dimensional defect makes every later verdict meaningless.

A tool that returns PASS for an unbound requirement because *the units check out*
would be the single most dangerous thing in the engineer's toolchain: it answers a
question nobody asked, in the voice of the question they did ask. V3 did not
distinguish gates from verdict-producers; the implementation duly emitted `PASS` for
`Beam_42.yield_strength ≤ 250 MPa` with nothing bound (§24, defect 1).

Equally: an undeclared symbol is `UNVERIFIABLE`, never `FAIL`. *"You never told me
the units"* is not *"your units are wrong"*, and a tool that cries wolf trains the
only person who can act on a true finding to ignore it (§24, defect 4).

---

## 8. The Compilation Plane

### 8.1 N-version formalisation

`N ≥ 3` heterogeneous formalizers, `≥ 2` vendors. Candidates are grouped by
**semantic** equality (SMT equivalence in-fragment, canonical form outside), not
string equality — otherwise N-version manufactures ambiguity out of formatting.

A semantic majority produces a judgment. No majority produces no judgment, every
candidate reading is shown, and **no verdict is emitted**. Ties fail closed.

Two distinct reasons to emit nothing, and they blame different people:

- **`AMBIGUOUS`** — two or more *distinct* readings. The sentence means more than one
  thing. A finding about the requirement.
- **`insufficient_agreement`** — one reading, reached by too few members. The
  sentence may be perfectly clear and *our fleet* too weak to read it. That is a gap
  in VERITAS, and reporting it as ambiguity charges the engineer for our coverage
  problem (§24, defect 10).

VERITAS does not pick. Picking would be a language model emitting a verdict with
extra steps.

### 8.2 Diversity is the whole point

If all three members share a failure mode, N=3 is N=1 with a bigger invoice. The
test suite asserts the fleet has genuinely different failure profiles, by running
them against sentences designed to break them differently.

### 8.3 Abstention is data

`formalize` always returns a `Candidate`; abstention is `proposition is None` *with a
stated reason*. A silent abstention is indistinguishable from a crash and corrupts
the agreement count.

### 8.4 Vendor quota

No vendor may hold more than 40% of formalisation traffic. A fleet that drifts to
one supplier is N-version in name only — correlated failure is the entire thing
N-version exists to avoid. The quota is not enforced below 20 calls, because a 100%
share of two calls is numerology, and a rule that fires on noise gets disabled.

---

## 9. Composition and Obligations

System-level certification is not "all the parts passed". It is:

```
Obligations(system) \ Discharged(system) = MISSING
```

An obligation schema is a predicate over the induced ontology that generates
required judgments. `MISSING_OBLIGATION` is the finding that a competent reviewer
would have asked a question you did not ask.

This is the highest-value output in the system and the hardest to sell, because it
finds problems in documents where **nothing is wrong with what is written**. Nothing
in Ariane 5 flight 501 was an unproved theorem. The conversion was simply never
required to be in range.

An obligation is discharged only by a **passing** judgment. Merely writing the claim
discharges nothing.

The space profile ships **six** schemas (§16.1). Six is not a domain model, and the
claim is not coverage. The claim is: each encodes a failure mode with a public
post-mortem or a published standard, so it is arguable from evidence rather than
authority; and **schema #7 onward must come from `distil_from_overrides`** — from
watching which findings engineers override and why — not from an ontologist. If
schemas are still hand-authored at a rate that scales with customer count after 12
months, the ontology objection has won (§16.5).

---

## 10. Certificates, Proof Objects, and the Ledger

A certificate carries: verdict, assurance, conditions, the full derivation, a replay
bundle, the frontier of what was not checked, and attestations. Plus `reading()` —
one sentence, in English, that states its own trust boundary.

### 10.1 Proofs are checked by someone else

Every proof object is re-validated by a checker that is not the one that produced
it. The L2 unsat core is minimised, then independently re-checked by
`lra.check_core` before emission.

This is not ceremony. It caught a real namespace confusion between origin labels and
row indices — the core extractor returned a "core" that was satisfiable — on the
*first realistic example ever run through the system* (§24, defect 3). That is the
argument for proof-checking every proof, made by the code rather than by this
paragraph.

### 10.2 What a certificate does not say

Offline replay verifies the **verdict**. It does not verify:

- that the formalisation was faithful (that is A3-with-attestation, at best);
- that the evidence is honest (that is the supplier's signature);
- that the theory matches reality (that is not in the deductive system, ever).

These are separate, separately-checkable components, and the certificate says so in
the line a human reads.

### 10.3 The ledger

Hash-chained, append-only, RFC-6962 Merkle. A `Leaf` is a type that **holds hashes**
— it is structurally incapable of carrying customer content. Publishing the root
discloses nothing and lets a customer prove to a regulator, years later, that a
certificate existed at a time, without VERITAS being alive to be asked.

Inclusion proofs verify offline. The test suite checks every leaf of every tree size
1–17 and asserts that tampering is rejected.

---

## 11. Knowledge Evolution

### 11.1 Supersession

Nothing is deleted. `supersede(old, new, reason)` marks `old` as `superseded:reason`
and its forward cone `stale:reason`, returning the set of certificates that
transition.

### 11.2 Incremental verification

Re-certifying everything on every change is correct and useless: the actual
constraint is a 30-second CI budget. `dirty_set` is forward-reachability from the
changed nodes — one stale constant lights up exactly its six downstream claims,
deterministically rather than heuristically.

The engine's cache is a pure content-addressed memoisation over
`(judgment, checker, seed, policy_hash, library_snapshot, runtime_digest)`. Because
it is content-addressed, it is *sound* — a cache hit is a proof that the inputs were
identical, not a guess that they probably were.

---

## 12. Failure Model

| Failure | Response |
|---|---|
| Conservativity violated | `raise` — never degrade. A bug in VERITAS |
| Two sound checkers disagree on PASS/FAIL | `SoundnessIncident` — `raise` |
| A proof fails independent re-check | `raise` |
| Unit libraries disagree at import | module refuses to load |
| Budget exceeded | `INCONCLUSIVE` with reason — never a guess |
| Out of fragment | `UNVERIFIABLE` with reason — a normal answer |
| Ledger chain broken | `LedgerCorruption` — fail closed |
| Foreign certificate malformed | **finding**, never a raise (§1.4) |

`ConservativityViolation` and `SoundnessIncident` are the two exceptions that must
never be caught below the process boundary on the emitting path. The test suite
asserts this by AST inspection, and additionally forbids catching `Exception` or
`BaseException` anywhere in the plane — a handler that broad swallows them by
accident.

---

## 13. Measurement and the Assets That Compound

### 13.1 Self-test

Mutation and seeded-fault harnesses. The detection rate published on ClaimBench is
measured against a seeded-fault corpus, and is **not** a marketing number.

### 13.2 The assets

1. **The formalisation corpus** — patterns, not sentences. A `Pattern` is a type that
   cannot carry a customer's text, so the privacy guarantee is structural rather than
   procedural, and the corpus is shareable across customers *by construction*.
2. **The certified constant library** — content-addressed snapshots with citations.
3. **The seeded-fault corpus** — what makes the detection-rate number falsifiable.
4. **The obligation schemas** — distilled from overrides.
5. **The override ledger** — the record of every time a human disagreed, which is the
   only honest source of schema #7.

### 13.3 The library is intervals, never points

A handbook's "yield strength of A36 = 250 MPa" is a **floor from a spec**, not a
measurement of the steel in this beam. Storing it as a point asserts a precision no
standard offers. `DEFAULT_LIBRARY` stores `[250, 280]` and cites ASTM A36/A36M-19.

---

## 14. Impossibility Boundaries

VERITAS **cannot**:

1. **Guarantee faithfulness.** NL → formal is `UNTRUSTED` forever. Attestation makes
   it A3, and A3 means *a human said so*.
2. **Verify the theory matches reality.** It proves things about models. Reality is
   not in the deductive system.
3. **Find defects in what you did not write.** It can find that you *should have*
   written it (§9) — only if a schema exists.
4. **Decide out-of-fragment claims.** QF_NRA, transcendentals, and PDE solutions are
   `UNVERIFIABLE` or A3-via-artifact.
5. **Align two organisations' names for the same bolt.** §3.1.
6. **Stop a determined human.** Attestation is a signature, and signatures can be
   applied carelessly. The ledger makes it *attributable*, not impossible.

Anyone claiming otherwise about a system like this is selling something.

---

## 15. Roadmap

The V3 MVP was too large. It has been cut, and the cut is the point: **everything
below the line is deferred until a customer's behaviour demands it.**

### 15.1 Shipped (this repository)

The smallest thing that is honestly useful:

- CEL-V: parser, types, canonical form, exact-rational LRA with checked cores
- Checkers L0–L5, with the fleet-wide contracts asserted mechanically
- The judgment, the certificate, the hash-chained ledger, offline replay + audit
- The VKG, induced ontology, obligation closure, six space schemas
- N-version compilation, offline fleet of three, `attest`
- The engine: policy table, content-addressed cache, Conservativity at emission
- **`veritas ci`** — the product surface (§21.1)
- The Judgment Gate (§19), the cost law (§17), pricing (§18)
- SARIF, ReqIF, tabular adapters; FastAPI service; CLI
- 386 tests, green

### 15.2 Deferred — deliberately

| Deferred | Until |
|---|---|
| External SMT solvers as cross-check members | a customer has an out-of-fragment claim they will pay to decide |
| The LLM formalizer in the fleet | offline coverage plateaus below the §22 target |
| Multi-tenant SaaS | ≥ 3 customers ask for it; on-prem is the beachhead's preference anyway |
| A web UI | never, if `veritas ci` is enough. The PR *is* the UI (§21.1) |
| The distillation loop, automated | there are enough override records to distil *from* |
| Cross-org ontology alignment | two customers actually try to federate |
| Anything in a "platform" | §16.5 has not fired |

### 15.3 Research programme

1. **Verified generation** — the gate (§19) as a component in an agentic loop, so
   that the model cannot emit an action whose preconditions are not judged.
2. **Distillation** — schemas from overrides, at a rate that does not scale with
   customer count.
3. **Coverage** — the fraction of engineering assertions that are formalisable at
   all. This is the existential metric (§22.1), and it is an empirical question
   nobody has answered honestly.
---

## 16. Go-to-Market: Beachhead, Wedge, Kill-Signals

V3 named a market. It did not name a *first customer*, which is the only part that
is hard.

### 16.1 The beachhead: commercial new-space primes and their suppliers

Not defence primes, not automotive, not medical devices. The selection is derived
from §17 rather than from enthusiasm:

| Criterion | New-space | Defence prime | Automotive tier-1 |
|---|---|---|---|
| Supply-chain density (`parties`) | **high** (≈12 suppliers, ≈3 reviewers, 40 engineers) | very high | high |
| Programme size | small — one team can adopt | vast | vast |
| Procurement cycle | **weeks** | 19 months | 9 months |
| Cost of a late defect | **catastrophic and legible** | catastrophic | high |
| Existing tooling | spreadsheets and DOORS | DOORS, entrenched | entrenched |
| Will run an unproven tool | **yes** | no | no |

The Convincing Cost Law (§17) says the saving scales with `parties − 1` — with
supply-chain *density*, not company size. New-space is the point of maximum
`density ÷ sales-cycle`. Defence has more density and a procurement cycle longer than
our runway; it is a year-3 market that the beachhead earns, not a market to start in.

The six space schemas (§9) encode: thermal expansion at qualification extremes, mass
growth allowance, margin stacking method, link-budget pointing loss, eclipse energy
balance, and interface unit systems. Each cites a standard or a post-mortem.

### 16.2 The wedge: *"are these requirements mutually satisfiable?"*

Not "verify your spacecraft". One question, decidable at A0, from a document alone,
with **no artifact, no library, no attestation, and no integration**:

```
$ veritas ci requirements.md
[CONTRADICTION] this requirement set cannot all be satisfied:
    These 2 statements cannot all be true at once:
      - Bus_1.dry_mass >= 180[kg]
      - Bus_1.dry_mass <= 150[kg]
```

This is the cheapest true thing the system can say, and it is *free of every
dependency that makes verification products fail to land*. It needs no model of the
spacecraft, no ontology, no buy-in from the CAD team, no data migration. It reads a
Markdown file.

It is also the honest demonstration of the entire thesis in one screen: a real
defect, found at the highest assurance class in the system, with a minimal core
rendered in English, independently re-checked before it was shown.

The implementation nearly missed this. Certifying each statement in isolation asks
*"does the artifact satisfy this?"* of a file with no artifact in it, and answers
`UNVERIFIABLE` three times: three shrugs, and the tool has said nothing, while the
actual defect sits *between* two of the statements (§24, defect 9).

**On-prem from day one.** The deterministic plane has no external dependencies —
that is what makes air-gapped deployment cheap *by construction* rather than by
heroics. A beachhead that cannot send its requirements to a startup's cloud is not an
obstacle to route around; it is the reason the architecture looks like this.

### 16.3 Land, then expand

```
consistency on a doc  ->  CI on every PR  ->  bind the artifact  ->  obligations
   (day 1, free)          (week 2)            (month 2)             (month 6)
        |                     |                    |                     |
   one Markdown file     one YAML file      one report hash     the thing that
                                                                 saves the mission
```

Each step is bought by the value of the previous one. Nobody is asked to believe in
the substrate. The obligation layer — the thing that actually prevents an Ariane
501 — is *last*, because it is the hardest to believe and the easiest to demonstrate
once the first three have earned the right to be listened to.

### 16.4 Claim IR is neutral on purpose

The strategy is to be **the format the incumbents' customers ask them to emit** —
not to integrate with the incumbents one at a time, and not to replace them. Same
move as §21: integrate with the standard they were compelled to support.

If DOORS exports Claim IR because three primes asked for it, VERITAS has already
won, and it does not matter whether those primes run our binary.

### 16.5 Kill-signals

Declared in advance, because a thesis that cannot be falsified is a religion.

| # | Signal | Window | What it kills |
|---|---|---|---|
| 1 | **Coverage** does not exceed 40% and does not rise with corpus growth | 12 mo | The product is an ambiguity detector, not a verifier. §22.1 |
| 2 | **Attach rate** below 30% of revisions | 12 mo | The event-product framing is wrong; this is a consultancy |
| 3 | Schemas still hand-authored at a rate scaling with customer count | 12 mo | The ontology objection wins; the profile layer's economics do not close |
| 4 | Engineers override `MISSING_OBLIGATION` >70% of the time | 6 mo | The schemas encode our taste, not their failure modes |
| 5 | No customer ever sends a certificate to a *second party* | 18 mo | The `parties − 1` term is zero. §17 is wrong and so is the beachhead |
| 6 | Two customers try to federate and the ontologies do not align | — | §3.1's honest limit is fatal, not merely acknowledged |

Signal 5 is the one to watch. The entire economic argument rests on certificates
crossing organisational boundaries. If they never do, VERITAS is a lint tool with
unusually good epistemics, and lint tools are not infrastructure.

---

## 17. The Economic Theorem: The Convincing Cost Law

Every piece of infrastructure that became inevitable had a law underneath it:

| | The law | The consequence |
|---|---|---|
| AWS | Capacity is a fixed cost paid for peak; demand is variable | Rent it |
| Snowflake | Storage and compute scale independently; coupling them wastes both | Separate them |
| Stripe | Payments cost is regulatory and fixed per integration, not per transaction | Amortise it once |
| Git | Merge cost grows with divergence, not with team size | Merge constantly |
| **VERITAS** | **Convincing cost grows with parties; producing cost does not** | **Certify once, convince many** |

### 17.1 The law

> **Producing a conclusion is paid once. Convincing others of it is paid once per
> party, per revision.**

```
review cost       = Θ(claims × parties × revisions)
certificate cost  = Θ(claims × revisions) + Θ(parties × replay)
```

The `parties` term moves from a **multiplier** to an **addend**. Replay is
milliseconds; review is hours. That is the whole business.

### 17.2 The equation

```
ΔC = (M − 1) · N · R · cov · (c_review − c_replay)      [convincing term]
   +           N · R · cov · d · det · (L_late − L_early)  [defect term]
   −           N · R · cov · c_check                       [cost term]
```

with `N` claims, `R` revisions, `M` parties, `cov` coverage, `d` defect rate, `det`
detection rate, `L` loss if caught late vs early.

**The leverage is `M − 1`.** Read the consequences honestly:

- **`M = 1` ⇒ the convincing term is zero.** One team, nobody to convince, no
  saving. The model must not flatter itself here, and it does not: `savings()`
  returns exactly 0 for the convincing term at `M = 1`, and the test suite asserts it.
  A lone engineer should buy a spreadsheet.
- **The saving is superlinear in supply-chain density**, and *not* in company size.
  This is what selects the beachhead (§16.1), and it is a falsifiable prediction, not
  a preference.
- **Breakeven is reported, not hidden.** `savings().breakeven_parties` is the `M` at
  which the convincing term alone pays for the system.

Every parameter is disputable and every one carries a stated source, tagged as
measured, published, or assumed. `explain()` prints the model to the customer with
the closing line: *"This model is meant to be argued with, not believed: every
parameter above is a number you can replace."* A cost model nobody can falsify is
marketing.

### 17.3 The flywheel

```
                  more certificates emitted
                            │
                            ▼
              more sentences seen ──> corpus grows
                            │              │
                            ▼              ▼
              more overrides recorded   coverage rises
                            │              │
                            ▼              ▼
                 schemas distilled     more claims formalisable
                            │              │
                            └──────┬───────┘
                                   ▼
                    more of an engineer's day is judged
                                   │
                                   ▼
                  more certificates emitted  ────────┐
                                                     │
                          (and each one has ▲ value  │
                           because M grew) ──────────┘
```

As an equation:

```
value(t+1) = value(t) · coverage_growth(corpus) · (parties(t) − 1)
```

Two multiplicative terms, and they are independent:

- **`coverage_growth(corpus)`** — the corpus makes more sentences formalisable. It
  is shareable across customers *by construction*, because a `Pattern` is a type that
  cannot hold customer text (§13.2). This is the only asset that compounds across the
  whole customer base without a privacy negotiation.
- **`parties − 1`** — each new party on the graph raises the value of every
  certificate already on it. This is the network effect, and it is the one V3 lacked.

The flywheel's honest weakness: `coverage_growth` is measured and might be flat.
Kill-signal 1.

---

## 18. Pricing

"Contact sales" is not a pricing model. It is an admission that you do not know what
you are charging for.

The meters are derived from the law, not from a competitor's page:

| Meter | Basis |
|---|---|
| `certificate.emitted` | the producing cost — Θ(claims × revisions) |
| `certificate.accepted` | the convincing value — Θ(parties), zero at `M = 1` |
| `library.conformance.annual` | the certified constant library, per standard |

Three properties, each asserted by a test:

1. **Unit price is stable in volume.** Running more claims must not move the
   per-certificate price. Unpredictable unit cost makes customers ration exactly the
   behaviour the flywheel needs.
2. **Unit price tracks the value the law predicts.** Price per certificate rises with
   `parties`, because value per certificate does. The meter is honest about what it
   charges for.
3. **Nothing is priced per seat.** Seat pricing taxes the thing VERITAS exists to
   encourage — more reviewers looking at more claims. The meters are certificates and
   conformance. Never people.

The `capture` dial (default 0.25 — a quarter of modelled net savings) is a parameter
in the code with a docstring, not a secret. A customer who disputes the model can
replace every number in it and re-derive the price; `veritas price --parties 5` does
exactly that on their machine.

---

## 19. The Judgment Gate: from Auditor to Component

This is the largest change in V4, and it uses **no new machinery**.

### 19.1 The reframe

V3 was reactive: something was decided, VERITAS audited it. Reactive verification has
a structural ceiling — it can only ever be a cost centre that says *no* late, and
organisations route around things that say no late.

The gate inverts it:

```
intent -> simulation -> JUDGMENT -> verification -> execution
                            │
                            └── no judgment, no execution
```

`JudgmentGate.guard(preconditions, action)` executes the action **iff** the gate
allows, and raises `GateRefusal` otherwise. Fails closed, loudly.

### 19.2 The refusal is the product

An agent told *"you may not act because `Beam_42.margin` is UNVERIFIABLE:
`yield_strength` has no source"* has been given the one thing an autonomous system
normally lacks: **a reason**. Not a probability, not a hedge, not a refusal to
answer — an enumerated, checkable, addressable reason.

This is why VERITAS is infrastructure for the agentic era rather than a tool for the
document era. Every autonomous system that takes consequential physical action needs
a component that can say *"the preconditions for this action are not judged"*, and
mean something formal by it. Nothing else in the stack can. A model can be asked to
be careful; it cannot be *made* to be.

### 19.3 The presets, and the dial that looks important and is not

```
STRICT     A3 floor · premises supported · compiled claims attested · no INCONCLUSIVE
DEFAULT    A3 floor · premises supported · attestation not required · no INCONCLUSIVE
ADVISORY   no floor  · reports, never blocks — but never permits a refuted premise
```

`min_assurance` is a far weaker dial than it appears, **and the reason is
Conservativity itself**: every judgment whose evidence is a document, a handbook, or
an FEA report meets down to A3, because that is what the evidence is worth. A0 and A1
are reachable only by `CONSISTENCY` judgments and by claims authored directly in
CEL-V with no evidential bindings. A policy demanding A1 of real engineering claims
does not demand rigour — it demands the impossible, refuses everything, and gets
switched off within a week.

This is not hypothetical. These presets were `A0/A1/A3` and were calibrated against
the §2.1 bug that let a proof over a handbook constant report A0. Fixing the bug made
`DEFAULT` refuse every real claim. **The presets, not the fix, were wrong** (§24,
defect 7).

The dials that actually separate the tiers are the flags: whether a dead premise
blocks, whether machine translation needs a human signature, whether "I don't know"
counts as "no".

And no dial produces "permit a refuted premise". `ADVISORY` tolerates *uncertainty*,
never *refutation*. A policy that waves through a claim proved false is not a lenient
gate; it is a broken one.

---

## 20. The Judgment Graph: Moat, Flywheel, Switching Costs

### 20.1 The moat is not the code

Every component of VERITAS is reproducible by a competent team: the LRA procedure is
textbook Fourier-Motzkin, the Merkle ledger is RFC-6962, the lattice is five
elements. A funded competitor rebuilds the substrate in nine months.

They cannot rebuild **the graph**.

The moat is the accumulated, cross-organisational **Judgment Graph**: the certified
claims, their derivations, their overrides, and — above all — the *edges between
organisations*. A prime that has accepted 40,000 supplier certificates has an asset
that is not the software. It is the fact that its suppliers' claims and its own claims
are in the same graph, content-addressed, mutually re-checkable, with a hash-chained
history that a regulator will accept.

The value of that graph to any one participant is a function of how many other
participants are on it. That is the network effect, stated as a mechanism rather than
a hope: **`parties − 1`** is the same term in §17.2. The economic law and the moat
are the same fact seen from two directions, which is the property every durable
infrastructure business has and no verification tool has ever had.

### 20.2 Research moat > product moat

The product moat is 9 months deep. The research moat is the honest one, and it is
three questions nobody has answered:

1. **What fraction of engineering assertions are formalisable at all?** (§22.1) We
   will publish the number even when it is embarrassing. Whoever measures it first
   owns the field's vocabulary for a decade.
2. **Can obligation schemas be distilled from overrides at a rate that does not scale
   with customer count?** If yes, domain knowledge becomes a compounding asset for the
   first time. If no, every knowledge-graph company's grave is our grave.
3. **What does verified generation look like?** (§19) The gate is the first primitive
   answer, and it is a small one.

A competitor can copy `lra.py`. They cannot copy an answer to question 1, because the
answer is measured, and measuring it requires the corpus, and the corpus requires the
customers, and the customers require having answered question 1 well enough to be
useful. That is the loop. It closes slowly and it does not open again.

### 20.3 Switching costs, honestly

Weak, and **deliberately so**.

- **Inward cost: one YAML file.** `veritas ci` in a pull request. That is the entire
  adoption cost, and it is the reason anyone tries it.
- **Outward cost: certificates export, cleanly.** Claim IR is documented, offline
  verification is the *designed* path (§5.2), and the API *refuses* to be the verifier.

A trust business that locks in its customers has misunderstood what it is selling.
The retention argument is not that leaving is hard; it is that the graph is worth
more each month and the exit is always open. If that is not enough, the product is
not good enough, and lock-in would only delay finding out.

The honest counter-argument, stated because it is the strongest one against this
section: low switching costs plus a reproducible substrate is how you get commoditised
by a hyperscaler who bundles it. The answer is §20.2 — the research moat and the
cross-org graph — and the answer might be wrong. It is the largest strategic risk in
this document, and it is not hedged, it is bet on.

---

## 21. Enterprise Integration

*"Where exactly does this live? DOORS? Polarion? Cameo? Excel?"*

The strategy is one decision: **integrate with the standards the incumbents were
compelled to support, not with the incumbents.**

### 21.1 SARIF — the product surface

Findings become GitHub / GitLab / Azure DevOps pull-request annotations. This is not
"an integration". For the first six months it is the **entire product surface**: a
command that runs in a PR, prints findings, writes SARIF, and exits non-zero.

The PR is the UI. Nobody has ever asked for another verification dashboard.

Verdict mapping is chosen to protect the only resource that matters — the engineer's
willingness to keep reading:

```
FAIL                                    -> error    (blocks)
AMBIGUOUS / UNVERIFIABLE / MISSING_OBL. -> warning
INCONCLUSIVE                            -> note
PASS                                    -> silent
```

And two rules learned from the implementation:

- **A clean run says nothing.** Annotating every passing requirement is how a bot gets
  muted, and a muted bot reports nothing at all — including the contradiction it did
  find.
- **Unanswerable claims are summarised once, not annotated each.** A requirements
  document contains no artifact; asking "does the artifact satisfy this?" of it and
  warning once per requirement is noise. The count stays in the metrics — summarised is
  not suppressed — and one line names exactly which bindings would decide them.

### 21.2 ReqIF — the requirements tools

DOORS, DOORS Next, Polarion, Codebeamer, Jama, Cameo, Dassault. **All of them speak
ReqIF**, because automotive and aerospace forced them to. VERITAS reads ReqIF 1.x —
SPEC-OBJECTS, resolved attribute definitions, XHTML values — and writes findings back
as a plain string attribute, which survives every round-trip in every tool.

Owning the requirement record is not the goal. Being visible inside it is.

### 21.3 Excel — where the mass budget actually is

Yes, Excel. The mass budget, the power budget, and the link budget live in a
spreadsheet on a shared drive, and that is where the double-counted 4 kg is. Refusing
to meet the artifact where it lives is how verification products die of purity.

A budget table maps to exactly one CEL-V construct: a **rollup with declared
completeness** (§4.1), and the declaration is the point. `detect_double_count` reports
rows that normalise to the same name and explicitly *declines to decide* whether two
rows named "Harness" are the same harness — that is a fact about the hardware, not
about the table.

CSV in, no xlsx dependency: `xlsx → csv` is a one-line export every engineer knows,
and taking a binary-format dependency into the verification plane to save that export
would be an unforced error.

### 21.4 The API

Six endpoints, thin over `Engine`. Every one has an offline equivalent — which is
what makes on-prem cheap (§16.2) — and `POST /v1/verify` deliberately returns **501**
(§5.2).

---

## 22. Metrics That Bind

Published on ClaimBench, including when they are bad. A metric that can only flatter
is not a metric.

### 22.1 Coverage — the existential one

> **The fraction of engineering assertions that are formalisable at all.**

If this does not rise with corpus growth, VERITAS is an ambiguity detector rather
than a verifier. Every CI run emits it (`Run.coverage`), so the number that decides
whether the product works is measured from day one rather than argued about at the
end of the year.

### 22.2 The rest

| Metric | Kills what, if wrong |
|---|---|
| Attach rate (fraction of revisions run) | the event-product framing |
| Detection rate on the seeded-fault corpus | the defect term in §17.2 |
| Override rate on `MISSING_OBLIGATION` | the schemas |
| Certificates crossing an org boundary | **the entire thesis** (§16.5 signal 5) |
| Cache hit ratio | nothing — an engineering number, reported for honesty |

---

## 23. Relation to Prior Art

| | What it does | What it does not do |
|---|---|---|
| SMT solvers (Z3, cvc5) | decide fragments | say what a claim is worth |
| Proof assistants (Lean, Coq) | A0 for everything | scale to an engineer's Tuesday |
| Requirements tools (DOORS) | store and trace | check |
| SysML / MBSE | model | decide |
| Model checkers | verify state machines | handle a mass budget |
| Static analysis (SARIF ecosystem) | find code defects | reason about physics |
| LLM "verifiers" | produce fluent confidence | conserve trust |

VERITAS's contribution is not a new decision procedure. It is the **conservation law**
and the primitive that carries it. Every component above is a citizen of the fleet
(§6.1); none of them says what its own answer is worth, because none of them has a
lattice to say it in.

---

## 24. What the Implementation Found

The V4 architecture is downstream of the V4 implementation, not the other way round.
Building it found **ten** real defects — in the design as specified, not merely in
the typing. Each is now a named regression test.

| # | Defect | Consequence | Where |
|---|---|---|---|
| 1 | L0's PASS selected as the judgment's verdict | `PASS` for an unbound requirement: *"the units check out, ship it"* | §7.2 |
| 2 | `SATISFACTION` treated as hypothetical | A proof over a handbook constant reported **A0**. Trust laundering, by us | §2.1 |
| 3 | Unsat cores indexed rows by origin label | A confident `FAIL` with a core that was satisfiable. Caught by the proof re-checker on the first realistic example | §10.1 |
| 4 | Undeclared symbol reported as a dimension mismatch | *"Your units are wrong"* when it meant *"you never told me the units"* | §7.2 |
| 5 | Affine-unit rule asserted in a docstring, never implemented | `30[degC] + 5[degC]` = 308.15 °C, silently | §4.2 |
| 6 | `SATISFACTION` refutation was one-sided | `FAIL` for a requirement that merely was not *entailed*. The flagship over-claim | §7.1 |
| 7 | Gate presets calibrated against defect 2 | Fixing the bug made `DEFAULT` refuse every real claim | §19.3 |
| 8 | Supersession marked the whole cone `stale` | "replaced" and "premise replaced" collapsed into one word | §11.1 |
| 9 | CI certified statements in isolation | Missed the contradiction between two requirements — the one finding worth having | §16.2 |
| 10 | One reading from a weak fleet reported as `AMBIGUOUS` | Billed the engineer for *our* coverage gap: "your sentence is unclear" meaning "our formalizers are weak" | §8.1 |

Two observations about that table.

**Every one of these is the same defect.** Each is a case of the system claiming
slightly more than it had earned: a gate's answer promoted to a verdict, a proof's
assurance detached from its evidence, a core asserted without being checked, an
absence reported as a fault, non-entailment reported as refutation, and — in the
tenth, found while writing this section — our own weakness reported as the
engineer's ambiguity. This is not a
coincidence and it is not carelessness. **Over-claiming is the default state of any
system that produces answers**, and it returns the moment the pressure is off. That
is why the invariant is a `raise` and not a principle, why proofs are re-checked by
a different checker, and why the empty meet is `UNTRUSTED`. The architecture is
not a description of good intentions; it is a set of machines built specifically to
catch its own authors.

**The mechanisms worked.** Defect 3 was caught by the independent proof re-checker
before any test existed — the system's own paranoia, doing exactly the job it was
built for, on the first realistic input. Defects 1, 2, 4, 6 were caught by tests
whose assertions came from the architecture's own claims. If the design had been
shipped as prose, all ten would have shipped with it.

---

## Appendix A: Reading a certificate

```
PASS for a SATISFACTION judgment (Does the artifact state entail the requirement?)
at assurance A3 (Attested: a human or an institution has put their name to it)
— reproducible from replay bundle b3:8326646ad3a, under 1 undischarged condition,
as of epoch e0.
```

Read it in this order:

1. **`A3`, not `PASS`.** The class is the claim; the verdict is only its subject.
2. **The condition.** What was assumed and not discharged.
3. **The replay bundle.** How you check this yourself, without us.
4. **The trust boundary.** Stated in the certificate, always.

## Appendix B: The invariant, in code

```python
def check_conservativity(claimed: Assurance, derivation: Sequence[DerivationStep]) -> None:
    floor = meet_assurance(s.assurance for s in derivation)
    if claimed.rank < floor.rank:
        raise ConservativityViolation(...)   # never a warning, never a downgrade
```

Called from `Certificate.__post_init__`. An over-claiming certificate is not
rejected. It does not exist.

---

*VERITAS V4.0 — Trust is conserved.*
