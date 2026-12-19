"""Render untrusted coding evidence as an offline patch-review page.

The page never executes patches, calls a provider, or changes source. Review
decisions remain in this browser's local storage and are not verification facts.
"""
from __future__ import annotations

import json
from pathlib import Path

from .cli import verify_manifest


def collect_runs(directory):
    root = Path(directory).resolve()
    if not root.is_dir():
        raise ValueError("Evidence directory does not exist")
    candidates = sorted(root.glob("report.json")) + sorted(root.glob("*/report.json"))
    runs = []
    for report_path in candidates:
        folder = report_path.parent
        if folder.is_symlink() or report_path.is_symlink():
            raise ValueError("Review evidence cannot contain links")
        verify_manifest(folder)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("schema") != "veritas.coding-run.v1":
            raise ValueError("Unsupported coding report: " + folder.name)
        patches = {}
        for attempt in report.get("attempts", []):
            number = attempt.get("number")
            if type(number) is not int or not 1 <= number <= 5:
                raise ValueError("Invalid attempt number")
            patch = folder / f"attempt-{number}/candidate.patch"
            if patch.is_file():
                patches[str(number)] = patch.read_text(encoding="utf-8")
        runs.append({"id": folder.name, "report": report, "patches": patches})
    if not runs:
        raise ValueError("No coding run reports found in this directory or its children")
    runs.sort(key=lambda run: run["report"].get("started_at", ""), reverse=True)
    evaluation_path = root / "evaluation.json"
    evaluation = None
    if evaluation_path.exists():
        verify_manifest(root)
        evaluation = json.loads(evaluation_path.read_text(encoding="utf-8"))
    return {"runs": runs, "evaluation": evaluation}


def export_review(directory, destination):
    root, target = Path(directory).resolve(), Path(destination).resolve()
    # Keep the exporter from invalidating the evidence it has just checked.
    if target == root or root in target.parents:
        raise ValueError("Review HTML must be outside the evidence directory")
    if target.exists():
        raise ValueError("Review output already exists; choose a new file")
    data = collect_runs(root)
    payload = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c").replace(
        ">", "\\u003e").replace("&", "\\u0026")
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(template.replace("__VERITAS_DATA__", payload), encoding="utf-8", newline="\n")
    return target
