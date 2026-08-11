#!/usr/bin/env python3
"""Rewrite every self-describing number in the prose from measurement.

    python tools/sync_self_description.py           # rewrite in place
    python tools/sync_self_description.py --check   # CI mode: exit 1 if stale

Why this exists rather than "just remember to update the docs": the honesty gate
(`tests/test_self_description_is_honest.py`) fails the build whenever a
human-facing surface quotes a test or theorem count the repository has not
measured. A gate that is expensive to satisfy is a gate somebody eventually
switches off, and a switched-off gate protects nothing — which is the same
argument `untrusted/narrate.py` makes about firewalls that fire on ordinary prose.

So satisfying it costs one command. Adding a test now updates five documents
automatically, and the number in the shop window is a measurement by
construction rather than by diligence.

Source of truth: `web/data.json`, written by `tools/export_web_data.py`, which
refuses to publish a count it could not confirm. Run that first.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SURFACES = (
    "README.md",
    "MODELS.md",
    "docs/JUDGES.md",
    "docs/DEMO_SCRIPT.md",
    "web/index.html",
)


def _truth() -> dict:
    meta = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["meta"]
    return {"tests": int(meta["collected_tests"]), "theorems": int(meta["theorems"])}


def _rewrite(text: str, truth: dict) -> tuple[str, int]:
    n = 0

    def tests(m: re.Match) -> str:
        nonlocal n
        if int(m.group(1).replace(",", "")) != truth["tests"]:
            n += 1
        return f"{truth['tests']}{m.group(2)}"

    def skipped(m: re.Match) -> str:
        nonlocal n
        if m.group(1) != "0":
            n += 1
        return f"0{m.group(2)}"

    def theorems(m: re.Match) -> str:
        nonlocal n
        if int(m.group(1)) != truth["theorems"]:
            n += 1
        return f"{truth['theorems']}{m.group(2)}"

    text = re.sub(r"(\d[\d,]*)(\s+(?:tests?|passed)\b)", tests, text)
    text = re.sub(r"(\d[\d,]*)(\s+skipped\b)", skipped, text)
    text = re.sub(r"(\d+)(\s+(?:machine-checked\s+)?theorems?\b)", theorems, text)
    return text, n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="do not write; exit 1 if any surface is stale")
    args = ap.parse_args(argv)

    truth = _truth()
    stale: list[str] = []
    for rel in SURFACES:
        p = ROOT / rel
        original = p.read_text(encoding="utf-8")
        updated, changed = _rewrite(original, truth)
        if changed:
            stale.append(f"{rel} ({changed} stale number(s))")
            if not args.check:
                p.write_text(updated, encoding="utf-8")

    if not stale:
        print(f"self-description is current: {truth['tests']} tests, {truth['theorems']} theorems")
        return 0
    verb = "stale" if args.check else "updated"
    print(f"{verb}: " + "; ".join(stale), file=sys.stderr if args.check else sys.stdout)
    if args.check:
        print("run `python tools/sync_self_description.py` to fix", file=sys.stderr)
    return 1 if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
