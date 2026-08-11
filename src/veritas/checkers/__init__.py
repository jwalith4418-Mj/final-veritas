"""The checker fleet with declared soundness classes. ARCHITECTURE §6.3."""
from .base import CheckRequest, Checker, REGISTRY, register
from . import l0_units, l1_interval, l2_smt, l3_montecarlo, l4_library, l5_artifact  # noqa: F401

__all__ = ["REGISTRY", "CheckRequest", "Checker", "register"]
