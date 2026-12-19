"""Prepare a disposable clean Git repository and run the LIVE Nemotron workflow.

No fixture mode: a missing API key fails visibly. Tests inject their own model.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from veritas.untrusted.coding.agent import run_agent
from veritas.untrusted.coding.budget import budgeted_model
from veritas.untrusted.coding.runner import CheckRunner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="new demo repository directory")
    parser.add_argument("--output", type=Path, required=True, help="new evidence directory outside demo repo")
    parser.add_argument("--backend", choices=["docker", "local"], default="docker")
    parser.add_argument("--allow-local-execution", action="store_true")
    args = parser.parse_args()
    model = budgeted_model()
    if args.workspace.exists():
        parser.error("--workspace must be a new directory")
    example = Path(__file__).resolve().parents[1] / "examples" / "coding"
    shutil.copytree(example, args.workspace)
    commands = [["init", "-q"], ["add", "cart.py", "tests", "task.json"],
                ["-c", "user.name=VERITAS Demo", "-c", "user.email=demo@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "Seed checkout percentage regression"]]
    for command in commands:
        subprocess.run(["git", "-C", str(args.workspace), *command], check=True)
    report = run_agent(
        args.workspace, json.loads((args.workspace / "task.json").read_text()), args.output, model,
        CheckRunner(backend=args.backend, allow_local=args.allow_local_execution),
        on_event=lambda event: print(event, flush=True),
    )
    print(report["status"])
    return 0 if report["status"] == "CHECKS_PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
