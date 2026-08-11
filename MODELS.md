# The model plane in VERITAS

> **The model proposes. Decision procedures dispose.**
>
> Three vendors, one seam. Google, OpenAI and Anthropic are
> interchangeable here, and `tests/test_provider_interchange.py` fails the
> build if swapping one moves a single verdict.

This document exists because "we use an LLM" is not an architecture, and because
the interesting question about any LLM integration is not *what the model does*
but **what happens when it is wrong**. Every capability below is described
together with the mechanism that catches it being wrong, because in this system
those are the same design.

---

## The one-paragraph version

VERITAS is a verification substrate whose single law is *trust is conserved*: no
computational decision may report more trust than its evidence supports. Gemini
sits **below** that law — it reads, proposes, rephrases and shortlists, and it is
classified `UNTRUSTED` in exactly the same way a regex is. What is new in this
release is that VERITAS now uses a frontier model for the five things a frontier model is
genuinely better at than code, and pairs each one with a deterministic gate that
makes a wrong answer *free*.

The result is the thing that is hard to build and easy to explain: **an AI system
that cannot ship a wrong answer, because the thing that checks it is not another
AI.**

---

## The five capabilities

| Module | What the model does | What stops it lying | Gate is |
|---|---|---|---|
| `untrusted/ingest.py` | reads PDFs, scans, photos, merged-cell tables | every statement must carry a **verbatim quote found in the source**; every numeral in the statement must appear in that quote | string containment |
| `untrusted/repair.py` | proposes edits to an unsatisfiable core | each edit is applied and **decided by an exact-rational LRA solver** before a human sees it | a theorem prover |
| `untrusted/narrate.py` | writes the executive summary | **every numeral in the prose must appear in the facts it was handed**, or the whole draft is destroyed | set membership |
| `untrusted/flywheel.py` | generates adversarial paraphrases | a mined pattern enters the corpus only on an **SMT equivalence proof** against a known-good reading | SMT validity |

> **On the flywheel, honestly.** The gate holds: across every run of
> `tools/flywheel_bench.py`, growth has never introduced a wrong reading. The
> *compounding* claim built on top of it does not yet hold — the measured coverage
> curve is flat. [`docs/FLYWHEEL_MEASURED.md`](docs/FLYWHEEL_MEASURED.md) records
> the result, the diagnosis and the two real parser defects the attempt exposed.
> The mechanism and the instrument both ship. The claim does not.
| `untrusted/prefilter.py` | shortlists which requirement pairs are worth deciding | a **sound symbol-overlap baseline** runs independently; the model can only add pairs, never prune one | set inclusion |

Notice the fourth column. Not one gate is a model. A grader that can be wrong is
not a firewall.

---

## What a frontier model buys, and what it does not

Three of the five are not portable to a text-only model, and one of them is the
reason the product works at all. None of them is portable to *one vendor only* —
the capability matrix below is declared per provider, and a vendor that cannot
honour a request abstains with a named reason instead of mangling it:

```bash
veritas model-status          # who is live, and what each surface accepts
```

| Vendor | key | images | documents | server-side schema | thinking budget |
|---|---|---|---|---|---|
| google | `GEMINI_API_KEY` | yes | yes | yes | yes |
| openai | `OPENAI_API_KEY` | yes | no | yes | no |
| anthropic | `ANTHROPIC_API_KEY` | yes | yes | prompt-enforced | yes |

The capabilities that matter:

* **Native document and image understanding.** The bottleneck in requirements
  verification has never been the solver — it is that the requirements are in a
  300-page supplier PDF, a scanned interface control document, or a photograph of
  a whiteboard. Every formal-methods tool in existence begins *after* someone has
  retyped that. `veritas ingest` deletes that step, and it is the single
  capability here with no offline substitute.
* **Structured output with `responseSchema`.** Each task gets the narrowest
  vocabulary that can express it. Note what is absent from every schema in
  `untrusted/schemas.py`: there is no `verdict` field, no `assurance` field, no
  `confidence` field the system reads. *A model cannot report a verdict it has no
  slot to write into*, which is cheaper enforcement than a code review.
  `tests/test_gemini_plane.py::test_no_schema_lets_a_model_emit_a_verdict` pins it.
* **A million tokens of context.** Contradiction search is O(n²) in the worst
  case. At 12,000 requirements — a real aircraft programme — almost every pair
  shares no quantity and cannot possibly conflict. Gemini holds the whole
  specification and proposes which pairs are worth deciding.
* **Thinking budget as a per-task dial.** Set to `0` for extraction and
  narration, `-1` for repair and adversarial generation. Narration in particular
  must *not* reason its way to a number; it is a transcription task wearing prose
  clothing, and giving it a reasoning budget is giving it a budget to compute
  with.

---

## The gate that is worth reading the code for

`untrusted/narrate.py`, in full, is about twenty lines of logic:

```
ground set := every numeral appearing in the FACTS block handed to the model
check      := every numeral appearing in the model's prose ∈ ground set
```

No embeddings. No entailment model. No second LLM grading the first — those are
all the same trust failure one layer up. This check cannot be wrong: it is string
containment over a finite set, it runs in microseconds, and its failure mode
(rejecting a correct narrative that restated a number unusually) is the safe one.

Consequences, stated plainly:

* The model is structurally prevented from **computing**. "A 13% margin" is
  rejected unless `13` was in the facts, *even when the arithmetic is correct* —
  because the system cannot distinguish correct arithmetic from a plausible
  invention, and arithmetic belongs to the solver.
* A rejected draft is not shown, not shown-with-a-warning, and not shown behind a
  flag. The deterministic template is published instead.
* The rejection notice reports the **shape** of the violation, never the tokens.
  Reprinting "$4.2 million" inside its own rejection notice publishes it anyway.

See it fire, on demand, in one command:

```bash
veritas narrate examples/requirements.md --prove-firewall
```

```
FIREWALL PROOF — a fabricated draft is fed to the check on purpose.
  draft headline: "Verification saved an estimated $4.2 million and 11 weeks of schedule"
  published: NO
  reason: ungrounded numerals: 11, 18, 312, 4.2, 61, 99.4;
          verdict or magnitude words not present in the facts: MILLION
```

### Declared residual

Small spelled-out numbers ("two statements", "three weeks") are **not** checked.
Blocking them would reject ordinary English — "one of the two bounds" is
discourse, not a quantity claim — and a firewall that fires on prose gets
switched off, after which it protects nothing. The mitigation is instruction (the
system prompt requires numerals) plus the observation that every claim worth
fabricating is large, precise, or monetary, and all three reach for a numeral or
a magnitude word (`million`, `percent`, …), which **are** checked.

This limitation is stated here, in the module, and in the failure matrix, rather
than discovered later by someone else.

---

## The boundary, enforced structurally

Three mechanisms, in increasing order of strength:

1. **No verdict field in any schema** — the model has nowhere to write one.
2. **The Gemini plane cannot name a verdict type.** No module under `untrusted/`
   imports `Verdict`, `VerdictKind`, `Certificate` or `Assurance`. A type you
   cannot name is a type you cannot construct.
   → `test_the_gemini_plane_cannot_name_a_verdict_type`
3. **The verdict plane cannot import the Gemini plane at all.** There is no
   import edge from the code that emits verdicts into the code that talks to a
   model. A reviewer does not have to read the call graph to believe it; the
   graph has no edge to read. The only two exceptions are the command line and
   the demo script, both of which sit *above* `Engine.certify`.
   → `test_the_verdict_plane_cannot_even_import_the_gemini_plane`

The Gemini plane is exempt from the repository's purity rules (it calls a
network, reads a clock, catches broadly so that every model failure becomes an
abstention). That exemption is **compensated, not granted**: the rule that
matters for an untrusted plane is not "no floats", it is "nothing trusted may
depend on you", and that is what the two tests above assert. Exempting a file
without them would be trading a real invariant for a green tick.

---

## Failure is a supported state

Every seam that can fail returns an abstention. No key, no network, HTTP 429,
malformed JSON, truncated output, a safety block — all of them produce a
`ModelReply` with `error` set, and none of them raises into a caller. A
verification tool that crashes when a model is down has made the model
load-bearing, which is the one thing this architecture forbids.

```bash
veritas gemini-status
```

```
  model                gemini-2.5-flash
  key_present          False
  live                 False
  degraded_mode        deterministic N=3 fleet only

  Not an error. With no key the deterministic N=3 fleet runs at full
  strength and every verdict in this system is still available.
```

---

## Replay: the model calls are evidence too

`untrusted/client.py` records every call content-addressed as
`request_hash → reply` in a **cassette**. This is not a test fixture. It is the
same idea as `ReplayBundle` (ARCHITECTURE §10) applied to the one genuinely
non-deterministic component in the system:

```bash
VERITAS_MODEL_CASSETTE_LEGACY=run.json veritas ingest supplier_spec.pdf --verify   # record
VERITAS_MODEL_CASSETTE_LEGACY=run.json veritas ingest supplier_spec.pdf --verify   # replay, offline
```

Ship the cassette beside the certificates and a third party re-derives every
verdict on their own hardware, with no API key, no network, and no trust in us.
The cassette digest goes into the evidence pack, which is what lets an EU AI Act
Article 12 logging claim be made honestly: the untrusted inputs to a decision are
logged alongside the decision.

---

## Cost, metered rather than asserted

`UsageLedger` accumulates prompt/candidate/thought tokens and wall time per
model, and every report carries an estimated cost with its basis declared:

```
Gemini calls: 4, 6390 tokens, est. $0.0041
```

The estimate uses a published list price that can go stale, so it is labelled an
estimate everywhere it appears and **no decision depends on it**. It exists so
that the flywheel's central economic claim — verification gets cheaper the more
you verify — is a measured curve rather than a slide.

---

## Commands

| | |
|---|---|
| `veritas showtime` | the 60-second demo — five acts, including a repair the solver rejects |
| `veritas ingest FILE --verify` | PDF / scan / photo / prose → statements → verdicts |
| `veritas repair FILE` | propose repairs for a contradiction; the solver judges each |
| `veritas narrate FILE` | executive summary, gated by the numeral firewall |
| `veritas narrate FILE --prove-firewall` | watch the firewall destroy a fabricated draft |
| `veritas flywheel 'STATEMENT'` | adversarial variants → mined coverage, gated by SMT |
| `veritas evidence-pack do178c FILE` | certification export, non-coverage declared |
| `veritas gemini-status` | is the plane live, and what happens if not |

Every Gemini command accepts `--recorded`, which replays a fixed transcript so a
reviewer with no API key sees every code path run. It replays *model text only*:
the parser, the solver, the certificate machinery and every gate above run live
against it. The banner always says which mode you are looking at.

---

*Trust is conserved.*
