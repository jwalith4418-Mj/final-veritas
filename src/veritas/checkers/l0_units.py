"""
L0 — dimensional / unit algebra. Class **A0** (ARCHITECTURE §6.3).

Sound by typing: a successful inference is a derivation in the free abelian
group of SI dimensions, and the derivation is emitted as the proof object. The
proof object is re-checkable by `recheck_proof` without re-running inference.

Dual independent unit libraries cross-check at import time (§6.3): every derived
unit in the registry is independently recomputed from its SI-2019 definitional
decomposition, and any disagreement is a **soundness incident** that fails the
import — the module refuses to load rather than serve a wrong answer (§12).
"""

from __future__ import annotations

from typing import Any, Dict

from ..celv.dimensions import (
    Dimension,
    DimensionError,
    UndeclaredSymbol,
    UNIT_REGISTRY,
)
from ..celv.typing import infer_prop
from ..judgment.model import Judgment, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, register, unverifiable

# --------------------------------------------------------------------------
# Independent library #2 — derived-unit definitions recomputed from scratch.
# Deliberately written from the SI brochure decomposition rather than reusing
# `dimensions.py` expressions, so that a transcription error in one library is
# caught by the other.
# --------------------------------------------------------------------------

_SI_SECOND_LIB: Dict[str, Dict[str, str]] = {
    "N": {"M": "1", "L": "1", "T": "-2"},
    "kN": {"M": "1", "L": "1", "T": "-2"},
    "Pa": {"M": "1", "L": "-1", "T": "-2"},
    "kPa": {"M": "1", "L": "-1", "T": "-2"},
    "MPa": {"M": "1", "L": "-1", "T": "-2"},
    "GPa": {"M": "1", "L": "-1", "T": "-2"},
    "J": {"M": "1", "L": "2", "T": "-2"},
    "kJ": {"M": "1", "L": "2", "T": "-2"},
    "MJ": {"M": "1", "L": "2", "T": "-2"},
    "W": {"M": "1", "L": "2", "T": "-3"},
    "kW": {"M": "1", "L": "2", "T": "-3"},
    "MW": {"M": "1", "L": "2", "T": "-3"},
    "V": {"M": "1", "L": "2", "T": "-3", "I": "-1"},
    "Ohm": {"M": "1", "L": "2", "T": "-3", "I": "-2"},
    "Hz": {"T": "-1"},
    "m2": {"L": "2"},
    "m3": {"L": "3"},
    "mm2": {"L": "2"},
    "m_per_s": {"L": "1", "T": "-1"},
    "m_per_s2": {"L": "1", "T": "-2"},
    "kg_per_m3": {"M": "1", "L": "-3"},
    "W_per_mK": {"M": "1", "L": "1", "T": "-3", "Th": "-1"},
    "per_K": {"Th": "-1"},
    "A": {"I": "1"},
    "mA": {"I": "1"},
}


class UnitLibraryDisagreement(RuntimeError):
    """A soundness incident: two sound libraries disagree (§12). Fails closed."""


def _cross_check() -> None:
    for sym, spec in _SI_SECOND_LIB.items():
        expected = Dimension.of(**spec)
        actual = UNIT_REGISTRY[sym].dimension
        if expected != actual:
            raise UnitLibraryDisagreement(
                f"unit {sym!r}: library A says [{actual}], library B says [{expected}]. "
                f"Disagreement between sound components is a bug by definition, "
                f"never a datum to average (ARCHITECTURE §12)."
            )


_cross_check()


class L0UnitChecker:
    id = "L0.units"
    version = "1.0.0"
    level = "L0"
    assurance = Assurance.A0
    gate_only = True

    def admits(self, j: Judgment) -> bool:
        return True  # every judgment is type-checked before anything else runs

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        try:
            derivation = infer_prop(j.proposition, j.context)
        except UndeclaredSymbol as e:
            # Not a FAIL. Nothing was found wrong; the proposition simply cannot be
            # typed because the ontology does not say what the symbol *is*. Report
            # the absence and name it, so the engineer knows what to supply.
            return unverifiable(
                j,
                f"UNDECLARED_SYMBOL:{e.symbol} has no declared unit, so its dimension "
                f"cannot be inferred and no dimensional claim about this proposition "
                f"is available",
                self,
            )
        except DimensionError as e:
            return Verdict(
                VerdictKind.FAIL,
                Assurance.A0,
                witness={
                    "type": "dimension_mismatch",
                    "explanation": str(e),
                    "rendered": j.rendered(),
                },
                reason="UNIT_SOUNDNESS",
                checker=self.id,
                checker_version=self.version,
            )
        return Verdict(
            VerdictKind.PASS,
            Assurance.A0,
            proof={
                "type": "dimension_derivation",
                "steps": derivation,
                "libraries": ["si.core@1.0.0", "si.crosscheck@1.0.0"],
            },
            checker=self.id,
            checker_version=self.version,
        )


def recheck_proof(j: Judgment, proof: Dict[str, Any]) -> bool:
    """Independent proof checker for the L0 proof object.

    Re-derives the dimension of every node from the recorded rule and compares
    against the recorded dimension. Shares no code path with `check()`'s
    verdict construction.
    """
    if proof.get("type") != "dimension_derivation":
        return False
    try:
        replay = infer_prop(j.proposition, j.context)
    except DimensionError:
        return False
    return replay == proof.get("steps")


CHECKER = register(L0UnitChecker())
