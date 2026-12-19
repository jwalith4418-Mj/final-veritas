"""CLI boundary for the untrusted coding workflow and recorded check evidence."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from .agent import run_agent
from .budget import BudgetLedger, budgeted_model
from .nebius import BASE_URL, DEFAULT_MODEL, ModelError
from .runner import CheckRunner
from .workspace import relative_path


def register(subparsers):
    parser = subparsers.add_parser("agent", help="Nemotron coding agent on Nebius Token Factory")
    commands = parser.add_subparsers(dest="agent_command", required=True)
    run = commands.add_parser("run", help="generate candidate patches and record verification evidence")
    run.add_argument("--repo", required=True, help="clean Git repository root")
    run.add_argument("--task", required=True, help="caller-defined JSON task and checks")
    run.add_argument("--output", required=True, help="new output directory outside the source repository")
    run.add_argument("--backend", choices=["docker", "local"], default="docker")
    run.add_argument("--image", default="python:3.12-slim", help="prepared Docker image; no implicit pulls")
    run.add_argument("--allow-local-execution", action="store_true", help="run trusted code on the host without isolation")
    run.add_argument("--budget-usd", help="cumulative conservative inference cap, persisted across runs")
    run.add_argument("--budget-ledger", help="persistent budget database; defaults to ~/.veritas/coding-budget.sqlite3")
    run.set_defaults(fn=command)
    status = commands.add_parser("status", help="show configuration; optionally probe live Nemotron inference")
    status.add_argument("--probe", action="store_true")
    status.add_argument("--budget-usd")
    status.add_argument("--budget-ledger")
    status.set_defaults(fn=command)
    verify = commands.add_parser("verify", help="check artifact bytes against a saved SHA-256 manifest")
    verify.add_argument("directory")
    verify.set_defaults(fn=command)
    review = commands.add_parser("review", help="export an offline interactive patch-review page")
    review.add_argument("directory", help="one run or a directory containing coding runs")
    review.add_argument("--output", required=True, help="new HTML file outside the evidence directory")
    review.set_defaults(fn=command)
    serve = commands.add_parser("serve", help="local browser task submission, progress and patch review")
    serve.add_argument("--repo", action="append", required=True, help="register a clean repository root; repeat for more")
    serve.add_argument("--state", default=str(Path.home() / ".veritas/jobs"), help="persistent state outside repositories")
    serve.add_argument("--image", default="python:3.12-slim")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--budget-usd")
    serve.add_argument("--budget-ledger")
    serve.add_argument("--evidence", help="optional saved evaluation directory for the history viewer")
    serve.set_defaults(fn=command)


def command(args):
    try:
        if args.agent_command == "review":
            from .review import export_review
            print(export_review(args.directory, args.output))
            return 0
        if args.agent_command == "status":
            result = {
                "provider": "Nebius Token Factory", "model": os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL),
                "endpoint": os.environ.get("NEBIUS_BASE_URL", BASE_URL),
                "key_configured": bool(os.environ.get("NEBIUS_API_KEY")), "live_verified": False,
            }
            if args.probe:
                model = budgeted_model(limit_usd=args.budget_usd, ledger_path=args.budget_ledger)
                reply = model.complete("Return exactly a JSON object with status set to ready.", {})
                result["live_verified"] = reply == {"status": "ready"}
                result["receipt"] = model.receipts[-1]
            print(json.dumps(result, indent=2))
            return 0 if not args.probe or result["live_verified"] else 1
        if args.agent_command == "verify":
            verify_manifest(Path(args.directory))
            print("Artifact hashes match manifest.json. This is an integrity check, not a signature.")
            return 0
        if args.agent_command == "serve":
            from .service import JobService, make_server
            limit = args.budget_usd or os.environ.get("NEBIUS_BUDGET_USD")
            if limit is None:
                raise ModelError("Set NEBIUS_BUDGET_USD or --budget-usd before starting a live worker")
            ledger_path = args.budget_ledger or os.environ.get("NEBIUS_BUDGET_LEDGER") or Path.home() / ".veritas/coding-budget.sqlite3"
            ledger = BudgetLedger(ledger_path, limit)
            CheckRunner(image=args.image).preflight()
            service = JobService(args.state, args.repo, image=args.image, evidence=args.evidence,
                                 model_id=os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL),
                                 model_factory=lambda: budgeted_model(limit_usd=limit, ledger_path=ledger_path),
                                 budget_summary=ledger.summary)
            server = make_server(service, port=args.port)
            service.start()
            print(f"Coding workspace: http://127.0.0.1:{server.server_port}/", flush=True)
            print("Loopback only. Provider key stays on the server. Ctrl+C stops the worker.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
                service.close()
            return 0
        spec = json.loads(Path(args.task).read_text(encoding="utf-8"))
        model = budgeted_model(limit_usd=args.budget_usd, ledger_path=args.budget_ledger)
        runner = CheckRunner(backend=args.backend, image=args.image, allow_local=args.allow_local_execution)
        report = run_agent(args.repo, spec, args.output, model, runner,
                           on_event=lambda event: print(event, flush=True))
        print(f"{report['status']}: {Path(args.output).resolve() / 'report.md'}")
        return 0 if report["status"] == "CHECKS_PASSED" else 1
    except (ModelError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"veritas agent: {error}", file=sys.stderr)
        return 2


def verify_manifest(directory):
    directory = directory.resolve()
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("algorithm") != "sha256" or not isinstance(manifest.get("files"), dict):
        raise ValueError("Invalid SHA-256 manifest")
    expected = manifest["files"]
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*")
              if p.is_file() and p.relative_to(directory).as_posix() != "manifest.json"}
    if set(expected) != actual:
        raise ValueError("Evidence files were added or removed")
    for name, sha in expected.items():
        path = directory / relative_path(name)
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != directory):
            raise ValueError("Evidence cannot contain symlinks")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("Evidence hash mismatch: " + name)
