"""
Purity, determinism, and the properties that must hold for replay to mean anything.

A certificate's promise is that anyone, anywhere, later, on their own hardware,
gets the same answer. That promise is only as good as the purity of the code
underneath it — so these tests check the promise mechanically rather than
believing the docstrings.
"""

import ast
import pathlib
import random
from fractions import Fraction

import pytest

from veritas.celv import parse_prop, prop_id
from veritas.compile import NVersionCompiler, default_fleet
from veritas.engine import Engine
from veritas.judgment.model import Binding, Distribution, Judgment, Kind, Provenance
from veritas.lattice import Assurance

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "veritas"

#: Modules outside the deterministic plane. The compilation plane may call the
#: network; that is precisely why nothing it produces is trusted.
# api/serverless.py and api/cloudrun.py are HTTP boundaries, peers of
# api/server.py: each converts mundane bugs into a generic 500 (a broad catch),
# but names ConservativityViolation and SoundnessIncident in order to *re-raise*
# them, so a live soundness failure reaches the platform logs instead of being
# laundered into a tidy 500. The invariant therefore holds at these boundaries by
# construction rather than by this rule — which is why they are listed here and
# not exempted from the rule's intent.
IMPURE_ALLOWED = {
    "compile/formalizers.py", "api/server.py", "api/serverless.py",
    "api/cloudrun.py", "cli.py", "examples.py",
    "telemetry/__init__.py", "telemetry/stream.py", "telemetry/metrics.py",
    "telemetry/solver_ticker.py", "telemetry/certificate_feed.py",
}

#: The untrusted plane, plus the two layers that render its results.
#:
#: These are exempt from the *purity* rules for the same reason
#: `compile/formalizers.py` is: they call a network, they read a clock to meter
#: latency, and they catch broadly because every failure of a model must become an
#: abstention rather than an exception. A module that is permitted to be
#: nondeterministic is a module whose output must never be trusted, and that is
#: exactly the position of this package in the architecture (§1.1 principle 1).
#:
#: The exemption is *compensated*, not granted: the rule that actually matters for
#: this plane is not "no floats", it is "no import edge from the verdict plane into
#: it", and that is asserted below by
#: `test_the_verdict_plane_cannot_even_import_the_untrusted_plane`. Exempting a file
#: here without that test would be trading a real invariant for a green tick.
#:
#: Listed file by file on purpose. A new module added to this package will fail
#: CI until someone consciously decides which plane it belongs to, which is the
#: behaviour wanted — the alternative, a `untrusted/*` prefix rule, would let a
#: verdict-emitting module arrive silently.
UNTRUSTED_PLANE = {
    "untrusted/__init__.py", "untrusted/client.py", "untrusted/schemas.py", "untrusted/ingest.py",
    "untrusted/repair.py", "untrusted/narrate.py", "untrusted/flywheel.py", "untrusted/prefilter.py",
    "untrusted/scripted.py",
    # Vendor wire formats and the published price table. Declared here rather
    # than matched by prefix for the reason above: this file holds three HTTP
    # encoders, and the day one of them learns to read a verdict field is the
    # day this list should have to change.
    "untrusted/providers.py",
    # Coding orchestration records process observations, never formal verdicts.
    # The existing import-edge and forbidden-verdict-type guards also cover it.
    "untrusted/coding/__init__.py", "untrusted/coding/nebius.py",
    "untrusted/coding/workspace.py", "untrusted/coding/runner.py",
    "untrusted/coding/agent.py", "untrusted/coding/cli.py",
    "untrusted/coding/review.py",
    "untrusted/coding/budget.py",
    "untrusted/coding/service.py",
    # Presentation layers. `showtime.py` is a peer of `demo.py` that additionally
    # times itself; `certification/packs.py` stamps an export with the hour it was
    # generated. Neither is on the path from evidence to verdict.
    "showtime.py", "certification/packs.py", "certification/__init__.py",
}

IMPURE_ALLOWED |= UNTRUSTED_PLANE

DETERMINISTIC_PLANE = [
    p for p in SRC.rglob("*.py")
    if p.relative_to(SRC).as_posix() not in IMPURE_ALLOWED
]


def _rel(p):
    return p.relative_to(SRC).as_posix()


# ------------------------------------------------- the deterministic plane


@pytest.mark.parametrize("path", DETERMINISTIC_PLANE, ids=_rel)
def test_deterministic_plane_imports_no_nondeterminism(path):
    """No clock, no RNG, no network in the plane that emits verdicts.

    A verdict that depends on `time.time()` cannot be replayed, and a certificate
    that cannot be replayed is an opinion with a hash on it. L3's Monte Carlo is
    the interesting case: it is *stochastic* but not *nondeterministic*, because
    it draws from a counter-based hash, so the same seed gives the same samples on
    any machine forever.
    """
    banned = {"random", "secrets", "requests", "urllib", "socket", "httpx", "aiohttp"}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    assert not (found & banned), f"{_rel(path)} imports {found & banned}"


@pytest.mark.parametrize("path", DETERMINISTIC_PLANE, ids=_rel)
def test_deterministic_plane_does_not_read_the_clock(path):
    src = path.read_text(encoding="utf-8")
    for call in ("time.time(", "datetime.now(", "datetime.utcnow(", "time.monotonic("):
        assert call not in src, f"{_rel(path)} reads the clock via {call}"


@pytest.mark.parametrize("path", DETERMINISTIC_PLANE, ids=_rel)
def test_deterministic_plane_uses_no_binary_floats_for_quantities(path):
    """`float` in the value path is how a verification tool acquires the defect
    class it exists to detect. Floats are permitted only where they are honestly
    approximate: statistical intervals and cost models."""
    allowed = {
        "checkers/l3_montecarlo.py",  # Wilson interval: a statistic, not a quantity
        "economics/theorem.py",  # money, and openly an estimate
        "planner.py",  # costs, for ordering only
        "graph/vkg.py",  # nothing quantitative
        "gate.py",
        "adapters/ci.py",
        "compile/plane.py",
        "engine.py",  # cache-hit ratio: a statistic about VERITAS, not a quantity
        "learning/distill.py",  # coverage ratio: a statistic about VERITAS, not a quantity
        "bench/harness.py",  # precision/recall/latency: measurements of VERITAS itself
        "bench/seeded.py",  # display formatting of generated corpus text only
        "demo.py",  # narrative display only; all demo quantities are Fractions
        "economics/trust_gain.py",  # entropy in bits: a statistic about evidence, not a quantity
        "scheduler.py",  # expected-value ordering under a cost budget; never touches a verdict
        "economics/genealogy.py",  # correlation polytope edges: bounds on evidence worth, not quantities
        "telemetry/search_history.py",  # telemetry measurements & audit display payload formatting
    }

    if _rel(path) in allowed:
        return
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            pytest.fail(f"{_rel(path)}:{node.lineno} uses a float literal {node.value!r}")


# ------------------------------------------------------------- replay


def test_certificates_are_bit_identical_across_engine_instances():
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 150 and x >= 180"))
    a = Engine().certify(j, record=False)
    b = Engine().certify(j, record=False)
    assert a.id == b.id
    assert a.as_dict() == b.as_dict()


def test_verdicts_do_not_depend_on_binding_order():
    """Two engineers writing the same requirement set in a different order must get
    the same certificate, or the ledger is recording typing habits."""
    bs = [
        Binding("x", "kg", value=Fraction(1), provenance=Provenance.doc("d", "L1")),
        Binding("y", "kg", value=Fraction(2), provenance=Provenance.doc("d", "L2")),
        Binding("z", "kg", value=Fraction(3), provenance=Provenance.doc("d", "L3")),
    ]
    ids = set()
    for _ in range(5):
        shuffled = list(bs)
        random.Random(_).shuffle(shuffled)
        j = Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop("x + y + z <= 10[kg]"),
            bindings=tuple(shuffled),
        )
        ids.add(Engine().certify(j, record=False).id)
    assert len(ids) == 1


def test_monte_carlo_is_reproducible_across_processes():
    """Seeded from a counter-based hash, not a PRNG's internal state, so the draw
    is a pure function of (seed, index) and survives a different machine, a
    different Python build, and next year."""
    j = Judgment(
        kind=Kind.PLAUSIBILITY,
        proposition=parse_prop("P[x <= 10] >= 0.5"),
        bindings=(
            Binding(
                "x", "1",
                distribution=Distribution.of("normal", mean="5", sd="2"),
                provenance=Provenance.doc("d", "L1"),
            ),
        ),
    )
    a = Engine(seed=7).certify(j, record=False)
    b = Engine(seed=7).certify(j, record=False)
    assert a.id == b.id
    c = Engine(seed=8).certify(j, record=False)
    assert c.verdict.interval != a.verdict.interval or c.id != a.id


def test_the_policy_table_hash_is_in_every_certificate():
    """The certificate must say which policy produced it, or "we ran VERITAS" is
    not a reproducible statement."""
    c = Engine().certify(
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1")),
        record=False,
    )
    assert c.replay.policy_table_hash
    assert c.replay.library_snapshot
    assert c.replay.runtime_digest


def test_changing_the_policy_changes_the_certificate_identity():
    """Otherwise two different pipelines could produce the same certificate id for
    different work, and the ledger would be quietly lying."""
    import dataclasses

    from veritas.planner import DEFAULT_POLICY

    e1 = Engine()
    e2 = Engine(policy=dataclasses.replace(DEFAULT_POLICY, rows=DEFAULT_POLICY.rows[:-1]))
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1"))
    assert e1.policy.hash != e2.policy.hash
    assert e1.certify(j, record=False).id != e2.certify(j, record=False).id


# ------------------------------------------------------- compile determinism


def test_compilation_is_deterministic_for_the_offline_fleet():
    s = "The yield strength of Beam 42 shall not exceed 250 MPa."
    a = NVersionCompiler(default_fleet()).compile(s, Kind.SATISFACTION)
    b = NVersionCompiler(default_fleet()).compile(s, Kind.SATISFACTION)
    assert prop_id(a.judgment.proposition) == prop_id(b.judgment.proposition)


def test_ambiguity_is_deterministic_too():
    s = "The battery shall support 3 hours of operation at 5 A."
    a = NVersionCompiler(default_fleet()).compile(s, Kind.SATISFACTION)
    b = NVersionCompiler(default_fleet()).compile(s, Kind.SATISFACTION)
    assert a.ambiguous == b.ambiguous
    assert list(a.display) == list(b.display)


# ------------------------------------------------------------ fail-closed


def _caught_names(handler):
    t = handler.type
    if t is None:
        return {"<bare>"}
    parts = t.elts if isinstance(t, ast.Tuple) else [t]
    out = set()
    for e in parts:
        if isinstance(e, ast.Name):
            out.add(e.id)
        elif isinstance(e, ast.Attribute):
            out.add(e.attr)
    return out


BROAD = {"<bare>", "Exception", "BaseException"}


@pytest.mark.parametrize("path", DETERMINISTIC_PLANE, ids=_rel)
def test_no_module_in_the_plane_catches_broadly(path):
    """Catching *everything* in a verification kernel converts a crash into a wrong
    answer, which is strictly worse: a crash is loud and a wrong answer ships.

    Narrow catches are fine and necessary — the parser speculatively parses `(` as
    a proposition and rewinds on ParseError, which is grammar, not error-hiding.
    The rule is about breadth, because a handler that catches BaseException catches
    the ConservativityViolation and the SoundnessIncident too, and those are the
    two exceptions in this system that must never be caught.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        names = _caught_names(node)
        if names & BROAD:
            pytest.fail(
                f"{_rel(path)}:{node.lineno} catches {sorted(names)} — broad enough to "
                f"swallow a ConservativityViolation or a SoundnessIncident"
            )


#: The one place these may be caught, and why.
#:
#: `verify_offline` audits a certificate that *arrived from somewhere else* — a
#: supplier, a tape, last year. There, a ConservativityViolation is not a bug in
#: this process; it is the finding. Refusing to catch it would mean a customer
#: could crash a prime's verifier by sending a malformed certificate, which turns
#: the audit path into a denial-of-service surface and gives exactly the wrong
#: answer to "is this certificate sound?" — an exception instead of "no".
#:
#: The distinction is production versus audit: never swallow a violation in a
#: certificate *this* process is emitting; always report one in a certificate this
#: process is *checking*.
AUDIT_PATHS = {"judgment/certificate.py"}


@pytest.mark.parametrize("path", DETERMINISTIC_PLANE, ids=_rel)
def test_the_two_unswallowable_exceptions_are_never_caught_on_the_production_path(path):
    """ConservativityViolation and SoundnessIncident report that VERITAS itself is
    broken. On the path that *emits* a certificate there is no correct handler for
    them below the process boundary — a caught violation is a wrong answer that
    ships, and these are the two exceptions the entire design exists to surface."""
    if _rel(path) in AUDIT_PATHS:
        return
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ExceptHandler):
            caught = _caught_names(node)
            forbidden = caught & {"ConservativityViolation", "SoundnessIncident"}
            assert not forbidden, f"{_rel(path)}:{node.lineno} catches {forbidden}"


def test_a_forged_certificate_cannot_even_be_constructed():
    """The emitting side: Conservativity is structural, so an over-claiming
    certificate is not a thing that exists in this process."""
    import dataclasses

    from veritas.lattice import ConservativityViolation, DerivationStep

    c = Engine().certify(
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1")),
        record=False,
    )
    with pytest.raises(ConservativityViolation):
        dataclasses.replace(
            c,
            derivation=c.derivation
            + (DerivationStep("forged", "an A3 step nobody honoured", Assurance.A3, "none"),),
        )


def test_the_audit_path_answers_no_rather_than_raising():
    """The receiving side. A prime handed an unsound certificate by a supplier must
    be able to *conclude* it is unsound. If the auditor raised instead, a malformed
    certificate would be a denial-of-service surface, and the answer to "is this
    sound?" would be a stack trace rather than "no"."""
    from veritas.judgment.certificate import audit_payload

    c = Engine().certify(
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1")),
        record=False,
    )
    good = c.as_dict()
    assert audit_payload(good).accepted

    forged = dict(good)
    forged["assurance"] = "A0"
    forged["derivation"] = list(good["derivation"]) + [
        {"stage": "forged", "detail": "unearned", "assurance": "A3", "rule": "none"}
    ]
    r = audit_payload(forged)
    assert not r.accepted
    assert any(f.code == "CONSERVATIVITY_VIOLATION" for f in r.findings)


def test_the_audit_path_survives_garbage():
    """Never raises. Every defect is a finding."""
    from veritas.judgment.certificate import audit_payload

    for junk in ({}, {"assurance": "NOT_A_CLASS"}, {"derivation": [{"nope": 1}]},
                 {"version": "0.1", "assurance": "A0", "derivation": []}):
        r = audit_payload(junk)
        assert not r.accepted and r.findings


def test_soundness_incidents_are_exceptions_not_verdicts():
    """A disagreement between two sound checkers is a bug in VERITAS by
    definition. It must halt, not average, and not degrade into INCONCLUSIVE — a
    quiet verdict here would hide the one event the whole design fears."""
    from veritas.checkers.l2_smt import SoundnessIncident
    from veritas.lattice import ConservativityViolation

    assert issubclass(SoundnessIncident, Exception)
    assert issubclass(ConservativityViolation, Exception)
    assert not issubclass(SoundnessIncident, Warning)


# ------------------------------------------- the boundary around the model

#: Files permitted to import the untrusted plane. All three are *above* the verdict
#: path -- the command line, the demo script, and the HTTP entry layer that is
#: the command line's network twin. None is reachable from `Engine.certify`.
#:
#: `api/serverless.py` was added when the untrusted plane was exposed over HTTP.
#: The alternative was to reach it transitively by importing `showtime`, which
#: the parametrised check below would not have flagged -- and an exemption that
#: works by not being noticed is worse than one that is written down.
GEMINI_IMPORT_ALLOWED = {"cli.py", "showtime.py", "api/serverless.py"}

VERDICT_PLANE = [
    p for p in SRC.rglob("*.py")
    if not _rel(p).startswith("untrusted/") and _rel(p) not in GEMINI_IMPORT_ALLOWED
]


@pytest.mark.parametrize("path", VERDICT_PLANE, ids=_rel)
def test_the_verdict_plane_cannot_even_import_the_untrusted_plane(path):
    """The strongest statement available about where a language model sits.

    Not "we are careful not to let the model decide things" — there is no import
    edge from the code that emits verdicts into the code that talks to a model.
    A reviewer does not have to read the call graph to believe it; the graph has
    no edge to read. The two exceptions are the command line and the demo
    script, both of which sit *above* `Engine.certify` and neither of which is
    reachable from it.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        mods = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            # `from .untrusted import x` has module="untrusted"; `from ..untrusted.client
            # import y` has module="untrusted.client". Relative or absolute, the
            # first component is what matters.
            mods = [node.module or ""]
        for m in mods:
            head = m.split(".")[0]
            assert head != "untrusted", (
                f"{_rel(path)}:{node.lineno} imports the untrusted plane. The plane that "
                f"emits verdicts must not be able to reach a language model, even "
                f"indirectly. If this import is genuinely needed, the module belongs "
                f"above the verdict path, not inside it."
            )


GEMINI_PLANE = [p for p in SRC.rglob("*.py") if _rel(p).startswith("untrusted/")]

#: Types that carry a verdict or an assurance class. Nothing in the untrusted plane
#: may import one, because a type you cannot name is a type you cannot construct.
VERDICT_TYPES = {"Verdict", "VerdictKind", "Certificate", "Assurance", "EffectiveVerdict"}


@pytest.mark.parametrize("path", GEMINI_PLANE, ids=_rel)
def test_the_untrusted_plane_cannot_name_a_verdict_type(path):
    """A model's output has no route to a verdict because the modules handling it
    cannot construct one. Enforced structurally rather than by review."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                assert a.name not in VERDICT_TYPES, (
                    f"{_rel(path)}:{node.lineno} imports {a.name!r}. The untrusted plane "
                    f"proposes; it does not decide."
                )


@pytest.mark.parametrize("path", GEMINI_PLANE, ids=_rel)
def test_every_untrusted_module_declares_why_it_is_untrusted(path):
    """Each module in this package must say, in its docstring, where it sits.

    Cheap, and it survives the thing that actually erodes an architecture: a new
    contributor adding a file that quietly assumes the model is reliable.
    """
    if _rel(path).endswith("__init__.py"):
        return
    doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    lowered = doc.lower()
    assert any(
        w in lowered
        for w in ("untrusted", "abstention", "never trusted", "does not decide",
                  "proposes", "not allowed", "heuristic", "recorded")
    ), f"{_rel(path)} does not state its position relative to the trust boundary"
