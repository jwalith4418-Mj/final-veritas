"""Exercise actual local HTTP, persisted jobs, cancellation and evidence without inference."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

from test_coding_agent import FixtureModel, candidate
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.runner import CheckRunner
from veritas.untrusted.coding.service import JobService, make_server


@pytest.fixture
def repo(tmp_path):
    root = Path(__file__).resolve().parents[1] / "examples/coding"
    target = tmp_path / "source"
    (target / "tests").mkdir(parents=True)
    for name in ("cart.py", "tests/test_cart.py"):
        (target / name).write_bytes((root / name).read_bytes())
    for argv in (["init", "-q"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Seed bug"]):
        subprocess.run(["git", "-C", str(target), *argv], check=True, capture_output=True)
    return target


def service_for(tmp_path, repo):
    return JobService(tmp_path / "state", [repo], execution_mode="fixture-test-only",
                      model_factory=lambda: FixtureModel([candidate(repo)]),
                      runner_factory=lambda flag: CheckRunner(backend="local", allow_local=True, cancel_event=flag))


def spec():
    return json.loads((Path(__file__).resolve().parents[1] / "examples/coding/task.json").read_text())


def wait_done(service, job_id, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = service.job(job_id)
        if job["status"] not in {"queued", "running", "cancel_requested"}:
            return job
        time.sleep(.03)
    raise AssertionError("Worker did not finish")


@contextmanager
def http_service(service):
    server = make_server(service, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_http_queue_worker_real_checks_review_and_restart(tmp_path, repo):
    service = service_for(tmp_path, repo)
    before = (repo / "cart.py").read_bytes()
    service.start()
    try:
        with http_service(service) as base:
            with urllib.request.urlopen(base + "/api/config") as response:
                config = json.load(response)
            assert config["mode"] == "fixture-test-only"
            request = urllib.request.Request(base + "/api/jobs", data=json.dumps({"repo_id": next(iter(service.repositories)), "task": spec()}).encode(),
                headers={"Content-Type": "application/json", "Origin": base, "X-Veritas-CSRF": config["csrf"]})
            with urllib.request.urlopen(request) as response:
                job = json.load(response)
                assert response.status == 202
            done = wait_done(service, job["id"])
            assert done["status"] == "CHECKS_PASSED"
            assert done["review_ready"]
            assert any("Verifying candidate" in e["message"] for e in done["events"])
            with urllib.request.urlopen(base + "/api/jobs/" + job["id"] + "/review") as response:
                html = response.read().decode()
                assert "connect-src 'none'" in response.headers["Content-Security-Policy"]
            assert "fixture-test-only" in html and "Candidate changes" in html
            verify_manifest(service.state / "runs" / job["id"])
    finally:
        service.close()
    recovered = service_for(tmp_path, repo)
    assert recovered.job(job["id"])["status"] == "CHECKS_PASSED"
    assert (repo / "cart.py").read_bytes() == before


def test_cross_origin_missing_token_and_unregistered_repo_cannot_start_jobs(tmp_path, repo):
    service = service_for(tmp_path, repo)
    with http_service(service) as base:
        for headers in ({"Origin": "https://attacker.invalid", "X-Veritas-CSRF": service.csrf}, {"Origin": base}):
            request = urllib.request.Request(base + "/api/jobs", data=b'{}', headers={"Content-Type": "application/json", **headers})
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request)
            assert error.value.code == 403
    assert service.jobs() == []
    with pytest.raises(ValueError, match="not registered"):
        service.submit("elsewhere", spec())


def test_queued_and_running_cancellation_are_persisted(tmp_path, repo):
    service = service_for(tmp_path, repo)
    repo_id = next(iter(service.repositories))
    queued = service.submit(repo_id, spec())
    assert service.cancel(queued["id"])["status"] == "CANCELLED"
    slow = spec()
    slow["checks"] = [{"name": "slow baseline", "argv": ["python", "-c", "import time; time.sleep(20)"], "timeout_seconds": 30}]
    job = service.submit(repo_id, slow)
    service.start()
    try:
        end = time.monotonic() + 5
        while time.monotonic() < end and not any("Running baseline" in e["message"] for e in service.job(job["id"])["events"]):
            time.sleep(.02)
        service.cancel(job["id"])
        done = wait_done(service, job["id"], timeout=8)
        assert done["status"] == "CANCELLED"
        assert not (service.state / "runs" / job["id"] / "selected.patch").exists()
    finally:
        service.close()


def test_source_commit_is_pinned_at_submission_and_dirty_repos_refuse(tmp_path, repo):
    service = service_for(tmp_path, repo)
    repo_id = next(iter(service.repositories))
    job = service.submit(repo_id, spec())
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "Change HEAD"], check=True)
    service.start()
    try:
        done = wait_done(service, job["id"])
        assert done["status"] == "ERROR"
        assert "commit changed" in done["error"]
    finally:
        service.close()
    (repo / "cart.py").write_text("dirty")
    with pytest.raises(ValueError, match="dirty"):
        service.submit(repo_id, spec())
