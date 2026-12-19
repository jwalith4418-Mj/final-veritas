"""Freeze new real-repository tasks, validate controls, then score untouched hold-out inputs.

The held-out oracle and inputs never enter the agent task, feedback, source mount,
or explanation. Every planned task remains in the denominator, including errors.
Public fixes can have appeared in training data; this is not an independent benchmark.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from coding_benchmark import CASES, prepare, write_json
from veritas.untrusted.coding.agent import PATCH_SYSTEM_SYMBOL, run_agent
from veritas.untrusted.coding.budget import budgeted_model
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.nebius import DEFAULT_MODEL
from veritas.untrusted.coding.runner import CheckRunner, all_pass
from veritas.untrusted.coding.workspace import apply_candidate, file_hashes, git, snapshot


def fixtures(case_id):
    """Return frozen visible and hold-out inputs with independent host-side oracles."""
    if case_id == "toolz-tail-zero-626":
        visible = [{"kind": k, "values": [1, 2, 3], "n": n} for k in ("list", "str", "generator") for n in (0, 2)]
        hidden = [{"kind": k, "values": list(range(length)), "n": n}
                  for k in ("list", "tuple", "str", "bytes", "range", "generator")
                  for length in (0, 1, 5, 8) for n in (0, 1, 3, 12)]
        def expected(x):
            values = [chr(65 + v) for v in x["values"]] if x["kind"] == "str" else x["values"]
            result = values[-x["n"]:] if x["n"] else []
            return {"values": result, "type": "tuple" if x["kind"] == "generator" else x["kind"],
                    "consumed": len(values) if x["kind"] == "generator" and x["n"] else 0}
        setup = '''from toolz import tail
def invoke(x):
    consumed=[0]
    def iterator():
        for value in x['values']:
            consumed[0]+=1
            yield value
    kind=x['kind']
    if kind=='generator': seq=iterator()
    elif kind=='str': seq=''.join(chr(65+v) for v in x['values'])
    elif kind=='range': seq=range(len(x['values']))
    elif kind=='bytes': seq=bytes(x['values'])
    elif kind=='tuple': seq=tuple(x['values'])
    else: seq=list(x['values'])
    result=tail(x['n'],seq)
    return {'values':list(result),'type':type(result).__name__,'consumed':consumed[0]}
'''
    elif case_id == "cachetools-negative-size":
        visible = [{"kind": "Cache", "ops": [["bad", -1], ["zero", 0], ["good", 3]]}]
        hidden = [{"kind": kind, "ops": [["first", 3], ["second", 2], [key, bad], ["zero", 0], ["later", 1]]}
                  for kind in ("Cache", "LRUCache", "LFUCache", "FIFOCache", "RRCache")
                  for key in ("first", "new") for bad in (-2, -9, -100)]
        def expected(x):
            values, errors = {}, []
            for key, value in x["ops"]:
                errors.append("ValueError" if value < 0 else None)
                if value >= 0:
                    values[key] = value
            return {"items": sorted([k, v] for k, v in values.items()), "currsize": sum(values.values()), "errors": errors}
        setup = '''sys.path.insert(0,'src')
import cachetools
def invoke(x):
    cache=getattr(cachetools,x['kind'])(100,getsizeof=lambda value:value)
    errors=[]
    for key,value in x['ops']:
        try:
            cache[key]=value
            errors.append(None)
        except Exception as error: errors.append(type(error).__name__)
    return {'items':sorted([key,cache[key]] for key in cache),'currsize':cache.currsize,'errors':errors}
'''
    else:
        visible = [{"capacity": 10, "ops": [["a", "aa"], ["b", "bb"], ["c", "ccc"], ["b", "bbbb"]]},
                   {"capacity": 7, "ops": [["a", "aa"], ["b", "bb"], ["c", "cc"], ["a", "aaaa"]]}]
        rng = random.Random(80413)
        hidden = [{"capacity": capacity, "ops": [[rng.choice("abcde"), "v" * rng.randrange(capacity + 3)] for _ in range(14)]}
                  for capacity in range(4, 16) for _ in range(3)]
        hidden.extend({"capacity": capacity, "ops": [["old", "x"], ["target", "y"], ["target", "z" * (capacity - 1)]]}
                      for capacity in range(4, 16))
        def expected(x):
            values, order, errors = {}, [], []
            for key, value in x["ops"]:
                if len(value) > x["capacity"]:
                    errors.append("ValueError")
                    continue
                errors.append(None)
                while sum(map(len, values.values())) - len(values.get(key, "")) + len(value) > x["capacity"]:
                    del values[order.pop(0)]
                values[key] = value
                if key in order:
                    order.remove(key)
                order.append(key)
            return {"items": sorted([k, v] for k, v in values.items()), "currsize": sum(map(len, values.values())), "errors": errors}
        setup = '''sys.path.insert(0,'src')
from cachetools import LRUCache
def invoke(x):
    cache=LRUCache(x['capacity'],getsizeof=len)
    errors=[]
    for key,value in x['ops']:
        try:
            cache[key]=value
            errors.append(None)
        except Exception as error: errors.append(type(error).__name__)
    return {'items':sorted([key,cache[key]] for key in cache),'currsize':cache.currsize,'errors':errors}
'''
    code = ("import json,sys\n" + setup + "\nout=[]\nfor x in json.loads(sys.argv[1]):\n"
            "    try: out.append({'value':invoke(x)})\n"
            "    except Exception as error: out.append({'error':type(error).__name__})\n"
            "print(json.dumps(out,separators=(',',':')))\n")
    def check(inputs):
        return {"name": "host-scored behavior", "argv": ["python", "-c", code, json.dumps(inputs)],
                "timeout_seconds": 30, "expected_json": [{"value": expected(x)} for x in inputs]}
    return {"visible": check(visible), "holdout": check(hidden), "visible_inputs": len(visible), "holdout_inputs": len(hidden)}


def evaluate(cache, workspace, output, *, controls_only=False, model_factory=budgeted_model,
             image="veritas-evaluation-pytest:8.4.2"):
    cache, workspace, output = (Path(p).resolve() for p in (cache, workspace, output))
    if (output / "manifest.json").exists():
        raise ValueError("Frozen evaluation already finalized; evidence cannot be overwritten")
    output.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    cases = json.loads((CASES / "frozen-cases.json").read_text())
    runner = CheckRunner(image=image)
    runner.preflight()
    matrices = {case["id"]: fixtures(case["id"]) for case in cases}
    runtime = Path(__file__).resolve().parents[1] / "src/veritas/untrusted/coding"
    protocol = {"schema": "veritas.frozen-coding-protocol.v1", "cases": cases, "matrices": matrices,
                "model": os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL),
                "max_tokens": int(os.environ.get("NEBIUS_MAX_TOKENS", "16384")), "max_attempts": 2,
                "thinking_requested": os.environ.get("NEBIUS_THINKING", "auto"),
                "output_format": os.environ.get("NEBIUS_OUTPUT_FORMAT", "json_schema"),
                "edit_style": os.environ.get("NEBIUS_EDIT_STYLE", "symbol"),
                "patch_system": PATCH_SYSTEM_SYMBOL, "execution": runner.describe(),
                "runtime_sha256": {n: hashlib.sha256((runtime / n).read_bytes()).hexdigest()
                                   for n in ("agent.py", "workspace.py", "nebius.py", "runner.py", "budget.py")},
                "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "limitations": ["Three deliberately selected Python issues; two tasks share cachetools.",
                    "New to this agent evaluation, not guaranteed absent from model training.",
                    "Toolz reference is an unmerged proposed fix; independent checks determine outcomes.",
                    "Hold-out inputs are frozen before inference, scored after selection, and never sent as repair feedback."]}
    path = output / "protocol.json"
    if path.exists():
        if json.loads(path.read_text()) != protocol:
            raise ValueError("Frozen protocol changed; refuse to resume or reinterpret results")
    else:
        write_json(path, protocol)
        write_json(output / "frozen-at.json", {"timestamp": datetime.now(timezone.utc).isoformat(),
                   "protocol_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        shutil.copyfile(Path(__file__), output / "frozen_harness.py")
        for name in protocol["runtime_sha256"]:
            target = output / "runtime" / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(runtime / name, target)
    sources, specs = {}, {}
    # Complete every control before the first model call for any case.
    for case in cases:
        checkout = cache / case["id"]
        if case.get("reference_ref"):
            if not checkout.exists():
                subprocess.run(["git", "clone", "--no-checkout", case["repository"], str(checkout)], check=True)
            subprocess.run(["git", "-C", str(checkout), "fetch", "origin", case["reference_ref"]], check=True, capture_output=True)
        source, upstream, _, omitted = prepare(case, cache, workspace)
        sources[case["id"]] = source
        spec = {"instruction": case["instruction"], "context_files": [case["editable_file"]],
                "editable_files": [case["editable_file"]], "max_attempts": 2,
                "checks": [matrices[case["id"]]["visible"], {"name": "Python syntax", "argv": ["python", "-c",
                    "import ast,pathlib;ast.parse(pathlib.Path(" + repr(case["editable_file"]) + ").read_text())"], "timeout_seconds": 15}]}
        specs[case["id"]] = spec
        control_path = output / (case["id"] + "-controls.json")
        if control_path.exists():
            if not json.loads(control_path.read_text())["valid"]:
                raise ValueError("Previous control failed; no inference allowed")
            continue
        with tempfile.TemporaryDirectory(prefix="veritas-frozen-controls-") as temp:
            current = Path(temp)
            snapshot(source, current)
            checks = [matrices[case["id"]]["visible"], matrices[case["id"]]["holdout"]]
            baseline = runner.run(current, checks)
            (current / case["editable_file"]).write_bytes(git(upstream, "show", case["reference_commit"] + ":" + case["editable_file"]))
            reference = runner.run(current, checks)
            guard = {**checks[1], "argv": ["python", "-c", "import os;os._exit(0)"]}
            empty = runner.run(current, [guard])
            valid = (all(c["status"] == "FAIL" and c["exit_code"] == 0 for c in baseline)
                     and all_pass(reference, checks) and empty[0]["status"] == "FAIL")
        write_json(control_path, {"valid": valid, "baseline": baseline, "upstream_reference": reference,
                                  "empty_output_negative_control": empty, "omitted_doc_links": omitted})
        if not valid:
            raise ValueError("Control failed for " + case["id"] + "; no model call made")
        print(case["id"] + ": controls valid", flush=True)
    if controls_only:
        return {"status": "CONTROLS_READY", "model_calls": 0, "planned_tasks": len(cases)}
    for name, value in (("NEBIUS_MODEL", protocol["model"]), ("NEBIUS_MAX_TOKENS", str(protocol["max_tokens"])),
                        ("NEBIUS_THINKING", protocol["thinking_requested"]), ("NEBIUS_OUTPUT_FORMAT", protocol["output_format"]),
                        ("NEBIUS_EDIT_STYLE", protocol["edit_style"])):
        os.environ[name] = value
    rows = []
    for case in cases:
        result_path = output / (case["id"] + "-result.json")
        if result_path.exists():
            rows.append(json.loads(result_path.read_text()))
            continue
        folder = output / (case["id"] + "-trial-1")
        result = {"case_id": case["id"], "solved": False, "heldout_inputs": matrices[case["id"]]["holdout_inputs"]}
        try:
            if folder.exists():
                verify_manifest(folder)
                report = json.loads((folder / "report.json").read_text())
            else:
                report = run_agent(sources[case["id"]], specs[case["id"]], folder, model_factory(), runner,
                                   on_event=lambda event: print(event, flush=True))
            result["visible_status"] = report["status"]
            if report["selected_attempt"] is not None:
                with tempfile.TemporaryDirectory(prefix="veritas-holdout-") as temp:
                    current = Path(temp)
                    snapshot(sources[case["id"]], current)
                    if file_hashes(current) != report["source_files_sha256"]:
                        raise ValueError("Hold-out reconstruction source differs")
                    number = report["selected_attempt"]
                    patch = apply_candidate(current, report["task"], json.loads((folder / f"attempt-{number}/candidate.json").read_text()),
                                            allow_multiple=True, allow_symbols=report["candidate_policy"] == "symbol-edit.v3")
                    if patch != (folder / "selected.patch").read_text():
                        raise ValueError("Hold-out reconstruction patch differs")
                    result["heldout_checks"] = runner.run(current, [matrices[case["id"]]["holdout"]])
                    result["solved"] = report["status"] == "CHECKS_PASSED" and result["heldout_checks"][0]["status"] == "PASS"
        except Exception as error:
            result["error"] = type(error).__name__ + ": " + str(error)
        write_json(result_path, result)
        rows.append(result)
        print(case["id"] + ": " + ("VISIBLE_AND_HOLDOUT_PASSED" if result["solved"] else "UNRESOLVED"), flush=True)
    summary = {"schema": "veritas.frozen-coding-evaluation.v1", "planned_tasks": len(cases), "results": rows,
               "solved": sum(row["solved"] for row in rows), "limitations": protocol["limitations"]}
    write_json(output / "evaluation.json", summary)
    write_json(output / "manifest.json", {"algorithm": "sha256", "files": file_hashes(output)})
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cache", "workspace", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--controls-only", action="store_true")
    args = parser.parse_args()
    result = evaluate(args.cache, args.workspace, args.output, controls_only=args.controls_only)
    print(json.dumps(result, indent=2))
