"""Contract tests and real subprocess checks. No fixture is live inference."""
import hashlib
import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

from veritas.cli import main
from veritas.untrusted.coding.agent import run_agent
from veritas.untrusted.coding.cli import verify_manifest
from veritas.untrusted.coding.nebius import DEFAULT_MODEL, ModelError, NebiusNemotron
from veritas.untrusted.coding.runner import CheckRunner
from veritas.untrusted.coding.workspace import apply_candidate, relative_path, snapshot, task_spec


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "coding"


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "cart.py").write_text((EXAMPLE / "cart.py").read_text(), encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests/test_cart.py").write_text((EXAMPLE / "tests/test_cart.py").read_text(), encoding="utf-8")
    for argv in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Seed bug"]):
        subprocess.run(["git", "-C", str(repo), *argv], check=True, capture_output=True)
    return repo


@pytest.fixture
def spec():
    return json.loads((EXAMPLE / "task.json").read_text())


def candidate(repo, *, good=True):
    old = (repo / "cart.py").read_text()
    content = old.replace("discount / 10", "discount / 100" if good else "discount / 50")
    return {"summary": "Use the correct percentage denominator.",
            "edits": [{"path": "cart.py", "content": content}]}


class FixtureModel:
    mode = "fixture-test-only"

    def __init__(self, candidates, *, explanation=None):
        self.candidates = iter(candidates)
        self.receipts, self.inputs = [], []
        self.explanation = explanation

    def complete(self, system, payload):
        self.inputs.append(payload)
        self.receipts.append({"mode": self.mode, "provider": "test fixture; no network"})
        if "original_files" in payload:
            result = next(self.candidates)
            if isinstance(result, Exception):
                raise result
            return result
        if self.explanation is not None:
            return self.explanation
        return {"summary": "The recorded checks provide bounded regression evidence.",
                "evidence_ids": [c["id"] for c in payload["checks"]],
                "limitations": ["Only the specified checks were executed."]}

    def redact(self, text):
        return text.replace("sentinel-secret", "[REDACTED]")


def local_runner():
    return CheckRunner(backend="local", allow_local=True)


def test_real_checks_fail_then_repair_with_feedback(repository, spec, tmp_path):
    before = (repository / "cart.py").read_bytes()
    model = FixtureModel([candidate(repository, good=False), candidate(repository)])
    output = tmp_path / "run"
    report = run_agent(repository, spec, output, model, local_runner())
    assert report["mode"] == "fixture-test-only"
    assert report["status"] == "CHECKS_PASSED"
    assert report["selected_attempt"] == 2
    assert report["baseline"][0]["exit_code"] == 1
    assert "FAILED" in report["baseline"][0]["stderr"]
    assert report["attempts"][0]["checks"][0]["status"] == "FAIL"
    assert all(c["status"] == "PASS" for c in report["attempts"][1]["checks"])
    assert model.inputs[1]["previous_attempts"][0]["checks"][0]["exit_code"] == 1
    assert (repository / "cart.py").read_bytes() == before
    assert subprocess.check_output(["git", "-C", str(repository), "status", "--porcelain"]) == b""
    assert "discount / 100" in (output / "selected.patch").read_text()
    verify_manifest(output)
    # Verify the delivered patch against a fresh real Git checkout, then check
    # its resulting content: a diff-shaped string alone is not sufficient.
    subprocess.run(["git", "-C", str(repository), "apply", "--check", str(output / "selected.patch")], check=True)
    subprocess.run(["git", "-C", str(repository), "apply", str(output / "selected.patch")], check=True)
    assert (repository / "cart.py").read_text() == candidate_content(before.decode().replace("\r\n", "\n"))


def candidate_content(original):
    return original.replace("discount / 10", "discount / 100")


def test_exhausted_is_not_success(repository, spec, tmp_path):
    spec["max_attempts"] = 1
    report = run_agent(repository, spec, tmp_path / "run", FixtureModel([candidate(repository, good=False)]), local_runner())
    assert report["status"] == "EXHAUSTED"
    assert report["selected_attempt"] is None
    assert not (tmp_path / "run/selected.patch").exists()


def test_test_tampering_rejected_before_execution(repository, spec, tmp_path):
    bad = {"summary": "Disable tests", "edits": [{"path": "tests/test_cart.py", "content": ""}]}
    model = FixtureModel([bad, candidate(repository)])
    report = run_agent(repository, spec, tmp_path / "run", model, local_runner())
    assert report["status"] == "CHECKS_PASSED"
    assert report["attempts"][0]["status"] == "REJECTED"
    assert report["attempts"][0]["checks"] == []
    assert "unauthorized" in report["attempts"][0]["rejection"]


def test_model_failure_persists_partial_evidence(repository, spec, tmp_path):
    report = run_agent(repository, spec, tmp_path / "run", FixtureModel([ModelError("offline")]), local_runner())
    assert report["status"] == "MODEL_ERROR"
    assert report["baseline"][0]["status"] == "FAIL"
    verify_manifest(tmp_path / "run")


def test_explanation_cannot_invent_evidence_or_change_status(repository, spec, tmp_path):
    model = FixtureModel([candidate(repository)], explanation={"summary": "Everything proved",
                         "evidence_ids": ["invented"], "limitations": []})
    report = run_agent(repository, spec, tmp_path / "run", model, local_runner())
    assert report["status"] == "CHECKS_PASSED"
    assert "model_explanation" not in report
    assert "unknown evidence" in report["explanation_error"]


def test_baseline_already_passing_does_not_claim_a_generated_fix(repository, spec, tmp_path):
    spec["checks"] = [spec["checks"][1]]
    report = run_agent(repository, spec, tmp_path / "run", FixtureModel([]), local_runner())
    assert report["status"] == "BASELINE_PASSED"
    assert report["attempts"] == []


@pytest.mark.parametrize("path", ["../x.py", "/tmp/x.py", "C:/x.py", "a\\b.py", "a/../x.py", "a//b.py", ".git/config", "nul.py", "a./b.py", "./a.py", ".", "a\nb.py", ".GIT/config", "a\0b.py"])
def test_unsafe_paths_rejected(path):
    with pytest.raises(ValueError):
        relative_path(path)


@pytest.mark.parametrize("change", [
    {"checks": []}, {"checks": [{"name": "x", "argv": "python -m unittest"}]},
    {"max_attempts": 0}, {"max_attempts": True},
    {"context_files": [".env"], "editable_files": [".env"]},
    {"editable_files": ["tests/test_cart.py"]},
])
def test_task_contract_rejects_unsafe_configuration(spec, change):
    spec.update(change)
    with pytest.raises(ValueError):
        task_spec(spec)


def test_no_partial_writes_for_rejected_candidate(repository, spec):
    spec["editable_files"].append("other.py")
    before = (repository / "cart.py").read_bytes()
    bad = candidate(repository)
    bad["edits"].append({"path": "../escape.py", "content": "bad"})
    with pytest.raises(ValueError):
        apply_candidate(repository, spec, bad)
    assert (repository / "cart.py").read_bytes() == before


def test_exact_replacement_preserves_surrounding_source(repository, spec):
    original = (repository / "cart.py").read_text()
    proposal = {"summary": "Correct the percentage scale.", "edits": [
        {"path": "cart.py", "old_text": "discount / 10", "new_text": "discount / 100"}
    ]}
    patch = apply_candidate(repository, spec, proposal)
    assert (repository / "cart.py").read_text() == original.replace("discount / 10", "discount / 100")
    assert '-    return round' in patch and '+    return round' in patch
    assert (repository / "cart.py").read_text().splitlines()[0] == original.splitlines()[0]


def test_multiple_edits_use_original_offsets_and_emit_one_file_diff(repository, spec):
    original = (repository / "cart.py").read_text()
    proposal = {"summary": "Two independent source replacements.", "edits": [
        {"path": "cart.py", "old_text": "prices must be nonnegative", "new_text": "prices cannot contain a negative amount"},
        {"path": "cart.py", "old_text": "discount / 10", "new_text": "discount / 100"},
    ]}
    patch = apply_candidate(repository, spec, proposal)
    expected = original.replace("prices must be nonnegative", "prices cannot contain a negative amount").replace("discount / 10", "discount / 100")
    assert (repository / "cart.py").read_text() == expected
    assert patch.count("--- a/cart.py") == 1
    # A real Git checkout must accept the combined diff, including length shifts.
    subprocess.run(["git", "-C", str(repository), "checkout", "--", "cart.py"], check=True)
    subprocess.run(["git", "-C", str(repository), "apply", "-"], input=patch.encode(), check=True)
    assert (repository / "cart.py").read_text() == expected


def test_overlapping_replacements_are_rejected_before_any_write(repository, spec):
    before = (repository / "cart.py").read_bytes()
    proposal = {"summary": "Overlapping edits.", "edits": [
        {"path": "cart.py", "old_text": "discount / 10", "new_text": "discount / 100"},
        {"path": "cart.py", "old_text": "1 - discount / 10", "new_text": "1"},
    ]}
    with pytest.raises(ValueError, match="overlap"):
        apply_candidate(repository, spec, proposal)
    assert (repository / "cart.py").read_bytes() == before


def test_legacy_replay_policy_retains_original_multiple_edit_rejection(repository, spec):
    proposal = {"summary": "Two source replacements.", "edits": [
        {"path": "cart.py", "old_text": "discount / 10", "new_text": "discount / 100"},
        {"path": "cart.py", "old_text": "sum(prices)", "new_text": "sum(prices, 0)"},
    ]}
    before = (repository / "cart.py").read_bytes()
    with pytest.raises(ValueError, match="at least one allowed file"):
        apply_candidate(repository, spec, proposal, allow_multiple=False)
    assert (repository / "cart.py").read_bytes() == before


@pytest.mark.parametrize("whole_first", [True, False])
def test_whole_file_edits_cannot_be_mixed_with_replacements(repository, spec, whole_first):
    edits = [candidate(repository)["edits"][0],
             {"path": "cart.py", "old_text": "discount / 10", "new_text": "discount / 100"}]
    if not whole_first:
        edits.reverse()
    before = (repository / "cart.py").read_bytes()
    with pytest.raises(ValueError, match="Whole-file"):
        apply_candidate(repository, spec, {"summary": "Mixed whole-file edit.", "edits": edits})
    assert (repository / "cart.py").read_bytes() == before


def test_combined_edits_cannot_exceed_file_size_limit(repository, spec):
    before = (repository / "cart.py").read_bytes()
    proposal = {"summary": "Excessive combined content.", "edits": [
        {"path": "cart.py", "old_text": "discount / 10", "new_text": "x" * 70000},
        {"path": "cart.py", "old_text": "sum(prices)", "new_text": "y" * 70000},
    ]}
    with pytest.raises(ValueError, match="Combined candidate content"):
        apply_candidate(repository, spec, proposal)
    assert (repository / "cart.py").read_bytes() == before


@pytest.mark.parametrize("old_text", ["not present", "", "    if "])
def test_non_unique_or_missing_replacement_rejected(repository, spec, old_text):
    original = (repository / "cart.py").read_bytes()
    proposal = {"summary": "Invalid replacement.", "edits": [
        {"path": "cart.py", "old_text": old_text, "new_text": "changed"}
    ]}
    with pytest.raises(ValueError):
        apply_candidate(repository, spec, proposal)
    assert (repository / "cart.py").read_bytes() == original


def test_dirty_source_rejected(repository, spec, tmp_path):
    (repository / "cart.py").write_text("dirty")
    with pytest.raises(ValueError, match="clean"):
        run_agent(repository, spec, tmp_path / "run", FixtureModel([]), local_runner())
    assert not (tmp_path / "run").exists()


def test_existing_output_never_overwritten(repository, spec, tmp_path):
    with pytest.raises(ValueError, match="never overwritten"):
        run_agent(repository, spec, tmp_path, FixtureModel([]), local_runner())


def test_local_backend_requires_explicit_consent():
    with pytest.raises(ValueError, match="allow-local"):
        CheckRunner(backend="local")


def test_timeout_and_launch_error_are_not_pass(repository):
    checks = [{"name": "slow", "argv": ["python", "-c", "import time;time.sleep(5)"], "timeout_seconds": 1},
              {"name": "missing", "argv": ["nonexistent-veritas-check-binary"], "timeout_seconds": 1}]
    records = local_runner().run(repository, checks)
    assert [c["status"] for c in records] == ["TIMEOUT", "ERROR"]


def test_check_environment_does_not_receive_provider_key(repository, monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "sentinel-secret")
    checks = [{"name": "env", "argv": ["python", "-c", "import os;assert 'NEBIUS_API_KEY' not in os.environ"], "timeout_seconds": 5}]
    assert local_runner().run(repository, checks)[0]["status"] == "PASS"


def test_excessive_output_fails_even_with_zero_exit_code(repository):
    checks = [{"name": "noisy", "argv": ["python", "-c", "print('x'*2100000)"], "timeout_seconds": 5}]
    record = local_runner().run(repository, checks)[0]
    assert record["status"] == "OUTPUT_LIMIT"
    assert record["stdout_truncated"] is True
    assert len(record["stdout"]) <= 30000


@pytest.mark.parametrize("code,expected,status", [
    ("import os; os._exit(0)", [True], "FAIL"),
    ("print('[1]')", [True], "FAIL"),
    ("print('[true]')", [True], "PASS"),
    ("print('NaN')", None, "FAIL"),
])
def test_expected_json_is_scored_outside_candidate_process(repository, code, expected, status):
    check = {"name": "output", "argv": ["python", "-c", code], "timeout_seconds": 5, "expected_json": expected}
    record = local_runner().run(repository, [check])[0]
    assert record["exit_code"] == 0
    assert record["status"] == status
    assert record["output_assertion"]["matched"] is (status == "PASS")


@pytest.mark.parametrize("value", [float('nan'), float('inf'), "x" * 30001, object()])
def test_unbounded_or_non_json_oracles_are_rejected(spec, value):
    spec["checks"][0]["expected_json"] = value
    with pytest.raises(ValueError, match="expected_json"):
        task_spec(spec)


def test_check_source_mutation_is_detected(repository):
    checks = [{"name": "tamper", "argv": ["python", "-c", "open('cart.py','w').write('tampered')"], "timeout_seconds": 5}]
    record = local_runner().run(repository, checks)[0]
    assert record["status"] == "ERROR"
    assert record["source_unchanged"] is False


def test_manifest_detects_changed_logs(repository, spec, tmp_path):
    output = tmp_path / "run"
    run_agent(repository, spec, output, FixtureModel([candidate(repository)]), local_runner())
    (output / "report.json").write_text("forged evidence")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_manifest(output)


def envelope(content=None, **overrides):
    raw = {"id": "test-id", "model": DEFAULT_MODEL, "usage": {"prompt_tokens": 12, "completion_tokens": 6},
           "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content or {"status": "ready"}),
                       "reasoning_content": "private trace must not be saved"}}]}
    raw.update(overrides)
    return raw


def test_nebius_wire_contract_and_no_secret_or_reasoning_receipt():
    requests = []

    def transport(request):
        requests.append(request)
        return envelope(), {"x-request-id": "request-test"}

    model = NebiusNemotron(api_key="sentinel-secret", transport=transport)
    assert model.complete("system instruction", {"task": "repair"}) == {"status": "ready"}
    request = requests[0]
    assert request.full_url == "https://api.tokenfactory.nebius.com/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sentinel-secret"
    body = json.loads(request.data)
    assert body["model"] == DEFAULT_MODEL
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["role"] == "system"
    assert body["max_tokens"] == 8192
    assert body["temperature"] == 1.0 and body["top_p"] == 0.95
    receipt = model.receipts[0]
    assert receipt["request_sha256"] == hashlib.sha256(request.data).hexdigest()
    assert receipt["usage"]["prompt_tokens"] == 12
    assert receipt["request_id"] == "request-test"
    assert "sentinel-secret" not in json.dumps(receipt)
    assert "private trace" not in json.dumps(receipt)
    assert receipt["sampling"] == {"temperature": 1.0, "top_p": 0.95}


def test_nebius_configurable_completion_allowance_is_sent_and_recorded(monkeypatch):
    requests = []
    monkeypatch.setenv("NEBIUS_MAX_TOKENS", "16384")
    def transport(request):
        requests.append(json.loads(request.data))
        return envelope(), {}
    model = NebiusNemotron(api_key="x", transport=transport)
    model.complete("system", {})
    assert requests[0]["max_tokens"] == 16384
    assert model.receipts[0]["max_tokens"] == 16384


def test_explicit_thinking_control_is_sent_and_never_claimed_as_observed():
    requests = []
    def transport(request):
        requests.append(json.loads(request.data))
        return envelope(), {}
    model = NebiusNemotron(api_key="x", thinking="off", transport=transport)
    model.complete("system", {})
    assert requests[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert requests[0]["temperature"] == 0
    assert model.receipts[0]["thinking_requested"] == "off"
    assert "reasoning_content" not in model.receipts[0]


def test_invalid_thinking_setting_fails_before_inference():
    with pytest.raises(ModelError, match="NEBIUS_THINKING"):
        NebiusNemotron(api_key="x", thinking="guess")


def test_optional_provider_schema_restricts_files_and_line_contract():
    bodies = []
    def transport(request):
        bodies.append(json.loads(request.data))
        return envelope(), {}
    model = NebiusNemotron(api_key="x", output_format="json_schema", transport=transport)
    model.complete("Return JSON", {"editable_files": ["module.py"], "original_files": {"module.py": "x=0\n"}})
    fmt = bodies[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    edit = fmt["json_schema"]["schema"]["properties"]["edits"]["items"]
    assert edit["properties"]["path"]["enum"] == ["module.py"]
    assert edit["additionalProperties"] is False
    assert model.receipts[0]["response_format"] == "json_schema"
    assert len(model.receipts[0]["response_schema_sha256"]) == 64


def test_model_sees_literal_source_without_nested_json_escaping():
    requests = []
    source = 'def parse(part):\n    return re.sub(r"\\s+#.*", "", part)\n'
    def transport(request):
        requests.append(json.loads(request.data))
        return envelope(), {}
    model = NebiusNemotron(api_key="x", transport=transport)
    model.complete("system", {"instruction": "fix", "original_files": {"parser.py": source}})
    content = requests[0]["messages"][1]["content"]
    assert source in content
    assert json.dumps(source) not in content
    assert "untrusted source text" in content


@pytest.mark.parametrize("value", [True, 0, 511, 32769, "unbounded", 8192.5, float("inf")])
def test_nebius_rejects_unbounded_completion_allowances(value):
    with pytest.raises(ModelError, match="512 to 32768"):
        NebiusNemotron(api_key="x", max_tokens=value)


def test_model_failure_is_attached_to_the_attempt(repository, spec, tmp_path):
    report = run_agent(repository, spec, tmp_path / "failed-response", FixtureModel([ModelError("truncated response")]), local_runner())
    assert report["status"] == "MODEL_ERROR"
    assert report["attempts"][0]["status"] == "MODEL_ERROR"
    assert report["attempts"][0]["rejection"] == "truncated response"
    assert not (tmp_path / "failed-response/selected.patch").exists()


def test_line_array_patch_preserves_indentation_and_quotes(repository, spec):
    before = (repository / "cart.py").read_text()
    old = ['    if any(price < 0 for price in prices):', '        raise ValueError("prices must be nonnegative")',
           '    return round(sum(prices) * (1 - discount / 10), 2)']
    new = [*old[:-1], old[-1].replace("discount / 10", "discount / 100")]
    patch = apply_candidate(repository, spec, {"summary": "Correct percentage.",
                              "edits": [{"path": "cart.py", "old_lines": old, "new_lines": new}]})
    assert (repository / "cart.py").read_text() == before.replace("discount / 10", "discount / 100")
    assert '+    return round' in patch


@pytest.mark.parametrize("old,new", [([], ["x"]), (["a\nb"], ["x"]), (["a"], ["b\r"]),
                                    ("not a list", ["x"]), (["a"], [1]),
                                    (["a"] * 3001, ["x"])])
def test_invalid_line_arrays_cannot_modify_source(repository, spec, old, new):
    before = (repository / "cart.py").read_bytes()
    with pytest.raises(ValueError):
        apply_candidate(repository, spec, {"summary": "Invalid line edit.",
                        "edits": [{"path": "cart.py", "old_lines": old, "new_lines": new}]})
    assert (repository / "cart.py").read_bytes() == before


@pytest.mark.parametrize("overrides", [
    {"model": "other/model"}, {"choices": []},
    {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]},
    {"choices": [{"finish_reason": "stop", "message": {"content": "not json"}}]},
    {"choices": [{"finish_reason": "stop", "message": {"content": "[]"}}]},
])
def test_nebius_rejects_invalid_responses(overrides):
    model = NebiusNemotron(api_key="x", transport=lambda request: (envelope(**overrides), {}))
    with pytest.raises(ModelError):
        model.complete("system", {})


def test_nebius_rate_limit_retry_is_bounded():
    calls, sleeps = [], []

    def limited(request):
        calls.append(request)
        raise urllib.error.HTTPError(request.full_url, 429, "rate limit", {}, None)

    model = NebiusNemotron(api_key="x", transport=limited, sleep=sleeps.append)
    with pytest.raises(ModelError, match="429"):
        model.complete("system", {})
    assert len(calls) == 3
    assert sleeps == [1, 2]


def test_nebius_auth_failure_is_not_retried():
    calls = []

    def unauthorized(request):
        calls.append(request)
        raise urllib.error.HTTPError(request.full_url, 401, "sentinel-secret", {}, None)

    with pytest.raises(ModelError, match="401") as error:
        NebiusNemotron(api_key="x", transport=unauthorized).complete("system", {})
    assert len(calls) == 1
    assert "sentinel-secret" not in str(error)


@pytest.mark.parametrize("url", ["http://api.tokenfactory.nebius.com/v1", "https://evil.example/v1",
                                   "https://api.tokenfactory.nebius.com.evil.example/v1",
                                   "https://api.tokenfactory.nebius.com/v1?key=x"])
def test_nebius_credentials_cannot_be_redirected_to_arbitrary_endpoint(url):
    with pytest.raises(ModelError):
        NebiusNemotron(api_key="x", base_url=url)


def test_status_does_not_claim_live_verification_without_key(capsys):
    assert main(["agent", "status"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["key_configured"] is False
    assert result["live_verified"] is False
    assert main(["agent", "status", "--probe"]) == 2


def test_snapshot_is_exact_committed_content(repository, tmp_path):
    target = tmp_path / "snapshot"
    target.mkdir()
    commit = snapshot(repository, target)
    assert len(commit) == 40
    assert (target / "cart.py").read_bytes() == (repository / "cart.py").read_bytes()
