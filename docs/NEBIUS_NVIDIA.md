# Nebius Ã— NVIDIA: Coding and Agentic Engineering

## What changed for this project

VERITAS now has a coding workflow, `veritas agent run`. The existing requirement
verification engine remains available. The new code generates patches, tests
them against the original failing baseline, rejects unauthorized edits, retries
failures, and exports reviewable evidence. It runs NVIDIA Nemotron through
Nebius Token Factory at runtime for candidate generation, repair and evidence
explanation. An API key and a successful live run are required to demonstrate
those sponsor integrations; configuration and fixture tests alone are insufficient.

The saved verification bundle now includes a real successful Nemotron run on
Token Factory with checks executed in Docker. The initial live run exhausted
its bounded attempts because whole-file proposals introduced Python quoting
errors. That failure informed the exact-text edit protocol. The subsequent
live run generated a minimal patch and passed the unchanged regression suite.
Both the failed and successful live evidence are retained separately, along
with model receipts. These results demonstrate the supplied checkout example;
they do not establish success on arbitrary repositories.

The initial Nano evaluation used three pinned historical bugs in boltons, python-dotenv
and humanize, with independent baseline/reference controls and ten recorded live
runs across three development protocols. Only boltons was solved: 2/6 initial
runs passed, 1/3 runs with line arrays and a larger allowance passed, and a final
source-text trial failed (0/1). All outcomes are retained. Increased allowance and
encoding changes did not demonstrate improved task success. The expanded
evaluation is stronger evidence of the remaining reliability gap, not evidence
that the gap has been solved.

A subsequent free-credit evaluation used Nemotron Super and solved both boltons
and humanize (2/3 cases), with 82 additional upstream module tests passing. It
also exposed an orchestrator restriction on multiple edits to one file, which
has been corrected with atomic, non-overlapping replacements and versioned replay.
Follow-ups with 50 upstream parser tests still failed to solve dotenv; all model
failures and the cap-triggered missing explanation are retained. The final review
contains all 18 development runs. These results improve demonstrated coverage to
two distinct real bugs, while leaving broader reliability and dotenv unresolved.

Only existing free trial/promotional credits were used after verifying $0.97 of
free trial credit. The private cumulative reservation cap is $0.25; no payment
or paid top-up was made. The offline reviewer and saved-candidate replay need no
paid inference API.

Use the offline patch-review page and [coding demo](CODING_DEMO.md) to inspect
actual diffs, baseline/candidate logs, failure reasons and model receipts. The
[evaluation guide](CODING_EVALUATION.md) includes pinned provenance and a replay
tool that reproduces saved candidate check results without inference charges.

## Demonstration sequence

1. Show `veritas agent status --probe`: the Nebius endpoint, Nemotron model ID,
   successful live reply, response metadata and usage. Keep the key off screen.
2. Run `tools/coding_demo.py` with a new workspace and evidence directory.
   The starting checkout has an incorrect percentage denominator. The baseline
   regression suite fails while the syntax check passes.
3. Show the generated candidate diff and check logs. If the first proposal fails,
   show how the failed checks enter the next model request. A real model may
   repair this small example on its first attempt; do not fabricate a failed
   model attempt for a demo narrative.
4. Inspect the selected patch and `report.json`. Explain the distinction between
   the model's rationale and observed execution. Passing checks are limited to
   their coverage and environment.
5. Run `veritas agent verify DIR`. Show that changing an evidence file causes a
   mismatch, then restore it from a trusted copy if needed.

For a deterministic view of a failed-first-then-repaired loop without API access,
run the contract test
`test_real_checks_fail_then_repair_with_feedback`. Label that as fixture testing;
it demonstrates the orchestrator, not Nemotron's repair ability.

## Evidence to retain before submission

- A real live report with `mode: live`, the Nebius endpoint, Nemotron served
  model, response/request identifiers when supplied, and token usage.
- Baseline failure and candidate success from identical caller-defined checks.
- The selected diff and source commit, with untouched verification files.
- Local test results and a successful container isolation check.
- Setup instructions, limitations and a genuine recording of the live workflow.

The existing project predates this extension. Describe the previous VERITAS
engine and the new Nebius/Nemotron coding work accurately in any submission.
This document maps the implementation to the user's target track; it does not
claim independent verification of all current hackathon eligibility rules.


Optional reasoning request: `NEBIUS_THINKING=auto|on|off`. Auto omits the extra
field; on/off sends `chat_template_kwargs.enable_thinking`. Off requests greedy
decoding (`temperature=0`). The NVIDIA Nano model card documents this control:
https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8
Provider support varies. Receipts say `thinking_requested`, not thinking observed.
The two recorded thinking-off Nano trials returned short completions but failed
the dotenv task; this setting is not evidence of better coding reliability.
