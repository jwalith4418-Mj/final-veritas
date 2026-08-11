"""
VERITAS — the judgment plane.

    Trust is conserved.

One invariant (Conservativity, `lattice.py`), one primitive (the judgment,
`judgment/model.py`), one intermediate representation with a denotational
semantics (CEL-V, `celv/`), and one honest boundary: the translation from natural
language to formal representation is outside the soundness boundary by
construction, and every certificate says so.

See ARCHITECTURE.md.
"""

__version__ = "6.0.0"

from .celv import parse_prop, prop_id, render_prop
from .compile import NVersionCompiler, attest, default_fleet
from .engine import Engine
from .gate import ADVISORY, DEFAULT as GATE_DEFAULT, STRICT, GatePolicy, GateRefusal, JudgmentGate
from .graph import VKG, ObligationSchema, Ontology, obligations
from .judgment import Binding, Distribution, Judgment, Kind, Provenance, Verdict
from .judgment.certificate import AuditResult, Certificate, audit_payload, verify_offline
from .judgment.ledger import Ledger, verify_inclusion
from .lattice import Assurance, Support, VerdictKind
from .planner import DEFAULT_POLICY, plan

__all__ = [
    "ADVISORY",
    "DEFAULT_POLICY",
    "GATE_DEFAULT",
    "STRICT",
    "VKG",
    "Assurance",
    "AuditResult",
    "Binding",
    "Certificate",
    "Distribution",
    "Engine",
    "GatePolicy",
    "GateRefusal",
    "Judgment",
    "JudgmentGate",
    "Kind",
    "Ledger",
    "NVersionCompiler",
    "ObligationSchema",
    "Ontology",
    "Provenance",
    "Support",
    "Verdict",
    "VerdictKind",
    "__version__",
    "attest",
    "audit_payload",
    "default_fleet",
    "obligations",
    "parse_prop",
    "plan",
    "prop_id",
    "render_prop",
    "verify_inclusion",
    "verify_offline",
]
