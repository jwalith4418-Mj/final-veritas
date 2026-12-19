"""Replay saved patches and frozen checks in Docker, without inference or a key."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile

from coding_benchmark import CASES, prepare, write_json
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.runner import CheckRunner
from veritas.untrusted.coding.workspace import apply_candidate, file_hashes, snapshot


def replay(evidence, cache, workspace, output, image=None):
    evidence, cache, workspace, output = (Path(p).resolve() for p in (evidence, cache, workspace, output))
    if output.exists() or workspace.exists():
        raise ValueError("Replay output and workspace must be new")
    verify_manifest(evidence)
    cases = {c["id"]: c for c in json.loads((CASES / "cases.json").read_text())}
    evaluation = json.loads((evidence / "evaluation.json").read_text())
    output.mkdir(parents=True)
    workspace.mkdir(parents=True)
    cache.mkdir(parents=True, exist_ok=True)
    prepared, rows, runners = {}, [], {}
    for row in evaluation["runs"]:
        case = cases[row["case_id"]]
        if case["id"] not in prepared:
            prepared[case["id"]] = prepare(case, cache, workspace)[0]
        folder = evidence / row["id"]
        verify_manifest(folder)
        report = json.loads((folder / "report.json").read_text())
        image_id = report["execution"]["image_id"]
        if (report["execution"]["backend"] != "docker" or not isinstance(image_id, str)
                or not image_id.startswith("sha256:") or len(image_id) != 71
                or any(c not in "0123456789abcdef" for c in image_id[7:])):
            raise ValueError("Replay requires a recorded immutable Docker image ID")
        if image_id not in runners:
            runners[image_id] = CheckRunner(image=image or image_id)
            runners[image_id].preflight()
        runner = runners[image_id]
        spec = report["task"]
        result = {"id": row["id"], "recorded_status": report["status"], "observations": [],
                  "candidate_policy": report.get("candidate_policy", "single-edit.v1"), "execution": runner.describe()}
        with tempfile.TemporaryDirectory(prefix="veritas-replay-") as temp:
            base = Path(temp) / "baseline"
            base.mkdir()
            snapshot(prepared[case["id"]], base)
            if file_hashes(base) != report["source_files_sha256"]:
                raise ValueError("Replay source files differ from recorded snapshot: " + row["id"])
            if runner.image_id != report["execution"]["image_id"]:
                raise ValueError("Replay image ID differs from recorded execution")
            baseline = runner.run(base, spec["checks"])
            result["baseline"] = baseline
            matched = [c["status"] for c in baseline] == [c["status"] for c in report["baseline"]]
            for attempt in report["attempts"]:
                candidate_path = folder / f"attempt-{attempt['number']}/candidate.json"
                if not candidate_path.exists():
                    result["observations"].append({"number": attempt["number"], "status": "NO_CANDIDATE",
                                                   "note": "Recorded provider failure; no model rerun."})
                    continue
                current = Path(temp) / f"candidate-{attempt['number']}"
                shutil.copytree(base, current)
                try:
                    patch = apply_candidate(current, spec, json.loads(candidate_path.read_text()),
                                            allow_multiple=report.get("candidate_policy") in {"multi-edit.v2", "symbol-edit.v3"},
                                            allow_symbols=report.get("candidate_policy") == "symbol-edit.v3")
                except ValueError as error:
                    result["observations"].append({"number": attempt["number"], "status": "REJECTED", "reason": str(error)})
                    matched = matched and attempt["status"] == "REJECTED"
                    continue
                expected = (folder / f"attempt-{attempt['number']}/candidate.patch").read_text()
                if patch != expected or file_hashes(current) != attempt["candidate_files_sha256"]:
                    raise ValueError("Reconstructed patch or candidate snapshot differs from recorded evidence")
                checks = runner.run(current, spec["checks"])
                result["observations"].append({"number": attempt["number"], "checks": checks})
                matched = matched and [c["status"] for c in checks] == [c["status"] for c in attempt["checks"]]
        result["matched_recorded_observations"] = matched
        rows.append(result)
        print(row["id"] + ": " + ("MATCH" if matched else "MISMATCH"), flush=True)
    result = {"mode": "replay-no-inference", "executions": [r.describe() for r in runners.values()], "runs": rows,
              "all_matched": all(r["matched_recorded_observations"] for r in rows),
              "limitation": "Replays saved candidates and process observations; does not reproduce stochastic model generation."}
    write_json(output / "replay.json", result)
    write_json(output / "manifest.json", {"algorithm": "sha256", "files": file_hashes(output)})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "cache", "workspace", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--image", help="override image reference; must still resolve to every recorded image ID")
    args = parser.parse_args()
    result = replay(args.evidence, args.cache, args.workspace, args.output, args.image)
    raise SystemExit(0 if result["all_matched"] else 1)
