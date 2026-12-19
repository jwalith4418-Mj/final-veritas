"""Local, untrusted coding-job boundary. Never expose this worker on a public host.

The browser receives neither provider keys nor filesystem authority beyond the
repositories explicitly registered by the server operator. Jobs run serially.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from urllib.parse import urlsplit
import uuid

from .agent import run_agent
from .budget import budgeted_model
from .cli import verify_manifest
from .nebius import DEFAULT_MODEL
from .review import export_review
from .runner import CheckRunner, RunCancelled
from .workspace import git, relative_path, task_spec

ACTIVE = {"queued", "running", "cancel_requested"}


class JobService:
    def __init__(self, state, repositories, *, model_factory=budgeted_model, image="python:3.12-slim",
                 budget_summary=lambda: {}, runner_factory=None, execution_mode="live", model_id=DEFAULT_MODEL,
                 evidence=None):
        self.state = Path(state).resolve()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "runs").mkdir(exist_ok=True)
        self.repositories = {}
        for value in repositories:
            repo = Path(value).resolve()
            if Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() != repo:
                raise ValueError("Register repository roots only")
            key = hashlib.sha256(str(repo).encode()).hexdigest()[:16]
            self.repositories[key] = repo
        if not self.repositories:
            raise ValueError("Register at least one repository with --repo")
        if any(repo == self.state or repo in self.state.parents for repo in self.repositories.values()):
            raise ValueError("Job state must be outside registered source repositories")
        self.model_factory, self.image = model_factory, image
        self.budget_summary, self.execution_mode = budget_summary, execution_mode
        self.model_id = model_id
        self.evidence = Path(evidence).resolve() if evidence is not None else None
        if self.evidence is not None:
            verify_manifest(self.evidence)
        self.runner_factory = runner_factory or (lambda flag: CheckRunner(image=image, cancel_event=flag))
        self.csrf = secrets.token_urlsafe(32)
        self.stop = threading.Event()
        self.flags = {}
        self.flags_lock = threading.Lock()
        with closing(self.db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, repo_id TEXT NOT NULL, source_commit TEXT NOT NULL, spec TEXT NOT NULL, status TEXT NOT NULL,
                    error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY, job_id TEXT NOT NULL, message TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """)
            interrupted = db.execute("SELECT id FROM jobs WHERE status IN ('running','cancel_requested')").fetchall()
            for (job_id,) in interrupted:
                folder = self.state / "runs" / job_id
                status = "INTERRUPTED"
                if (folder / "manifest.json").is_file():
                    try:
                        verify_manifest(folder)
                        status = json.loads((folder / "report.json").read_text())["status"]
                    except (ValueError, OSError, KeyError):
                        pass
                db.execute("UPDATE jobs SET status=? WHERE id=?", (status, job_id))
                db.execute("INSERT INTO events(job_id,message) VALUES (?,?)", (job_id, "Worker restart: recovered " + status))
        self.worker = threading.Thread(target=self._work, name="veritas-coding-worker", daemon=True)

    def db(self):
        db = sqlite3.connect(self.state / "jobs.sqlite3", timeout=20)
        db.row_factory = sqlite3.Row
        return db

    def start(self):
        self.worker.start()

    def close(self):
        self.stop.set()
        with self.flags_lock:
            for flag in self.flags.values():
                flag.set()
        if self.worker.is_alive():
            self.worker.join(timeout=5)

    def event(self, job_id, message):
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO events(job_id,message) VALUES (?,?)", (job_id, message))

    def repo_info(self, repo_id):
        if repo_id not in self.repositories:
            raise ValueError("Repository is not registered")
        repo = self.repositories[repo_id]
        files = []
        for name in git(repo, "ls-files", "-z").decode().split("\0"):
            if not name:
                continue
            try:
                relative_path(name)
                if any(p.startswith(".") for p in Path(name).parts) or name.endswith((".pem", ".key")):
                    continue
                if (repo / name).is_symlink() or not (repo / name).is_file():
                    continue
                if (repo / name).stat().st_size > 120000:
                    continue
                (repo / name).read_text(encoding="utf-8")
            except (ValueError, OSError, UnicodeError):
                continue
            editable = True
            try:
                task_spec({"instruction": "inspect", "context_files": [name], "editable_files": [name],
                           "checks": [{"name": "inspect", "argv": ["python", "-V"]}]})
            except ValueError:
                editable = False
            files.append({"path": name, "editable": editable, "bytes": (repo / name).stat().st_size})
            if len(files) >= 2000:
                break
        return {"id": repo_id, "name": repo.name, "commit": git(repo, "rev-parse", "HEAD").decode().strip(),
                "clean": not bool(git(repo, "status", "--porcelain")), "files": files,
                "file_limit": 2000}

    def submit(self, repo_id, raw):
        if repo_id not in self.repositories:
            raise ValueError("Repository is not registered")
        repo = self.repositories[repo_id]
        if git(repo, "status", "--porcelain"):
            raise ValueError("Repository is dirty. Commit changes before starting a task.")
        spec = task_spec(raw)
        if self.execution_mode == "live" and self.budget_summary().get("remaining_usd", 0) <= 0:
            raise ValueError("No inference reservation allowance is available")
        tracked = set(git(repo, "ls-files", "-z").decode().split("\0"))
        if not set(spec["context_files"]) <= tracked:
            raise ValueError("Context files must be tracked in the registered repository")
        if sum((repo / name).stat().st_size for name in spec["context_files"]) > 120000:
            raise ValueError("Selected context exceeds 120 KB")
        job_id = uuid.uuid4().hex
        with closing(self.db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','cancel_requested')").fetchone()[0] >= 20:
                raise ValueError("Job queue is full")
            db.execute("INSERT INTO jobs(id,repo_id,source_commit,spec,status) VALUES (?,?,?,?,'queued')",
                       (job_id, repo_id, git(repo, "rev-parse", "HEAD").decode().strip(), json.dumps(spec)))
            db.execute("INSERT INTO events(job_id,message) VALUES (?,?)", (job_id, "Queued for serial execution"))
        return self.job(job_id)

    def jobs(self):
        with closing(self.db()) as db:
            rows = db.execute("SELECT id FROM jobs ORDER BY created_at DESC,rowid DESC LIMIT 100").fetchall()
        return [self.job(row["id"]) for row in rows]

    def job(self, job_id):
        if not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("Unknown job")
        with closing(self.db()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown job")
            events = [dict(e) for e in db.execute("SELECT seq,message,created_at FROM events WHERE job_id=? ORDER BY seq", (job_id,))]
        result = dict(row)
        result["task"] = json.loads(result.pop("spec"))
        result["events"] = events
        result["review_ready"] = result["status"] not in ACTIVE and (self.state / "runs" / job_id / "manifest.json").is_file()
        result["execution_mode"] = self.execution_mode
        return result

    def cancel(self, job_id):
        self.job(job_id)
        with closing(self.db()) as db, db:
            db.execute("UPDATE jobs SET status=CASE WHEN status='queued' THEN 'CANCELLED' ELSE 'cancel_requested' END "
                       "WHERE id=? AND status IN ('queued','running')", (job_id,))
        with self.flags_lock:
            if job_id in self.flags:
                self.flags[job_id].set()
        self.event(job_id, "Cancellation requested. An in-flight model request may finish before cancellation takes effect.")
        return self.job(job_id)

    def review(self, job_id):
        if not self.job(job_id)["review_ready"]:
            raise ValueError("Verified run evidence is not ready")
        output = self.state / "reviews" / (job_id + ".html")
        if not output.exists():
            export_review(self.state / "runs" / job_id, output)
        return output.read_bytes()

    def _work(self):
        while not self.stop.is_set():
            with closing(self.db()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
                if row is not None:
                    db.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
            if row is None:
                self.stop.wait(.2)
                continue
            job_id, model = row["id"], None
            flag = threading.Event()
            with self.flags_lock:
                self.flags[job_id] = flag
            if self.job(job_id)["status"] == "cancel_requested":
                flag.set()
            def checkpoint(message, *, _flag=flag, _job_id=job_id):
                if _flag.is_set() or self.stop.is_set():
                    raise RunCancelled("Run cancelled by operator")
                self.event(_job_id, message)
            try:
                checkpoint("Preparing execution environment")
                if git(self.repositories[row["repo_id"]], "rev-parse", "HEAD").decode().strip() != row["source_commit"]:
                    raise ValueError("Repository commit changed after the task was queued")
                model = self.model_factory()
                if model.mode != self.execution_mode:
                    raise ValueError("Configured execution mode differs from actual model mode")
                complete = model.complete
                def controlled_complete(*args, _complete=complete, _flag=flag, **kwargs):
                    if _flag.is_set():
                        raise RunCancelled("Run cancelled before inference")
                    result = _complete(*args, **kwargs)
                    if _flag.is_set():
                        raise RunCancelled("Run cancelled after in-flight inference completed")
                    return result
                model.complete = controlled_complete
                if hasattr(model, "transport"):
                    transport = model.transport
                    def controlled_transport(request, _transport=transport, _flag=flag):
                        if _flag.is_set():
                            raise RunCancelled("Run cancelled before HTTP attempt")
                        return _transport(request)
                    model.transport = controlled_transport
                report = run_agent(self.repositories[row["repo_id"]], json.loads(row["spec"]),
                                   self.state / "runs" / job_id, model, self.runner_factory(flag), on_event=checkpoint)
                status, error = report["status"], report.get("error")
            except RunCancelled as exc:
                status, error = "CANCELLED", str(exc)
            except Exception as exc:
                status, error = "ERROR", type(exc).__name__ + ": " + str(exc)
            if model is not None:
                error = model.redact(error or "") or None
            with closing(self.db()) as db, db:
                db.execute("UPDATE jobs SET status=?,error=? WHERE id=?", (status, error, job_id))
            self.event(job_id, "Finished: " + status)
            with self.flags_lock:
                self.flags.pop(job_id, None)


def make_server(service, *, port=8766):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log request headers, tokens, task content or filesystem paths.

        def reply(self, status, payload, content_type="application/json; charset=utf-8", *, review=False):
            raw = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
            self.send_header("Content-Security-Policy", policy + ("connect-src 'none'" if review else "connect-src 'self'"))
            self.end_headers()
            self.wfile.write(raw)

        def route(self):
            host = self.headers.get("Host", "")
            if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
                return self.reply(403, {"error": "Invalid local host"})
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + host:
                return self.reply(403, {"error": "Cross-origin access refused"})
            path = urlsplit(self.path).path
            body = None
            if self.command == "POST":
                if origin is None or not secrets.compare_digest(self.headers.get("X-Veritas-CSRF", ""), service.csrf):
                    return self.reply(403, {"error": "Same-origin request and session token required"})
                if self.headers.get_content_type() != "application/json":
                    return self.reply(415, {"error": "JSON required"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 100000:
                        raise ValueError
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body, dict):
                        raise ValueError
                except (ValueError, UnicodeError):
                    return self.reply(400, {"error": "Invalid or oversized JSON request"})
            try:
                if self.command == "GET" and path == "/":
                    return self.reply(200, Path(__file__).with_name("workbench.html").read_bytes(), "text/html; charset=utf-8")
                if self.command == "GET" and path == "/api/config":
                    return self.reply(200, {"csrf": service.csrf, "mode": service.execution_mode, "model": service.model_id,
                        "history_available": service.evidence is not None,
                        "budget": service.budget_summary(), "repositories": [{"id": key, "name": repo.name} for key, repo in service.repositories.items()]})
                if self.command == "GET" and path == "/history" and service.evidence is not None:
                    verify_manifest(service.evidence)
                    key = hashlib.sha256((service.evidence / "manifest.json").read_bytes()).hexdigest()
                    target = service.state / "reviews" / ("history-" + key + ".html")
                    if not target.exists():
                        export_review(service.evidence, target)
                    return self.reply(200, target.read_bytes(), "text/html; charset=utf-8", review=True)
                if self.command == "GET" and path.startswith("/api/repositories/"):
                    return self.reply(200, service.repo_info(path.removeprefix("/api/repositories/")))
                if path == "/api/jobs":
                    if self.command == "GET":
                        return self.reply(200, {"jobs": service.jobs(), "budget": service.budget_summary()})
                    return self.reply(202, service.submit(body.get("repo_id"), body.get("task")))
                match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})(/cancel|/review|/report)?", path)
                if match:
                    job_id, action = match.groups()
                    if self.command == "POST" and action == "/cancel":
                        return self.reply(200, service.cancel(job_id))
                    if self.command == "GET" and action == "/review":
                        return self.reply(200, service.review(job_id), "text/html; charset=utf-8", review=True)
                    if self.command == "GET" and action == "/report":
                        if not service.job(job_id)["review_ready"]:
                            raise ValueError("Verified evidence is not ready")
                        folder = service.state / "runs" / job_id
                        verify_manifest(folder)
                        return self.reply(200, (folder / "report.json").read_bytes())
                    if self.command == "GET" and action is None:
                        return self.reply(200, service.job(job_id))
                return self.reply(404, {"error": "Route not found"})
            except (ValueError, OSError, KeyError) as error:
                return self.reply(400, {"error": str(error)[:1000]})

        def do_GET(self):
            self.route()

        def do_POST(self):
            self.route()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
