"""Recorded execution observations for untrusted candidate code.

Docker is the isolation boundary. Local execution is only for caller-trusted
repositories and checks; a temporary directory alone is not a security sandbox.
"""
from __future__ import annotations

import os
import hashlib
import json
import signal
import subprocess
import sys
import tempfile
import time
import uuid

from .workspace import file_hashes


class RunCancelled(RuntimeError):
    """Cooperative cancellation; provider requests can finish before it is observed."""


class CheckRunner:
    def __init__(self, *, backend="docker", image="python:3.12-slim", allow_local=False, cancel_event=None):
        if backend not in {"docker", "local"}:
            raise ValueError("Unknown execution backend")
        if backend == "local" and not allow_local:
            raise ValueError("Local execution requires --allow-local-execution for trusted code")
        self.backend, self.image = backend, image
        self.image_id = None
        self.cancel_event = cancel_event

    def preflight(self):
        if self.backend == "docker":
            try:
                self.image_id = subprocess.check_output(
                    ["docker", "image", "inspect", self.image, "--format", "{{.Id}}"],
                    stderr=subprocess.PIPE, timeout=15,
                ).decode().strip()
            except (OSError, subprocess.SubprocessError):
                raise ValueError("Docker and a prepared image are required; run docker pull " + self.image) from None

    def describe(self):
        return {"backend": self.backend, "image": self.image if self.backend == "docker" else None,
                "image_id": self.image_id, "network": "disabled" if self.backend == "docker" else "host",
                "isolation": "read-only container and source mount" if self.backend == "docker" else "none; trusted code only"}

    def run(self, root, checks):
        records = []
        for check in checks:
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise RunCancelled("Run cancelled before check execution")
            before = file_hashes(root)
            record = self._run_one(root, check)
            if "expected_json" in check:
                expected = json.dumps(check["expected_json"], sort_keys=True, allow_nan=False)
                matched = False
                try:
                    actual = json.dumps(json.loads(record["stdout"]), sort_keys=True, allow_nan=False)
                    matched = (record["status"] == "PASS" and not record["stdout_truncated"]
                               and actual == expected)
                except (ValueError, TypeError):
                    pass
                record["output_assertion"] = {"kind": "host-json-equality", "matched": matched,
                    "expected_sha256": hashlib.sha256(expected.encode()).hexdigest()}
                if record["status"] == "PASS" and not matched:
                    record["status"] = "FAIL"
                    record["assertion_error"] = "Process output did not match caller-defined expected JSON"
            record["source_unchanged"] = file_hashes(root) == before
            if not record["source_unchanged"]:
                record["status"] = "ERROR"
                record["integrity_error"] = "Check changed the source snapshot"
            records.append(record)
            if not record["source_unchanged"] or record["status"] == "CANCELLED":
                break
        return records

    def _run_one(self, root, check):
        argv = list(check["argv"])
        container_name = "veritas-" + uuid.uuid4().hex
        if self.backend == "docker":
            argv = [
                "docker", "run", "--rm", "--pull=never", "--name", container_name,
                "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=512m", "--cpus=1",
                "--user=65534:65534", "--tmpfs", "/tmp:rw,nosuid,size=64m",
                "--mount", f"type=bind,source={root.resolve()},target=/workspace,readonly",
                "--workdir", "/workspace", "--env", "PYTHONDONTWRITEBYTECODE=1",
                self.image_id or self.image, *argv,
            ]
        elif argv[0] in {"python", "python3"}:
            argv[0] = sys.executable
        # No provider keys, cloud credentials, PYTHONPATH or user config variables.
        env = {k: v for k, v in os.environ.items()
               if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG"}}
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"})
        record = {"name": check["name"], "argv": check["argv"],
                  "timeout_seconds": check["timeout_seconds"], "status": "ERROR", "exit_code": None}
        started = time.monotonic()
        process = None
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            try:
                process = subprocess.Popen(
                    argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
                    stdout=stdout, stderr=stderr, start_new_session=os.name != "nt",
                )
                deadline = started + check["timeout_seconds"]
                while process.poll() is None:
                    if self.cancel_event is not None and self.cancel_event.is_set():
                        record["status"] = "CANCELLED"
                        break
                    if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > 2_000_000:
                        record["status"] = "OUTPUT_LIMIT"
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        record["status"] = "TIMEOUT"
                        break
                    try:
                        process.wait(timeout=min(0.05, remaining))
                    except subprocess.TimeoutExpired:
                        continue
                if process.poll() is not None:
                    record["exit_code"] = process.returncode
                    record["status"] = "PASS" if process.returncode == 0 else "FAIL"
                    if self.backend == "docker" and process.returncode in {125, 126, 127}:
                        record["status"] = "ERROR"
                    if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > 2_000_000:
                        record["status"] = "OUTPUT_LIMIT"
            except OSError as error:
                record["error"] = f"Could not launch check: {type(error).__name__}"
            finally:
                if process is not None and process.poll() is None:
                    _stop_process_tree(process)
                if self.backend == "docker":
                    try:
                        subprocess.run(["docker", "rm", "-f", container_name], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, check=False, timeout=15)
                    except (OSError, subprocess.SubprocessError):
                        record["status"] = "ERROR"
                        record["error"] = "Container cleanup failed; inspect " + container_name
            for name, stream in (("stdout", stdout), ("stderr", stderr)):
                stream.seek(0, 2)
                size = stream.tell()
                stream.seek(max(0, size - 30000))
                record[name] = stream.read().decode("utf-8", errors="replace")
                record[name + "_truncated"] = size > 30000
        record["duration_ms"] = round((time.monotonic() - started) * 1000)
        return record


def all_pass(records, checks):
    return len(records) == len(checks) and all(r["status"] == "PASS" for r in records)


def _stop_process_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=10)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.kill()
    process.wait(timeout=10)
