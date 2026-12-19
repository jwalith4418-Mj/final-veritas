"""Challenge saved patches with post-hoc matrices and a host-side output oracle.

No inference. These are extra checks on known tasks, not unseen-task solve rates.
Expected outputs never enter the candidate container. Exit zero alone cannot pass.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from coding_benchmark import CASES, prepare, write_json
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.runner import CheckRunner
from veritas.untrusted.coding.workspace import apply_candidate, file_hashes, git, snapshot


def score(record, expected):
    """Compare actual values outside the untrusted process; fail closed on missing output."""
    if (record["status"] != "PASS" or record.get("stdout_truncated")
            or record.get("stderr_truncated") or not record.get("source_unchanged")):
        return {"passed": False, "reason": "Execution or output integrity failure"}
    try:
        actual = json.loads(record["stdout"])
    except (ValueError, TypeError):
        return {"passed": False, "reason": "Missing or invalid JSON output"}
    if not isinstance(actual, list) or len(actual) != len(expected):
        return {"passed": False, "reason": "Result count or shape differs from frozen oracle"}
    # JSON canonicalization distinguishes bool from int (Python equality does not).
    mismatches = [i for i, (a, b) in enumerate(zip(actual, expected, strict=True))
                  if json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True)]
    return {"passed": not mismatches, "total_inputs": len(expected),
            "mismatch_count": len(mismatches), "first_mismatch_indices": mismatches[:8]}


def matrix(case_id):
    inputs, expected = [], []
    if case_id == "boltons-bits-450":
        for width in range(1, 10):
            for value in sorted({0, 1, (1 << width) - 1, (1 << width) // 3}):
                text = f"{value:0{width}b}"
                for index in range(-width - 2, width + 2):
                    inputs.append([text, index])
                    expected.append({"value": text[index] == "1"} if -width <= index < width
                                    else {"error": "IndexError"})
        setup = "from boltons.mathutils import Bits\ndef invoke(x): return Bits(x[0])[x[1]]\n"
    elif case_id == "dotenv-comment-600":
        for gap in ("", " ", "\t", " \t "):
            for text, value in (("plain", "plain"), ("'two words'", "two words"), ('"a#b"', "a#b"),
                                ("' # literal '", " # literal "), (" # note", ""),
                                ("#tag", "" if gap else "#tag"), ("a#b", "a#b")):
                for ending in ("", "\n", "\r\n"):
                    inputs.append("TOKEN=" + gap + text + ending)
                    expected.append({"value": [["TOKEN", value, False]]})
            for quote in ("'", '"'):
                inputs.append("TOKEN=" + gap + quote + "first\nsecond" + quote + "\nNEXT=ok\n")
                expected.append({"value": [["TOKEN", "first\nsecond", False], ["NEXT", "ok", False]]})
        setup = ("import io\nsys.path.insert(0,'src')\nfrom dotenv.parser import parse_stream\n"
                 "def invoke(x): return [[r.key,r.value,r.error] for r in parse_stream(io.StringIO(x))]\n")
    else:
        suffixes = {"decimal": ["kB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB", "RB", "QB"],
                    "binary": ["KiB", "MiB", "GiB", "TiB", "PiB", "EiB", "ZiB", "YiB", "RiB", "QiB"],
                    "gnu": list("KMGTPEZYRQ")}
        for mode, suffix in suffixes.items():
            base = 1000 if mode == "decimal" else 1024
            for power in range(2, 8):
                for delta in (1, base ** (power - 1) * .06, base ** (power - 1) * .6):
                    for sign in (-1, 1):
                        for precision in (0, 1, 3, 5):
                            value, fmt = sign * (base ** power - delta), f"%.{precision}f"
                            options = {"binary": mode == "binary", "gnu": mode == "gnu", "format": fmt}
                            # Independent exhaustive unit search, with no candidate code imported.
                            for exponent in range(1, len(suffix) + 1):
                                rendered = fmt % (value / base ** exponent)
                                if abs(float(rendered)) < base or exponent == len(suffix):
                                    expected.append({"value": rendered + ("" if mode == "gnu" else " ") + suffix[exponent - 1]})
                                    break
                            inputs.append([value, options])
        setup = ("import importlib,pathlib,types\np=types.ModuleType('humanize'); "
                 "p.__path__=[str(pathlib.Path('src/humanize').resolve())]; sys.modules['humanize']=p\n"
                 "f=importlib.import_module('humanize.filesize').naturalsize\ndef invoke(x): return f(x[0],**x[1])\n")
    code = ("import json,sys\n" + setup + "out=[]\nfor x in json.loads(sys.argv[1]):\n"
            "    try: out.append({'value':invoke(x)})\n"
            "    except Exception as error: out.append({'error':type(error).__name__})\n"
            "print(json.dumps(out,separators=(',',':')))\n")
    return inputs, expected, code


def score_batches(records, expected, size=64):
    if len(records) != (len(expected) + size - 1) // size:
        return {"passed": False, "reason": "Missing execution batches"}
    batches = [score(record, expected[i * size:(i + 1) * size]) for i, record in enumerate(records)]
    return {"passed": all(b["passed"] for b in batches), "total_inputs": len(expected), "batches": batches}


def challenge(evidence, cache, workspace, output):
    evidence, cache, workspace, output = (Path(p).resolve() for p in (evidence, cache, workspace, output))
    if output.exists() or workspace.exists():
        raise ValueError("Choose new challenge output and workspace directories")
    verify_manifest(evidence)
    cases = json.loads((CASES / "cases.json").read_text())
    runner = CheckRunner(image="veritas-evaluation-pytest:8.4.2")
    runner.preflight()
    output.mkdir(parents=True)
    workspace.mkdir(parents=True)
    matrices = {c["id"]: matrix(c["id"]) for c in cases}
    protocol = {"mode": "post-hoc-known-task-challenge-no-inference", "execution": runner.describe(), "batch_size": 64,
                "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "cases": {name: {"inputs": items[0], "expected": items[1], "probe": items[2]}
                          for name, items in matrices.items()},
                "limitation": "Authored after seeing selected successful patches. Not held-out model evaluation or new repository tasks."}
    # Freeze all inputs, oracles and probe code before running any candidate.
    write_json(output / "protocol.json", protocol)
    rows = []
    for case in cases:
        source, checkout, _, _ = prepare(case, cache, workspace)
        folder = evidence / (case["id"] + "-trial-1")
        verify_manifest(folder)
        report = json.loads((folder / "report.json").read_text())
        rejected_dotenv = case["id"] == "dotenv-comment-600" and report["attempts"][0]["status"] == "REJECTED"
        if report["status"] != "CHECKS_PASSED" and not rejected_dotenv:
            raise ValueError("Challenge requires a saved selected candidate")
        inputs, expected, code = matrices[case["id"]]
        checks = [{"name": "host-scored boundary matrix batch " + str(i // 64 + 1),
                   "argv": ["python", "-c", code, json.dumps(inputs[i:i + 64])], "timeout_seconds": 30}
                  for i in range(0, len(inputs), 64)]
        row = {"case_id": case["id"], "selected_run": folder.name, "input_count": len(inputs), "observations": {},
               "candidate_origin": "previously rejected attempt 1, reevaluated" if rejected_dotenv else "saved selected candidate"}
        with tempfile.TemporaryDirectory(prefix="veritas-challenge-") as temp:
            path = Path(temp)
            snapshot(source, path)
            if file_hashes(path) != report["source_files_sha256"]:
                raise ValueError("Source differs from saved run")
            for phase in ("baseline", "candidate", "upstream_reference"):
                if phase == "candidate":
                    number = 1 if rejected_dotenv else report["selected_attempt"]
                    patch = apply_candidate(path, report["task"], json.loads((folder / f"attempt-{number}/candidate.json").read_text()),
                                            allow_multiple=True if rejected_dotenv else report.get("candidate_policy") in {"multi-edit.v2", "symbol-edit.v3"},
                                            allow_symbols=report.get("candidate_policy") == "symbol-edit.v3")
                    if not rejected_dotenv and patch != (folder / "selected.patch").read_text():
                        raise ValueError("Saved patch differs from reconstruction")
                    row["patch_sha256"] = hashlib.sha256(patch.encode()).hexdigest()
                elif phase == "upstream_reference":
                    (path / case["editable_file"]).write_bytes(git(checkout, "show", case["reference_commit"] + ":" + case["editable_file"]))
                records = runner.run(path, checks)
                row["observations"][phase] = {"execution": records, "oracle_score": score_batches(records, expected)}
            guard = {"name": "zero-exit empty-output negative control", "argv": ["python", "-c", "import os; os._exit(0)"], "timeout_seconds": 10}
            record = runner.run(path, [guard])[0]
            row["empty_output_control"] = {"execution": record, "oracle_score": score(record, expected)}
        rows.append(row)
        print(case["id"], {k: v["oracle_score"]["passed"] for k, v in row["observations"].items()}, flush=True)
    result = {"schema": "veritas.coding-challenge.v1", "mode": protocol["mode"], "runs": rows,
              "all_controls_valid": all(not r["observations"]["baseline"]["oracle_score"]["passed"]
                                        and r["observations"]["upstream_reference"]["oracle_score"]["passed"]
                                        and not r["empty_output_control"]["oracle_score"]["passed"] for r in rows),
              "all_candidates_passed": all(r["observations"]["candidate"]["oracle_score"]["passed"] for r in rows),
              "limitation": protocol["limitation"]}
    write_json(output / "challenge.json", result)
    write_json(output / "manifest.json", {"algorithm": "sha256", "files": file_hashes(output)})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "cache", "workspace", "output"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    result = challenge(args.evidence, args.cache, args.workspace, args.output)
    raise SystemExit(0 if result["all_controls_valid"] and result["all_candidates_passed"] else 1)
