# VERITAS coding agent

The coding agent extends the established Python VERITAS project. NVIDIA Nemotron
on Nebius Token Factory generates source-code edits and explains check evidence.
The orchestrator applies those edits to fresh snapshots and runs the same
caller-defined verification commands on the baseline and each candidate.

## Run the live example

Requirements: Python 3.11+, Git, Docker with Linux containers, and a Nebius Token
Factory API key with inference credit. No NVIDIA GPU is needed on the laptop;
inference runs through Nebius. The demo repository contains deliberately seeded
checkout arithmetic failures and a regression suite using the Python standard
library, so its container needs no package downloads.

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
pip install -e ".[dev,api]"
# Enter the key privately. This does not print or persist it.
$tokenCredential = [pscredential]::new('token', (Read-Host 'Nebius API key' -AsSecureString))
$env:NEBIUS_API_KEY = $tokenCredential.GetNetworkCredential().Password
$env:NEBIUS_BUDGET_USD = '0.10'  # example cumulative limit
veritas agent status --probe
docker pull python:3.12-slim
python tools/coding_demo.py --workspace ../cart-demo --output ../cart-evidence
veritas agent verify ../cart-evidence
```

On Unix, use `source .venv/bin/activate` and set `NEBIUS_API_KEY` with your secret
manager or a private shell prompt. The `.env.example` is documentation; the
runtime reads environment variables and does not load files automatically.

The default model is `nvidia/nemotron-3-super-120b-a12b`, verified through Nebius
on 2026-10-27. Its NVIDIA weights release is linked below. Super uses NVIDIA's
recommended temperature 1.0 and top-p 0.95; receipts record the sampling settings.
The smaller `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B` remains selectable for lower
token costs. Neither hosted endpoint is permanently free: this demonstration
uses the account's existing free trial/promotional credits without a paid top-up. Set
`NEBIUS_MODEL` to another NVIDIA Nemotron ID from the live Nebius catalog when
needed. Regional Token Factory endpoints can be selected through
`NEBIUS_BASE_URL`; HTTPS Nebius Token Factory hosts are required. There is no
cross-vendor fallback. Model availability and credit eligibility depend on the
account; a configured key alone does not establish a successful live call.

## Start a task in the browser

Run `veritas agent serve --repo ../cart-demo` after the demo or register another
clean checkout. Open http://127.0.0.1:8766/ and select context and editable files.
Enter the issue and check commands, start the task and inspect the baseline,
candidate diffs and check logs. Jobs persist under `~/.veritas/jobs`. Cancelling
stops further work, though an in-flight provider call may finish first.

Live commands share a cumulative reservation limit in
`~/.veritas/coding-budget.sqlite3`. Set `NEBIUS_BUDGET_LEDGER` to share another
path. Each HTTP attempt reserves estimated input and maximum output costs at
catalog prices. Failed attempts retain their reservations. The ledger rejects a
different limit on restart. It cannot check your credit balance or guarantee the
provider invoice. Each manual GitHub Actions run uses a fresh runner and budget.

For Python, set `NEBIUS_EDIT_STYLE=symbol` to replace named declarations under
the `symbol-edit.v3` policy. Set `NEBIUS_OUTPUT_FORMAT=json_schema` for strict
provider output constraints. Local validation still applies in both modes.

## Use a repository

Create a JSON task outside a clean Git checkout, following
`examples/coding/task.json`. Commit a failing regression test first. Explicitly
select the files the model can read and the source files it may edit. Only
selected context and recorded check output are sent to Nebius. Do not select
private material that you do not want transmitted to that service. Hidden files
and key files are blocked from model context.

```bash
veritas agent run --repo /path/to/clean-repo --task task.json --output ../run-001
```

Checks are argv arrays supplied by the caller; the model cannot choose commands,
change tests, change timeouts, install dependencies, or edit arbitrary files.
The model is asked for minimal `old_lines` â†’ `new_lines` arrays, one source line
per string with exact indentation. This avoids encoding a multiline replacement
as nested escaped text. Joined original lines must match exactly once, so an
ambiguous or stale replacement is rejected. Exact `old_text` â†’ `new_text` edits
and whole-file `content` proposals remain supported for compatibility. All formats
apply only to existing, explicitly listed source files. The agent does not create
or delete files, change dependencies, support
submodules, or merge a patch automatically. Source files and total context are
bounded to keep requests finite. Candidate attempts are bounded to one through
five, default three.

Up to 30 replacements may target the same allowed file or different allowed
files. Every match is resolved against the original snapshot. Overlapping edits,
mixing whole-file content with replacements, or exceeding the combined 120 KB
file limit are rejected before any write. The report records `multi-edit.v2`;
replay retains the older single-edit policy for historical reports.

The response allowance defaults to 8,192 tokens. Set `NEBIUS_MAX_TOKENS=16384`
for tasks needing a larger reasoning/completion allowance; accepted values are
512 through 32,768. This is a hard per-call bound, not a dollar budget. A larger
allowance can cost more. A response ending with `length` remains a model error;
VERITAS never applies a truncated patch. Each receipt records the allowance.

## Review patches visually

```bash
veritas agent review ../run-001 --output ../review.html
```

Open `review.html` in a browser. The self-contained offline page includes candidate
diffs with line numbers, original baseline failures, candidate check logs, actual
Nemotron receipts, evidence explanations, and patch downloads. A directory with
multiple run subdirectories produces a run navigator. An evaluation directory
also includes its aggregate results and limitations.

The exporter verifies manifests and refuses modified evidence. It never embeds
provider credentials or calls inference; the page's content security policy
blocks network connections. Model strings are rendered as text. Review decisions
and notes stay in the browser's local storage and do not change check results.
Reviewing or downloading a patch does not apply it to the repository.

## Reproduce repository evaluations

See [Repository evaluation](CODING_EVALUATION.md) for pinned public bug cases,
baseline/reference controls, independent regression matrices, repeated trials,
observed failures and honest interpretation of this small development sample.

Prepare a custom Docker image containing the dependencies for other projects,
then pass `--image your-prepared-image`. The runner resolves the image to its
immutable image ID before checks and never pulls images implicitly. A run does
not install dependencies on the host or inside the container.

If all baseline checks pass, the agent returns `BASELINE_PASSED` without a patch.
This asks the caller to supply a regression that captures the desired behavior;
it does not claim that an unchecked feature was implemented. Launch errors and
baseline timeouts produce `BASELINE_ERROR`. Failed candidates trigger another
Nemotron request with the failed checks and previous candidate. Rejected edits
also produce bounded repair feedback.

## Architecture and trust

```mermaid
flowchart LR
  T[Caller task and immutable checks] --> S[Clean Git commit snapshot]
  S --> B[Baseline checks]
  B --> N[NVIDIA Nemotron on Nebius Token Factory]
  N --> P[Validate allowed source edits]
  P --> C[Fresh candidate snapshot]
  C --> D[Docker verification]
  D -->|Failure evidence, bounded retries| N
  D --> R[Observed results and selected patch]
  R --> E[Nemotron evidence explanation]
  E --> A[JSON, Markdown, logs, hashes]
```

The new modules live under `veritas.untrusted.coding`. Existing purity tests
enforce that the deterministic judgment plane cannot import them and that they
cannot import formal verdict types. A subprocess exiting zero is not promoted
to VERITAS assurance A0â€“A3. `CHECKS_PASSED` describes only the supplied commands
on the recorded source commit plus patch, in the recorded execution environment.
Model explanations cite check IDs and are explicitly labeled untrusted; their
schema and references are validated, but their prose is not a proof.

Docker runs with networking disabled, no provider credentials, a read-only root
filesystem and source mount, a temporary `/tmp`, an unprivileged user, dropped
capabilities, no new privileges, and CPU, memory, process-count and time limits.
The source mount prevents code from rewriting tests. Do not mount the Docker
socket, host home directory, or secrets into a custom image. Containers share a
host kernel; use a dedicated worker/VM for hostile multi-tenant workloads.

For a caller-trusted repository, an explicit alternative is:

```bash
veritas agent run --repo ../repo --task task.json --output ../run-001 --backend local --allow-local-execution
```

Local mode has **no security isolation**. Generated code runs with host user
permissions and host networking. Its clean environment omits provider keys, and
source hashes detect persistent modifications made by checks, but neither is a
security boundary. Use Docker for model-generated code. A temporary directory
by itself is not a sandbox.

## Evidence artifacts and exit codes

Each new output directory contains:

- `task.json`: caller instruction, selected files, commands and attempt limit.
- `attempt-N/candidate.json`: model's candidate and engineering rationale.
- `attempt-N/candidate.patch`: reviewable unified diff for an accepted edit set.
- `selected.patch`: created only when every configured check passes.
- `report.json`: baseline and candidate observations, stdout/stderr tails, exit
  codes, durations, source hashes, task hash, model-call receipts, and explanation.
- `report.md`: readable check table and limitations.
- `manifest.json`: SHA-256 of the delivered bytes; `veritas agent verify DIR`
  detects files that were altered, added or removed relative to that manifest.

The source checkout is never patched by the agent. After reviewing the evidence,
use `git apply --check selected.patch` and `git apply selected.patch` yourself.
The patch is relative to the recorded source commit. Evidence hashes are not
digital signatures: retain a trusted manifest copy for independent comparison.

Provider receipts include the endpoint, requested/served model ID, response and
request IDs when supplied, usage, duration, finish reason and request digest.
They omit the API key and private reasoning traces. HTTP errors, refused
redirects, malformed JSON and token truncation fail visibly. Rate-limit and
transient server errors retry at most twice; authentication errors do not retry.
No fabricated patch or mock provider is selected when live inference fails.

Run exit codes: `0` means a candidate's configured checks passed; `1` means the
run finished without that outcome; `2` means configuration or setup failed.
`status` and `verify` use zero for their own successful operation. A successful
status without `--probe` reports configuration only, with `live_verified: false`.

## Verification

```bash
python -m pytest tests/test_coding_agent.py tests/test_purity.py -q
python tools/check_coding_container.py
python -m pytest -q
```

The contract tests inject explicitly labeled model fixtures and execute real
local regression subprocesses. They cover failed candidates, feedback, repair,
test-edit rejection, invalid paths, immutable outputs, timeouts, source
mutation detection, malformed replies, truncation, bounded retries, credential
handling, evidence tampering, and a selected diff that `git apply` accepts.
The container smoke test separately checks Docker's read-only and secret-free
execution. Neither establishes that live model inference ran. Run the live demo
and retain its `mode: live` report and Nebius response metadata for that evidence.

Sources: [Nebius quickstart](https://docs.tokenfactory.nebius.com/quickstart),
[Nebius public catalog](https://tokenfactory.nebius.com/api/public/models_info),
[NVIDIA Super model release and recommended sampling](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8).


### Host-scored output checks

A check may include `expected_json`, a finite JSON value up to 30 KB. Its command
must write that exact JSON value to stdout. The runner parses and compares it on
the host after the candidate process exits; boolean and number values remain
distinct. A zero exit with missing, truncated, invalid, or different JSON is FAIL.
Timeout, execution errors, and source mutation remain failures independently.
The report records the assertion kind, result and expected-value digest.

```json
{"name":"boundary output","argv":["python","probe.py"],
 "timeout_seconds":30,"expected_json":[true,false]}
```

Keep the oracle in the caller's task specification, outside editable source.
Checks used for repair are development feedback. A truly held-out evaluator must
run after patch selection and must not send its results back for further repair.
Ordinary process-exit checks remain available; use independent output assertions
where code under test could suppress an in-process assertion or exit early.

### Patch-review workbench

`veritas agent review EVIDENCE --output NEW.html` exports an offline workbench
with file-level diffs, candidate switching, separate check logs and model receipts,
protocol-by-protocol evaluation, browser-local notes, review decisions and exact
patch download. It makes no provider calls and cannot apply a patch. Notes and
review decisions do not change recorded outcomes. On small screens a native run
selector replaces the run sidebar. No external fonts or frontend dependencies
are required.
