# Repository bug evaluation

The evaluation uses real historical bugs from three public Python repositories.
It deliberately includes preservation cases that catch a patch which only fixes
the example in an issue description. All checks are caller-defined, immutable
during the run, and executed in the same network-disabled Docker image as the
agent's candidates. No third-party code executes directly on the host.

| Case | Bug | Upstream provenance |
|---|---|---|
| boltons-bits-450 | Negative integer indexing and lower bounds in `Bits` | [boltons #450](https://github.com/mahmoud/boltons/pull/450) |
| dotenv-comment-600 | Empty unquoted values with inline comments; retain literal hashes | [python-dotenv #600](https://github.com/theskumar/python-dotenv/issues/600), [upstream fix](https://github.com/theskumar/python-dotenv/commit/f5485a61eefa5e686d6d5bdc7aa9ad6b104b1e92) |
| humanize-rollover-329 | Rounded suffix promotion with signs, modes and custom precision | [humanize #329](https://github.com/python-humanize/humanize/pull/329) |

`examples/evaluation/cases.json` pins each complete buggy parent SHA and reference
fix SHA. The three regression files were written for this evaluation; they are
not copies of the upstream test additions. Each case must fail with an assertion
on its buggy source, pass syntax validation, and pass the same checks after only
the editable source file is replaced by the upstream reference version. A control
failure aborts evaluation before any model call for that case.

The harness adds the frozen regression in a local commit on the pinned baseline.
For python-dotenv it also omits four documentation symlinks, because the executor
rejects links. The omitted paths are recorded in the control artifact. No package
source is otherwise changed before Nemotron receives it. Only the selected buggy
source, the instruction and check feedback enter the model context. Upstream fix
code and regression source are not sent as context. This does not exclude model
training contamination: all of these bugs and fixes are public.

```bash
docker pull python:3.12-slim
python tools/coding_benchmark.py --cache ../eval-cache --workspace ../eval-source \
  --output ../eval-runs --repeats 2
veritas agent verify ../eval-runs
veritas agent review ../eval-runs --output ../evaluation-review.html
```

Set `NEBIUS_API_KEY` privately and choose `NEBIUS_BUDGET_USD`. The harness performs real inference
and has no fixture fallback. For a larger response allowance, set
`NEBIUS_MAX_TOKENS=16384`. Use a new workspace and output for a different protocol.
`--resume` accepts the identical saved protocol and checks existing run manifests;
it skips completed runs. Finalized evaluations cannot be resumed or overwritten.
The prepared image ID, prompt, harness digest, pins and check hashes are saved in
the protocol. Agent reports include source snapshots, attempt status, immutable
check commands, timings, model token usage and request IDs.

The local account's demonstration runner enforces a cumulative $0.25 cap using
only verified free trial/promotional credits, including failed
calls and previous demo usage. That account-specific credential loader and ledger
are excluded from the distributed source. The public harness does not impose a
dollar cap; configure one with your provider or wrap the model transport. Before
the extension from $0.10, the signed-in console showed $0.97 free trial credit.
No card payment or paid top-up was performed. Hosted inference has normal token
prices; the demonstration is covered by the account's free allowance.

## Initial Nano evaluation history

The first recorded cohort allowed two attempts and 8,192 completion tokens per
call, with two repeated trials per case. Only the two boltons runs passed; the
other four runs exposed truncation, exact-text/escaping errors and a formatting
patch rejected by custom-precision checks. This is an observed 2/6, not an
implementation test failure and not a general agent solve rate.

Those failures motivated line-array replacements, explicit per-attempt model
errors, and a configurable bounded response allowance. A separate revised cohort
uses one trial per case and a 16,384-token allowance. Retain both cohorts; do not
pool them as if the protocol were unchanged. Delivered evidence contains the
actual revised outcomes, including any failures, and a side-by-side comparison.

The revised cohort passed 1/3 runs, again only boltons. A final exploratory
python-dotenv trial presented the original source as plain code to remove one
JSON escaping layer, with 8,192 tokens and one attempt. It was also rejected for
an exact-match error (0/1). The encoding changes and larger allowance did not
demonstrate better task success. The initial delivery retained all ten runs; the current viewer includes later follow-ups.
The initial runtime source is preserved separately in the delivery so its request
format and prompt can be inspected alongside the revised implementation.

To reproduce execution observations without buying inference, replay the saved
candidates and frozen regression checks against the exact source and image:

```bash
python tools/replay_coding_evaluation.py --evidence ../patch-review-evidence \
  --cache ../replay-cache --workspace ../replay-source --output ../replay-results
```

This verifies source and candidate hashes, reapplies each actual proposal, reruns
Docker checks, and compares observed statuses. It also reproduces rejected edits.
A provider error has no saved candidate and is explicitly skipped during replay.
Replay does not demonstrate that a fresh stochastic model call will behave the
same way. Model generation and repeatable candidate execution are different claims.

## Free-credit follow-up

Nemotron Super (`nvidia/nemotron-3-super-120b-a12b`) passed boltons and humanize
in a three-case cohort (2/3), while dotenv failed. The two successful patches also
passed the unchanged upstream mathutils suite (12 cases) and filesize suite
(70 cases), recorded separately as additional no-inference validation. This is
an improvement in demonstrated task coverage from one distinct bug to two.
The model, source presentation and later edit policy differ between cohorts;
the counts do not isolate the causal effect of model size.

Super's dotenv proposal exposed an orchestrator limitation: multiple edits to
one allowed file were rejected before checks. The implementation now validates
up to 30 non-overlapping replacements against original source offsets, commits
them atomically, rejects overlap and whole-file mixtures, and enforces the final
file-size limit. New reports identify `multi-edit.v2`; replay selects the older
policy for old reports so historical rejections remain reproducible.

Follow-ups added all 50 unchanged upstream parser tests alongside our independent
matrix. The prepared container is reproducible from
`examples/evaluation/Dockerfile.pytest`, with its base image and dependencies
pinned. A missing Click dependency was caught by the reference control before
any model call, then corrected in that image. To run only that stronger case:

```bash
docker build -f examples/evaluation/Dockerfile.pytest -t veritas-evaluation-pytest:8.4.2 examples/evaluation
python tools/coding_benchmark.py --case dotenv-comment-600 --extended-checks \
  --image veritas-evaluation-pytest:8.4.2 --repeats 1 \
  --cache ../eval-cache --workspace ../new-source --output ../new-results
```

The multi-edit Super trial at 8K was truncated (0/1). A 16K trial using NVIDIA's
recommended sampling settings made a plausible patch that erased a literal
`#tag` value; our independent preservation check rejected it. The next candidate
had an invalid schema (0/1); the budget guard prevented another explanation call.
A final lower-cost NVIDIA Lightning trial was also truncated (0/1). At that stage, 16 runs
were retained across seven development protocols; later additions are described below. No protocol was
retroactively changed or pooled into a general solve-rate claim.

The final result is **two of three distinct historical bugs solved**, with dotenv
still unresolved. This is a development benchmark with selection and training
contamination risks. Neither the passing implementation suite nor this small
sample establishes reliability on arbitrary unfamiliar repository issues.

The sample is selected, small, historical, Python-only and used for development.
Repeated trials are correlated; a descriptive binomial interval does not remove
that limitation. Passing our matrices is narrower than passing the full upstream
suite or solving arbitrary repository issues. No upstream pull request was sent.


## October 28 follow-up and stronger checks

The current review retains **18 live runs across nine protocols**. Two additional
Nano thinking-off profiles (2K and 1K with a format example) each failed the known
dotenv task. They reduced the observed responses to short completions, but did
not solve the patch-format and parser-logic problems. Thinking requested is saved
in receipts; it is not a claim about the provider's internal reasoning state.
The prompt's contradictory newline instruction has been removed.

The conservative account-specific reservation ledger now totals $0.24948528 of
the unchanged $0.25 free-credit cap. Observed token-price cost is an estimate of
$0.07722066, not an invoice. Successful calls do not refund their full reservations.
Further live inference stopped; there was no paid top-up or card transaction.

`tools/challenge_saved_patches.py` freezes extra inputs and expected outputs
before executing saved candidates. A host-side scorer compares JSON values;
expected values are outside the mounted candidate source and process. Empty
stdout with exit code zero fails. The immutable evidence includes baseline,
upstream reference, saved candidate and empty-output negative controls.

| Saved candidate | Additional inputs | Mismatches |
|---|---:|---:|
| Super boltons selected patch | 484 | 0 |
| Super humanize selected patch | 432 | 0 |
| Super dotenv previously rejected attempt 1, reevaluated with multi-edit support | 92 | 33 |

All buggy baselines failed these matrices, upstream fixed versions passed, and
empty-output controls were rejected. These are **post-hoc checks on known patches**,
not newly solved issues or held-out agent evaluation. The first challenge harness
attempt exceeded Windows command-line limits for humanize; it is retained as
`patch-challenge`. The verified harness uses batches of 64 inputs. The two-case
intermediate artifact is `patch-challenge-verified`; the complete three-case
result is `patch-challenge-expanded`.

The old Super dotenv proposal is particularly instructive: relaxing the edit
restriction lets it pass the original regression and 50 upstream parser tests.
The new matrix catches lost quoting after whitespace, including multiline quoted
values. It therefore **remains unresolved**, rather than becoming a third success
based on those insufficient checks. Future `--extended-checks` evaluations include
this 92-input matrix as a host-scored JSON assertion. Historical evidence and
frozen original regression files were preserved.

```bash
python tools/challenge_saved_patches.py --evidence ../repository-evaluation-super \
  --cache ../challenge-cache --workspace ../challenge-source --output ../challenge-results
```

A nonzero exit from this challenge is expected when the recorded dotenv patch
fails the stronger checks. Inspect `all_controls_valid` separately from candidate
success. This differs from replay, where matching a previously recorded failure
is a successful reproduction.

## Separate evaluation with held-out inputs

Nemotron Super passed the visible and held-out checks on three additional tasks.
The negative-size and growing-replacement cases in cachetools passed 30 and 48
held-out inputs respectively. The zero-length tail case in toolz passed 96.
Its reference came from an unmerged pull request. The harness scores only the
selected patch on held-out inputs and never returns those results to the model.
Two tasks share a package and public fixes may appear in training data. This
sample cannot establish a general solve rate. The earlier dotenv case remains
unresolved after additional schema and symbol trials.

Build the pytest image described above. With the live key and budget configured,
run the following in a fresh workspace. Append `--controls-only` to check the
buggy and reference revisions without inference.

```bash
python tools/frozen_coding_evaluation.py --cache ../frozen-cache --workspace ../frozen-src --output ../frozen-results
veritas agent verify ../frozen-results
```
