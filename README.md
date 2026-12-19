# VERITAS — Nebius × NVIDIA coding agent

VERITAS generates candidate patches with **NVIDIA Nemotron through Nebius Token
Factory**, executes caller-defined checks, detects failures, retries using those
failures, and explains the recorded evidence. It exports reviewable patches and
logs without changing the source repository. Model output stays in the existing
untrusted plane; check results are observations, never formal certificates.

```bash
pip install -e ".[dev,api]"
# Set NEBIUS_API_KEY in your environment; never commit the key.
export NEBIUS_BUDGET_USD=0.10  # example cumulative reservation limit in USD
veritas agent status --probe
docker pull python:3.12-slim
python tools/coding_demo.py --workspace ../cart-demo --output ../cart-evidence
veritas agent verify ../cart-evidence
veritas agent review ../cart-evidence --output ../patch-review.html
# Start the local task and review interface at http://127.0.0.1:8766/
veritas agent serve --repo ../cart-demo
```

The live coding workflow requires a real Nebius key and makes real runtime
inference calls. There is no offline model fallback. The older `showtime`
command below is a separate requirement-verification demonstration.

See [coding-agent setup and architecture](docs/CODING_AGENT.md),
[hackathon demo and evidence checklist](docs/NEBIUS_NVIDIA.md), and
[the example task](examples/coding/task.json). The coding executor runs locally
with Docker; the existing serverless website does not execute coding jobs.

The offline patch-review page shows real candidate diffs, baseline and candidate
logs, model receipts, explanations and local review notes. Reproduce varied
historical repository bugs with the [evaluation harness](docs/CODING_EVALUATION.md)
and follow the [three-minute demo](docs/CODING_DEMO.md). Its results are a small
development sample; implementation test counts do not measure agent solve rate.

## Existing requirement-verification engine

### AI writes the engineering spec. A theorem prover decides whether to believe it.

VERITAS reads your requirements — a 300-page supplier PDF, a scan, a photo of a
whiteboard — and tells you which of them **cannot all be true at once**, with the
exact statements responsible, in milliseconds, with a proof a stranger can
re-check offline without trusting us.

A model reads and proposes. It is never allowed to decide — and which model it
is makes no difference to any answer below.

```bash
pip install -e . && veritas showtime      # 60 seconds. No API key needed.
```

---

## The thing to look at first

Act 3 of the demo. The model has just found a contradiction and proposes a fix:

```
round 1  [REJECT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 160[kg]
          solver: REJECTED_UNSAT. the set is still unsatisfiable with this edit applied
          model's rationale (untrusted): Relax the rev-C floor toward the original
          allocation; 160 kg keeps the harness change while reducing the overrun.

round 2  [ACCEPT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 145[kg]
          solver: ACCEPTED. LRA: a model exists
```

Round one reads perfectly and is wrong — 160 is still above the 150 ceiling
seven pages away. It cost one solver call and never reached a human.

**Every other AI demo shows a model succeeding. This one shows a model being
wrong and being caught before anybody saw it.** That is the product.

---

## The model is interchangeable. That is the point.

Not "we called an LLM." Four capabilities a model is genuinely better at than
code, each paired with the deterministic gate that makes a wrong answer free:

| The model does | The gate | Gate is |
|---|---|---|
| reads PDFs, scans, photos, merged-cell tables | every statement carries a **verbatim quote found in the source** | string containment |
| proposes edits to an unsatisfiable core | each edit is **decided by an LRA solver** before a human sees it | a theorem prover |
| writes the executive summary | **every numeral must appear in the facts it was given**, or the draft is destroyed | set membership |
| shortlists which requirement pairs to decide | a **sound symbol baseline** runs independently; the model can only *add* pairs | set inclusion |

Not one gate is a model. *A grader that can be wrong is not a firewall.*

**And because no gate is a model, no gate cares which model it is.** Google,
OpenAI and Anthropic are three wire formats behind one seam. Run the demo
through each and the acts come back byte-identical — same unsat core, same
rejected repair, same certificate — because the verdict was never computed from
the vendor's response, only from its text:

```console
$ veritas interchange
  vendor       acts     unsat core   tokens    est. cost   verdicts
  google       5        2            6390      $0.0041     identical
  openai       5        2            6390      $0.0033     identical
  anthropic    5        2            6390      $0.0308     identical

  Cost spread for identical work: 9.4x. Model risk here is a procurement
  question, not an architecture one.
```

`tests/test_provider_interchange.py` runs the whole demo through all three and
fails the build if any conclusion moves. **A verdict that changed with the
vendor would prove the model was on the trust path** — so the test is not a
compatibility check, it is the safety property, executed.

**The asymmetry that makes this work:** because the model is classified
`UNTRUSTED`, VERITAS can afford to use it aggressively — ten repair proposals
where nine are wrong costs a fraction of a cent and zero risk. A *trusted* model
would have to be cautious. Ours doesn't.

Capabilities are **declared, not assumed**: the three APIs genuinely differ, and
a vendor that cannot read a PDF on its chosen surface returns a named abstention
rather than a mangled request. `veritas model-status` prints the matrix.

Full architecture and declared residuals: [`MODELS.md`](MODELS.md).

---

## The boundary is structural, not aspirational

No schema exposes a `verdict` field for a model to write into. No module in the
untrusted plane can *name* a verdict type. And **the plane that emits verdicts
cannot import the plane that talks to a model at all** — a reviewer doesn't have
to read the call graph, because the graph has no edge to read.
`tests/test_purity.py` fails the build if one ever appears.

```
A0  Proved      a theorem, with an independently checkable proof object
A1  Enclosed    a sound over-approximation
A2  Sampled     a statistic with a stated seed and interval
A3  Attested    a human put their name to it
UNTRUSTED       everything else — including everything a language model said
```

`meet` is the worst input. A proof over a handbook constant is **A3**, not A0.
*The arithmetic being a theorem does not launder the evidence.*

---

## Check it without trusting us

This is what makes it infrastructure rather than a tool. The certificate format
is a published spec, and the verifier shares **no code** with the engine:

```console
$ python3 vcf_verify.py cert.json --ledger ledger.json
PASS (2 warnings)  cert.json
  R1   ok    identity           recomputed b3:f7495bff1575ab25...
  R1b  ok    certificate-id     recomputed b3:a3ca2ec384846369... over verdict, assurance, derivation and replay
  R1c  warn  unbound-fields     not covered by the certificate id: reading, rendered, attestations, ...
  R2   ok    conservativity     meet over 8 derivation step(s) = A3; declared A3
  R8a  ok    chain-order        1 leaf/leaves link in order to b3:8b5e6b96f2fe8...
  R8b  warn  anchored-root      matches a LOCAL anchor. Detects tampering by anyone but the issuer;
                                publish the root externally to bind the issuer too
```

Stdlib only, zero dependencies, ASCII output, readable in one sitting, runs in an
air-gap. **R1b is the rule that matters**, and it was missing until a review tried
to forge a certificate and succeeded: `R1` bound the *question* and nothing bound
the *answer*, so a supplier could take a check that genuinely said `FAIL`, edit
one string to `PASS`, and this verifier accepted it. The engine had always been
right — `Certificate.id` commits to the verdict, the assurance, the derivation and
the replay bundle — and the defect was entirely in the thing meant to catch it.

Eight forgeries, and what stops each:

| Tamper | Caught by |
|---|---|
| verdict `FAIL` -> `PASS` | **R1b** certificate id |
| verdict `PASS` -> `FAIL` | R1b |
| assurance badge `A3` -> `A0` | R1b **and** R2 conservativity, independently |
| binding value `120` -> `10` | R1 **and** R1b |
| derivation steps deleted | R1b and R2 |
| replay bundle swapped | R1b |
| epoch rewritten | R1b |
| ledger leaf rewritten | R8a chain-order |
| history erased *and the chain recomputed* | R8b — only because `dump()` seals |

The last one is why `Ledger.dump()` anchors by default. A consistent rewrite
passes every link check; what catches it is a root committed before the edit.
A local anchor cannot bind the issuer, who holds both — and the verifier says so
in words rather than letting the weaker property pass for the stronger.

`R1c` is the same instinct pointed at ourselves: it *names every field the
signature does not cover*, so nobody mistakes the human-readable `reading` line
for evidence.

The engine is proprietary; [**the format and its verifier are
Apache-2.0**](docs/SPEC/VCF-1.md). That asymmetry is the strategy, not a
concession — a supplier must be able to check a prime's certificate at zero cost
and zero procurement, or certificates never cross an organisational boundary and
there is no plane, only a linter.

Reproduce every row: `python -m pytest tests/test_conformance.py`.

---

## In a pull request, today

```console
$ veritas ci requirements.md --sarif out.sarif
[CONTRADICTION] this requirement set cannot all be satisfied:
    These 2 statements cannot all be true at once:
      - Bus_1.dry_mass >= 180[kg]
      - Bus_1.dry_mass <= 150[kg]

3 certificates | 1 CONTRADICTION | 1 FAIL | 3 UNVERIFIABLE | 0 AMBIGUOUS | coverage 100%
```

No model of the spacecraft. No ontology. No integration. It read a Markdown file
and found a real defect at A0 with a minimal core, in English. Exit code is 1.

**The whole integration story is six lines.** Findings land in the Security tab
and inline on the diff, where an engineer is already looking:

```yaml
- uses: veritas/veritas@v1
  with:
    file: requirements.md
    evidence-pack: do178c      # optional: uploads the audit artifact
```

No key required. Without one the deterministic N=3 fleet runs at full strength
and every verdict is still available — what degrades is *which documents can be
read*, never correctness. An action that silently required a third-party API to
gate a merge would have made that API load-bearing for a safety process, which
is the failure this project exists to prevent.

Five things it can say — `PASS`, `FAIL`, `INCONCLUSIVE`, `UNVERIFIABLE`,
`AMBIGUOUS` — plus `MISSING_OBLIGATION`: *a judgment you never wrote was
required*. Nothing was wrong with what you wrote. That is the failure mode that
actually loses spacecraft.

---

## Install

```bash
python -m pip install -e ".[dev]"   # Python 3.11+
python -m pytest                    # 1361 passed, 0 skipped
```

Zero required dependencies for the deterministic plane — which is what makes
air-gapped deployment cheap by construction rather than by heroics.

| | |
|---|---|
| `veritas showtime` | **the 60-second demo** — including a repair the solver rejects |
| `veritas interchange` | **the moat, on stage** — same demo, three vendors, byte-identical verdicts |
| `veritas ci FILE` | run in a PR; emit SARIF; exit non-zero on FAIL |
| `veritas ingest FILE --verify` | PDF / scan / photo / prose -> statements -> verdicts |
| `veritas repair FILE` | propose repairs; the solver judges each one |
| `veritas narrate FILE --prove-firewall` | watch the firewall destroy a fabricated draft |
| `veritas demo --html f` | the cascade: supplier revision -> blast radius -> repair -> replay |
| `veritas bench` | ClaimBench: measured precision/recall/replay, seeded, replayable |
| `veritas evidence-pack STD FILE` | ISO 26262 / DO-178C / IEC 61508 / EU AI Act export |
| `veritas model-status` | which vendor is live, what it can read, and what happens if none is |

<details>
<summary><b>Everything else</b> — economics, lifecycle, learning plane, profiles, scheduler</summary>

`veritas price`, `veritas distill`, `veritas explain`, `veritas consistency`,
`veritas check`, `veritas verify`, `veritas failure-matrix`, `veritas serve`,
`veritas flywheel`. Trust as a dynamical system — lifecycle decay, degradation
states, differential verification, counterfactual blast radius, an explicit
objective function and a half-bounded risk scheduler — is documented in
[`docs/VERITAS_V4_ARCHITECTURE.md`](docs/VERITAS_V4_ARCHITECTURE.md) and
[`docs/VERITAS_V4_2_ADDENDUM.md`](docs/VERITAS_V4_2_ADDENDUM.md). Real, tested,
and deliberately not on the front page: breadth is not the pitch.
</details>

---

## Start here, by audience

* **Judging?** [`docs/JUDGES.md`](docs/JUDGES.md) — five minutes, every claim
  verifiable by command. Then [`docs/PITCH.md`](docs/PITCH.md).
* **Here for the model plane?** [`MODELS.md`](MODELS.md) — the three vendors,
  the capability matrix, and what each gate catches.
* **Building on it?** [`docs/SPEC/VCF-1.md`](docs/SPEC/VCF-1.md) — the format,
  the eight rules, and how to write your own verifier.
* **Want numbers?** [`BENCHMARKS.md`](BENCHMARKS.md) — measured
  precision/recall/replay on a seeded corpus that regenerates bit-identically.
* **Want the business?** [`docs/STRATEGY.md`](docs/STRATEGY.md) — wedge,
  pricing, and a moat argued as mechanisms rather than adjectives.
* **Want the failure story?** [`docs/FAILURE_MATRIX.md`](docs/FAILURE_MATRIX.md)
  and [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md).

---

## Honest limits

VERITAS **cannot**: guarantee the formalisation was faithful (that is A3, and A3
means *a human said so*); verify that the theory matches reality (it proves
things about models); find defects in what you did not write (only that you
*should have*, and only if a schema exists); decide out-of-fragment claims
(QF_NRA, transcendentals, PDEs); align two organisations' names for the same
bolt; or stop a determined human — attestation is a signature.

**Every number in `veritas selftest` is synthetic.** It was invented to exercise
the machinery, not measured from a real programme. Stated here, printed by the
example, and stated again in the architecture, because a verification company
that quietly ships fabricated evidence in its own demo has already answered the
only question that matters about it.

The **flywheel** is the sharpest case. The gate holds — no mined pattern has
ever produced a reading that disagreed with the baseline — but the *compounding*
claim built on top of it is **not currently substantiated**:
`tools/flywheel_bench.py` measures the coverage curve as flat, and
[`docs/FLYWHEEL_MEASURED.md`](docs/FLYWHEEL_MEASURED.md) says why. The mechanism
ships, the instrument ships, the claim does not. A moat asserted is a moat that
has not been checked.

---

## What building this found in itself

Fourteen real defects in the design as specified — a proof reporting A0 over a
handbook constant, an unsat core that was satisfiable, non-entailment reported
as refutation. Every one was the same defect: **the system claiming slightly
more than it had earned.**

The V6 pass found six more, and all six were in the shop window rather than the
engine: the public page claimed a test count against a suite a third larger; the
judge-facing document reported a stale pass/skip line; the version string was
simultaneously `1.0.0`, `5.0.0`, `V5` and `V6` across four files. The existing
honesty gate guarded the *generated* payload and worked perfectly — it simply
never looked at prose, and prose is where humans read.

`tests/test_self_description_is_honest.py` now fails the build if any
human-facing surface quotes a count the repository has not measured, and
`tools/sync_self_description.py` makes satisfying it cost one command — because
a gate that is expensive to satisfy is a gate somebody eventually switches off,
and a switched-off gate protects nothing.

The pattern holds across every pass: none of these was a wrong verdict. All of
them were the system describing itself slightly more favourably than it had
checked. It does not stop. The machinery is what catches it.

---

*Trust is conserved.*
