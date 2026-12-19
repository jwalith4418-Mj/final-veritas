"""Reproduce pinned public bugs and evaluate real Nemotron calls in Docker.

Run from the repository root. No reference patch or test source is sent as model
context. These selected historical tasks are a small development benchmark, not
a held-out measure of general coding ability. Output directories are immutable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from veritas.untrusted.coding.agent import PATCH_SYSTEM, PATCH_SYSTEM_SYMBOL, run_agent
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.nebius import DEFAULT_MODEL
from veritas.untrusted.coding.budget import budgeted_model
from veritas.untrusted.coding.runner import CheckRunner, all_pass
from veritas.untrusted.coding.workspace import file_hashes, git, snapshot

CASES = Path(__file__).resolve().parents[1] / "examples/evaluation"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def prepare(case, cache, workspace):
    """Keep the upstream checkout pristine; commit only our frozen regression."""
    checkout = cache / case["id"]
    if not checkout.exists():
        subprocess.run(["git", "clone", "--no-checkout", case["repository"], str(checkout)], check=True)
    if git(checkout, "remote", "get-url", "origin").decode().strip() != case["repository"]:
        raise ValueError("Cache remote does not match pinned repository")
    git(checkout, "cat-file", "-e", case["base_commit"] + "^{commit}")
    git(checkout, "cat-file", "-e", case["reference_commit"] + "^{commit}")
    # New isolated worktree; never reset a user checkout or delete an old run.
    source = workspace / case["id"]
    regression = (CASES / case["regression"]).read_bytes()
    if not source.exists():
        subprocess.run(["git", "-C", str(checkout), "worktree", "add", "--detach", str(source), case["base_commit"]],
                       check=True, capture_output=True)
        (source / "_veritas_regression.py").write_bytes(regression)
    elif (git(source, "status", "--porcelain")
          or (source / "_veritas_regression.py").read_bytes() != regression):
        raise ValueError("Existing benchmark source is dirty or has different regression checks")
    git(source, "merge-base", "--is-ancestor", case["base_commit"], "HEAD")
    # The executor deliberately rejects symlinks. Omit only documentation links
    # from this evaluation snapshot, recording that difference from upstream.
    omitted = [line.split("\t", 1)[1] for line in
               git(checkout, "ls-tree", "-r", case["base_commit"]).decode().splitlines()
               if line.startswith("120000 ")]
    if any(not name.startswith("docs/") for name in omitted):
        raise ValueError("Non-documentation links are unsupported by this benchmark")
    tracked = set(git(source, "ls-files").decode().splitlines())
    for name in omitted:
        if name in tracked:
            git(source, "rm", "--", name)
    env = {**os.environ, "GIT_AUTHOR_DATE": "2026-10-27T00:00:00Z", "GIT_COMMITTER_DATE": "2026-10-27T00:00:00Z"}
    subprocess.run(["git", "-C", str(source), "add", "_veritas_regression.py"], check=True)
    if git(source, "status", "--porcelain"):
        subprocess.run(["git", "-C", str(source), "-c", "user.name=VERITAS Evaluation",
                        "-c", "user.email=evaluation@example.invalid", "-c", "commit.gpgsign=false",
                        "commit", "-qm", "Freeze independent regression and omit documentation links"], check=True, env=env)
    return source, checkout, hashlib.sha256(regression).hexdigest(), omitted


def task(case, *, extended=False):
    result = {"instruction": case["instruction"], "context_files": [case["editable_file"]],
            "editable_files": [case["editable_file"]], "max_attempts": 2,
            "checks": [{"name": "independent behavioral regression",
                        "argv": ["python", "_veritas_regression.py"], "timeout_seconds": 30},
                       {"name": "source syntax", "argv": ["python", "-c",
                        "import ast,pathlib; ast.parse(pathlib.Path(" + repr(case["editable_file"]) + ").read_text())"],
                        "timeout_seconds": 15}]}
    if extended:
        result["checks"].extend(case.get("extended_checks", []))
    return result


def validate_reference(source, checkout, case, spec, runner):
    with tempfile.TemporaryDirectory(prefix="veritas-reference-") as temp:
        root = Path(temp)
        snapshot(source, root)
        baseline = runner.run(root, spec["checks"])
        # The fixed source is used only by this harness sanity check.
        (root / case["editable_file"]).write_bytes(git(checkout, "show", case["reference_commit"] + ":" + case["editable_file"]))
        reference = runner.run(root, spec["checks"])
    valid = (baseline[0]["status"] == "FAIL" and baseline[1]["status"] == "PASS"
             and "AssertionError" in baseline[0]["stderr"] and all_pass(reference, spec["checks"]))
    return {"valid": valid, "baseline": baseline, "upstream_reference": reference}


def summarize(rows):
    successes = sum(r["status"] == "CHECKS_PASSED" for r in rows)
    n = len(rows)
    # Descriptive interval only; repeated selected tasks are not independent.
    p, z = successes / n if n else 0, 1.96
    den = 1 + z * z / n if n else 1
    center = (p + z * z / (2 * n)) / den if n else 0
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den if n else 0
    return {"schema": "veritas.coding-evaluation.v1", "runs": rows, "successful_runs": successes,
            "total_runs": n, "observed_success_rate": successes / n if n else None,
            "descriptive_wilson_95": [max(0, center - half), min(1, center + half)] if n else None,
            "limitations": ["Selected historical Python bugs; not a held-out benchmark.",
                            "Attempt limits are recorded per run/protocol; retries of a task are correlated.",
                            "Public upstream fixes may have appeared in model training data.",
                            "Checks cover our regression matrices, not complete upstream test suites.",
                            "Results do not establish solve rate on unfamiliar repositories."]}


def evaluate(cache, workspace, output, *, repeats=2, model_factory=budgeted_model, image="python:3.12-slim", resume=False, only=None, extended=False, max_attempts=2):
    output, workspace, cache = (Path(p).resolve() for p in (output, workspace, cache))
    if not resume and (output.exists() or workspace.exists()):
        raise ValueError("Use new output and workspace directories to preserve previous evidence")
    if repeats not in (1, 2, 3):
        raise ValueError("repeats must be 1, 2 or 3")
    if type(max_attempts) is not int or not 1 <= max_attempts <= 5:
        raise ValueError("max_attempts must be 1 to 5")
    runner = CheckRunner(image=image)
    runner.preflight()
    output.mkdir(parents=True, exist_ok=resume)
    workspace.mkdir(parents=True, exist_ok=resume)
    cache.mkdir(parents=True, exist_ok=True)
    cases = json.loads((CASES / "cases.json").read_text())
    if only:
        if not set(only) <= {c["id"] for c in cases}:
            raise ValueError("Unknown evaluation case")
        cases = [c for c in cases if c["id"] in only]
    protocol = {"cases": cases, "repeats": repeats, "max_attempts": max_attempts, "extended_checks": extended,
                "execution": runner.describe(), "regression_hashes": file_hashes(CASES),
                "model_settings": {"model": os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL),
                                   "max_tokens": int(os.environ.get("NEBIUS_MAX_TOKENS", "8192")),
                                   "thinking_requested": os.environ.get("NEBIUS_THINKING", "auto"),
                                   "output_format_requested": os.environ.get("NEBIUS_OUTPUT_FORMAT", "json_object"),
                                   "edit_style": os.environ.get("NEBIUS_EDIT_STYLE", "lines")},
                "patch_system": PATCH_SYSTEM_SYMBOL if os.environ.get("NEBIUS_EDIT_STYLE") == "symbol" else PATCH_SYSTEM,
                "source_format": "source-text-v1",
                "runtime_files_sha256": {name: hashlib.sha256((Path(__file__).resolve().parents[1] /
                    "src/veritas/untrusted/coding" / name).read_bytes()).hexdigest()
                    for name in ("agent.py", "nebius.py", "workspace.py", "runner.py")},
                "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if (output / "protocol.json").exists():
        if json.loads((output / "protocol.json").read_text()) != protocol:
            raise ValueError("Resume requires the original protocol, image and regression hashes")
        if (output / "manifest.json").exists():
            raise ValueError("Evaluation is already finalized; choose a new output directory")
    else:
        write_json(output / "protocol.json", protocol)
    rows = []
    for case in cases:
        source, checkout, sha, omitted = prepare(case, cache, workspace)
        spec = task(case, extended=extended)
        spec["max_attempts"] = max_attempts
        control = validate_reference(source, checkout, case, spec, runner)
        control_path = output / (case["id"] + "-control.json")
        if not control_path.exists():
            write_json(control_path, {**case, "regression_sha256": sha, "omitted_documentation_links": omitted, **control})
        if not control["valid"]:
            raise ValueError("Harness control failed for " + case["id"] + "; no model call made")
        for trial in range(1, repeats + 1):
            run_id = f"{case['id']}-trial-{trial}"
            print(run_id, flush=True)
            if (output / run_id).exists():
                verify_manifest(output / run_id)
                report = json.loads((output / run_id / "report.json").read_text())
                if report["source_commit"] != git(source, "rev-parse", "HEAD").decode().strip() or report["task"] != spec:
                    raise ValueError("Existing run does not match this source and task")
            else:
                report = run_agent(source, spec, output / run_id, model_factory(), runner,
                                   on_event=lambda event: print(event, flush=True))
            verify_manifest(output / run_id)
            usage = [r.get("usage", {}) for r in report["model_calls"]]
            from datetime import datetime
            rows.append({"id": run_id, "case_id": case["id"], "trial": trial, "issue_url": case["issue_url"],
                         "base_commit": case["base_commit"], "source_commit": report["source_commit"],
                         "regression_sha256": sha, "mode": report["mode"], "status": report["status"],
                         "attempts": len(report["attempts"]), "selected_attempt": report["selected_attempt"],
                         "duration_seconds": round((datetime.fromisoformat(report["finished_at"]) -
                                                    datetime.fromisoformat(report["started_at"])).total_seconds(), 3),
                         "prompt_tokens": sum(u.get("prompt_tokens", 0) for u in usage),
                         "completion_tokens": sum(u.get("completion_tokens", 0) for u in usage)})
            write_json(output / "evaluation.json", summarize(rows))
    write_json(output / "manifest.json", {"algorithm": "sha256", "files": file_hashes(output)})
    return summarize(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--repeats", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--image", default="python:3.12-slim")
    parser.add_argument("--resume", action="store_true", help="resume the identical protocol without replacing completed runs")
    parser.add_argument("--case", action="append", dest="only", help="evaluate only this case ID; repeat for more than one")
    parser.add_argument("--extended-checks", action="store_true", help="include case-specific upstream checks; requires the prepared pytest image")
    parser.add_argument("--max-attempts", type=int, default=2, choices=range(1, 6))
    args = parser.parse_args()
    try:
        result = evaluate(args.cache, args.workspace, args.output, repeats=args.repeats, image=args.image,
                          resume=args.resume, only=args.only, extended=args.extended_checks, max_attempts=args.max_attempts)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
