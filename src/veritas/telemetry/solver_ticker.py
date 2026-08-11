"""Live Solver Execution Ticker & Event Feed.

Tracks and streams microsecond solver execution ticks across decision procedures
(L0 Units, L1 Interval, L2 SMT/QF_LRA minimal unsat core, L3 Monte Carlo, L4 Library, L5 Artifact).
"""

from __future__ import annotations

import enum
import time
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


class SolverState(str, enum.Enum):
    INIT = "INIT"
    PROPAGATING = "PROPAGATING"
    CHECKING_SAT = "CHECKING_SAT"
    CORE_EXTRACTION = "CORE_EXTRACTION"
    SOLVED_SAT = "SOLVED_SAT"
    SOLVED_UNSAT = "SOLVED_UNSAT"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"


@dataclass(frozen=True)
class SolverStepEvent:
    """Microsecond execution tick emitted during solver evaluation."""

    sequence_id: int
    solver_id: str
    checker_level: str  # "L0", "L1", "L2", "L3", "L4", "L5"
    solver_name: str
    proposition_expr: str
    state: SolverState
    step_number: int
    microsecond_timestamp: int
    step_latency_us: float
    clauses_evaluated: int
    active_bounds: Dict[str, str]
    unsat_core_size: int
    residual_error: float
    log_line: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "sequence_id": self.sequence_id,
            "solver_id": self.solver_id,
            "checker_level": self.checker_level,
            "solver_name": self.solver_name,
            "proposition_expr": self.proposition_expr,
            "state": self.state.value if isinstance(self.state, SolverState) else str(self.state),
            "step_number": self.step_number,
            "microsecond_timestamp": self.microsecond_timestamp,
            "step_latency_us": round(self.step_latency_us, 2),
            "clauses_evaluated": self.clauses_evaluated,
            "active_bounds": self.active_bounds,
            "unsat_core_size": self.unsat_core_size,
            "residual_error": round(self.residual_error, 6),
            "log_line": self.log_line,
        }


class SolverTicker:
    """Live solver execution ticker logging microsecond execution steps."""

    def __init__(self, max_history: int = 1_000) -> None:
        self.max_history = max_history
        self._lock = threading.Lock()
        self._sequence_counter = 0
        self._history: List[SolverStepEvent] = []
        self._subscribers: List[Callable[[SolverStepEvent], None]] = []

    def subscribe(self, callback: Callable[[SolverStepEvent], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[SolverStepEvent], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def emit_tick(
        self,
        solver_id: str,
        checker_level: str,
        solver_name: str,
        proposition_expr: str,
        state: SolverState,
        step_number: int,
        step_latency_us: float,
        clauses_evaluated: int = 0,
        active_bounds: Optional[Dict[str, str]] = None,
        unsat_core_size: int = 0,
        residual_error: float = 0.0,
        log_line: str = "",
    ) -> SolverStepEvent:
        """Emit a new solver execution step event to subscribers and history buffer."""
        now_us = time.time_ns() // 1_000

        with self._lock:
            self._sequence_counter += 1
            seq = self._sequence_counter

            event = SolverStepEvent(
                sequence_id=seq,
                solver_id=solver_id,
                checker_level=checker_level,
                solver_name=solver_name,
                proposition_expr=proposition_expr,
                state=state,
                step_number=step_number,
                microsecond_timestamp=now_us,
                step_latency_us=step_latency_us,
                clauses_evaluated=clauses_evaluated,
                active_bounds=active_bounds or {},
                unsat_core_size=unsat_core_size,
                residual_error=residual_error,
                log_line=log_line,
            )

            self._history.append(event)
            if len(self._history) > self.max_history:
                self._history.pop(0)

            subs = list(self._subscribers)

        for callback in subs:
            try:
                callback(event)
            except Exception:
                pass

        return event

    def get_recent_ticks(self, limit: int = 50) -> List[SolverStepEvent]:
        with self._lock:
            return list(self._history[-limit:])

    def clear(self) -> None:
        with self._lock:
            self._history.clear()


#: Shared global solver ticker instance
global_solver_ticker = SolverTicker()
