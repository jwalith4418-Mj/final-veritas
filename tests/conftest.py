import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))


#: Environment that selects a model vendor. The suite must not read these.
_PROVIDER_ENV = (
    "VERITAS_MODEL_PROVIDER",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "VERITAS_MODEL_CASSETTE",
    "VERITAS_MODEL_CASSETTE_LEGACY",
    "NEBIUS_API_KEY",
    "NEBIUS_MODEL",
    "NEBIUS_BASE_URL",
    "NEBIUS_MAX_TOKENS",
    "NEBIUS_THINKING",
    "NEBIUS_BUDGET_USD",
    "NEBIUS_BUDGET_LEDGER",
    "NEBIUS_OUTPUT_FORMAT",
    "NEBIUS_EDIT_STYLE",
)


@pytest.fixture(scope="session", autouse=True)
def _hermetic_model_env():
    """No test may depend on which API keys the developer happens to export.

    Provider resolution deliberately prefers the first *credentialled* vendor,
    which is right for the product and hostile to a test suite: with
    `OPENAI_API_KEY` set in a shell, tests carrying Google-shaped fixtures
    decoded nothing and failed, while the same commit passed in an air-gapped
    CI job. A suite whose verdict depends on ambient environment is the same
    defect as a suite that silently skips — it reads green for a reason
    unrelated to the code.

    **Session-scoped deliberately.** The function-scoped version of this fixture
    lost a race: pytest builds higher-scoped fixtures first, so the module-scoped
    `res` fixture in `test_showtime.py` ran the whole demo — against a live
    endpoint, on a real key — before any per-test patching applied. Sanitising
    the environment is a precondition of the session, not of a test.

    Tests that exercise a specific vendor set `provider=` explicitly; tests that
    need a key set it themselves with monkeypatch.
    """
    mp = pytest.MonkeyPatch()
    for name in _PROVIDER_ENV:
        mp.delenv(name, raising=False)
    yield
    mp.undo()
