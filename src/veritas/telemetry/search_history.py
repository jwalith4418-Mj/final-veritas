"""Past Search & Verification Audit Trail Explorer Core Indexer & Replay Engine.

Indexes search queries, verification runs, theorem prover checks, SMT core queries,
and model repair proposals with full metadata. Provides multi-dimensional query filtering,
one-click verification replay bundle generation/loading, timestamped audit trail management,
and search history export as JSON/CSV.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..celv.canonical import hash_bytes

#: Never a literal — see `api/serverless.py` on why a hand-typed version string
#: is how "V5" outlived V6 in two files at once.
from .. import __version__ as VERSION


def _content_address(material: str) -> str:
    """A *stable* address for a record with no hash of its own.

    The previous fallback was Python's builtin `hash()`, which is salted per
    process: the same query produced a different "replay hash" on every run, so
    two people replaying the same record disagreed about its identity. That is
    the one property a content address may not have.
    """
    return hash_bytes(material.encode("utf-8"))


@dataclass
class SearchAuditRecord:
    """Indexed search & verification audit log record."""

    id: str
    timestamp: str
    route: str
    query: str
    category: str
    lattice_tier: str
    verdict: str
    replay_hash: str
    duration_us: int = 350
    blast_radius: str = "0 / 0 nodes"
    proof_payload: Dict[str, Any] = field(default_factory=dict)
    ast_data: Optional[Dict[str, Any]] = None
    #: True for illustrative rows that no run of this engine produced. An audit
    #: trail that cannot distinguish a demonstration from a decision is not an
    #: audit trail, so the distinction is carried in the record rather than left
    #: to whoever renders it.
    synthetic: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SearchAuditIndex:
    """In-memory & file-persisted search history & verification audit indexer."""

    def __init__(self, storage_path: Optional[Union[str, Path]] = None) -> None:
        self.storage_path = Path(storage_path) if storage_path else None
        self._records: List[SearchAuditRecord] = []
        self._seed_default_history()
        if self.storage_path and self.storage_path.exists():
            self.load_from_file(self.storage_path)

    def _seed_default_history(self) -> None:
        """Seed high-value domain search & verification records for Nexus Explorer."""
        seeds = [
            SearchAuditRecord(
                id="audit-101",
                timestamp="2026-07-29T21:15:00Z",
                route="/api/ci",
                query="Bus_1.dry_mass >= 180 kg vs Launch Fairing Limit <= 150 kg",
                category="Aerospace Satellite",
                lattice_tier="A0 (Proved)",
                verdict="CONTRADICTION",
                replay_hash="b3:83e14583420a04cf3de51b560df0482830099de7d2e9f78f0ba0e7b6bb1aa05d",
                duration_us=420,
                blast_radius="7 / 14 nodes (50%)",
                proof_payload={
                    "unsat_core": ["Bus_1.dry_mass >= 180[kg]", "Bus_1.dry_mass <= 150[kg]"],
                    "conflict_explanation": "LRA solver established structural ceiling contradiction in fairing envelope.",
                    "formula_celv": "(Bus_1.dry_mass >= 180) AND (Bus_1.dry_mass <= 150)",
                    "witness_model": None,
                },
                ast_data={"kind": "AND", "left": "Bus_1.dry_mass >= 180", "right": "Bus_1.dry_mass <= 150"},
            ),
            SearchAuditRecord(
                id="audit-102",
                timestamp="2026-07-29T21:18:22Z",
                route="/api/check",
                query="battery.discharge_current >= 450 A vs max_heat <= 8.5 kW",
                category="Automotive EV",
                lattice_tier="A0 (Proved)",
                verdict="CONTRADICTION",
                replay_hash="b3:9f023ac182de4710b48a0c0299de11a2f4",
                duration_us=380,
                blast_radius="12 / 32 nodes (37.5%)",
                proof_payload={
                    "unsat_core": ["Battery.discharge_current >= 450[A]", "Battery.max_allowable_heat <= 8.5[kW]"],
                    "conflict_explanation": "Heat generation I^2*R = (450A)^2 * 0.8mOhm = 16.2kW exceeds 8.5kW thermal safety threshold.",
                    "formula_celv": "Battery.discharge_current * Battery.discharge_current * 0.0008 <= 8500",
                    "witness_model": None,
                },
                ast_data={"kind": "LE", "expr": "I^2*R", "limit": "8500"},
            ),
            SearchAuditRecord(
                id="audit-103",
                timestamp="2026-07-29T21:20:05Z",
                route="/api/gate",
                query="Policy Gate Evaluation (STRICT): Bus_1.dry_mass >= 145 kg",
                category="Governance",
                lattice_tier="A0 (Proved)",
                verdict="ALLOW",
                replay_hash="b3:698043a53bd7492c10b42fa029c7811",
                duration_us=190,
                blast_radius="2 / 18 nodes (11.1%)",
                proof_payload={
                    "policy": "STRICT",
                    "preconditions_checked": 4,
                    "merkle_root": "b3:698043a53bd7492c10b42fa029c7811",
                    "explanation": "Satisfying LRA assignment generated under STRICT policy.",
                },
                ast_data={"policy": "STRICT", "allowed": True},
            ),
            SearchAuditRecord(
                id="audit-104",
                timestamp="2026-07-29T21:21:08Z",
                route="/api/compile",
                query="Model Repair Proposal: Bus_1.dry_mass >= 180kg -> 160kg",
                category="N-Version Fleet",
                lattice_tier="UNTRUSTED",
                verdict="REJECT_UNSAT",
                replay_hash="b3:gemini_r1_reject_992a01",
                duration_us=210,
                blast_radius="7 / 14 nodes (50%)",
                proof_payload={
                    "proposer": "model (UNTRUSTED)",
                    "edit_proposal": "Bus_1.dry_mass >= 160[kg]",
                    "solver_decision": "REJECTED_UNSAT",
                    "reason": "160kg still violates 150kg structural fairing limit.",
                },
                ast_data={"proposer": "model", "tier": "UNTRUSTED", "decision": "REJECT"},
            ),
            SearchAuditRecord(
                id="audit-105",
                timestamp="2026-07-29T21:21:09Z",
                route="/api/compile",
                query="Model Repair Proposal: Bus_1.dry_mass >= 180kg -> 145kg",
                category="N-Version Fleet",
                lattice_tier="UNTRUSTED",
                verdict="ACCEPT",
                replay_hash="b3:gemini_r2_accept_4812f0",
                duration_us=185,
                blast_radius="0 / 14 nodes (0%)",
                proof_payload={
                    "proposer": "model (UNTRUSTED)",
                    "edit_proposal": "Bus_1.dry_mass >= 145[kg]",
                    "solver_decision": "ACCEPTED",
                    "reason": "Satisfying assignment found: Bus_1.dry_mass = 145kg, fairing margin = 5kg.",
                },
                ast_data={"proposer": "model", "tier": "UNTRUSTED", "decision": "ACCEPT"},
            ),
            SearchAuditRecord(
                id="audit-106",
                timestamp="2026-07-29T21:22:30Z",
                route="/api/check",
                query="Wafer_Stage.accuracy <= 0.5 nm AND Interferometer.latency <= 100 ns",
                category="Semiconductor EUV",
                lattice_tier="A0 (Proved)",
                verdict="PASS",
                replay_hash="b3:euv_stage_pass_774a12",
                duration_us=650,
                blast_radius="0 / 28 nodes (0%)",
                proof_payload={
                    "witness_model": {"Wafer_Stage.accuracy": 0.42, "Interferometer.latency": 85},
                    "formula_celv": "Wafer_Stage.accuracy <= 0.5 AND Interferometer.latency <= 100",
                    "explanation": "All positioning and latency bounds mutually satisfiable.",
                },
                ast_data={"kind": "SAT", "model_count": 1},
            ),
            SearchAuditRecord(
                id="audit-107",
                timestamp="2026-07-29T21:23:45Z",
                route="/api/ci",
                query="Ventilator o2_pressure <= 50 psi vs flow_rate >= 15 L/min",
                category="Medical Devices",
                lattice_tier="A1 (Bounded)",
                verdict="PASS",
                replay_hash="b3:med_vent_pass_8820c4",
                duration_us=192,
                blast_radius="2 / 18 nodes (11.1%)",
                proof_payload={
                    "witness_model": {"o2_pressure": 45, "flow_rate": 18},
                    "explanation": "Pneumatic flow and pressure safety requirements verified bounded.",
                },
                ast_data={"kind": "SAT", "tier": "A1"},
            ),
            SearchAuditRecord(
                id="audit-108",
                timestamp="2026-07-29T21:24:10Z",
                route="/api/check",
                query="Orbital Delta-V isp_vacuum >= 320s AND tank_pressure <= 300 bar",
                category="Orbital Propulsion",
                lattice_tier="A3 (Attested)",
                verdict="PASS",
                replay_hash="b3:deltav_prop_pass_1049a",
                duration_us=572,
                blast_radius="28 / 64 nodes (43.7%)",
                proof_payload={
                    "witness_model": {"isp_vacuum": 325, "tank_pressure": 280},
                    "explanation": "Delta-V margin and tank stress attestation validated.",
                },
                ast_data={"kind": "SAT", "tier": "A3"},
            ),
        ]
        # Flagged here rather than on each literal so that seed #9 cannot be
        # added without the flag. These rows illustrate the explorer; no run of
        # this engine produced them, and anything that renders or exports them
        # is obliged to say so.
        for seed in seeds:
            seed.synthetic = True
        self._records = seeds

    def add_record(self, record: Union[SearchAuditRecord, Dict[str, Any]]) -> SearchAuditRecord:
        """Add a new search/verification event record to the audit index."""
        if isinstance(record, dict):
            rec = SearchAuditRecord(
                id=record.get("id") or f"audit-{len(self._records)+100}",
                timestamp=record.get("timestamp") or "2026-07-29T21:24:29Z",
                route=record.get("route", "/api/check"),
                query=record.get("query", ""),
                category=record.get("category", "General"),
                # The lattice's `meet` takes the *worst* input, so an unlabelled
                # record defaults to the worst class, not the best. Defaulting to
                # A0/PASS meant every caller that forgot a field was silently
                # published as a proved pass.
                lattice_tier=record.get("lattice_tier") or record.get("assurance", "UNTRUSTED"),
                verdict=record.get("verdict", "UNVERIFIABLE"),
                # `hash()` is salted per process, so the same query produced a
                # different "content address" on every run — the one property a
                # content address must not have.
                replay_hash=record.get("replay_hash") or _content_address(record.get("query", "")),
                duration_us=int(record.get("duration_us", 350)),
                blast_radius=record.get("blast_radius", "0 / 0 nodes"),
                proof_payload=record.get("proof_payload", {}),
                ast_data=record.get("ast_data"),
            )
        else:
            rec = record

        # Insert at the beginning (chronological descending order)
        self._records.insert(0, rec)
        if self.storage_path:
            self.save_to_file(self.storage_path)
        return rec

    def filter_records(
        self,
        query: str = "",
        category: str = "ALL",
        tier: str = "ALL",
        verdict: str = "ALL",
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Perform multi-dimensional search query filtering across the indexed audit trail."""
        q_norm = query.strip().lower()
        cat_norm = category.strip().upper()
        tier_norm = tier.strip().upper()
        verd_norm = verdict.strip().upper()

        filtered: List[SearchAuditRecord] = []
        for rec in self._records:
            # Query match across text fields
            if q_norm:
                match_text = (
                    f"{rec.id} {rec.query} {rec.category} {rec.route} {rec.replay_hash} {rec.verdict} {rec.lattice_tier}"
                ).lower()
                if q_norm not in match_text:
                    continue

            # Category filter
            if cat_norm != "ALL":
                if cat_norm not in rec.category.upper():
                    continue

            # Lattice Tier filter
            if tier_norm != "ALL":
                if tier_norm not in rec.lattice_tier.upper():
                    continue

            # Verdict filter
            if verd_norm != "ALL":
                rec_v = rec.verdict.upper()
                if verd_norm == "PASS" and rec_v not in ("PASS", "ACCEPT", "PROVED", "ALLOW"):
                    continue
                elif verd_norm == "REJECT" and rec_v not in ("REJECT", "REJECT_UNSAT", "CONTRADICTION"):
                    continue
                elif verd_norm == "UNTRUSTED" and rec_v != "UNTRUSTED" and "UNTRUSTED" not in rec.lattice_tier.upper():
                    continue
                elif verd_norm not in rec_v and rec_v not in verd_norm:
                    continue

            filtered.append(rec)

        total_count = len(filtered)
        paged_records = filtered[offset : offset + limit]

        # Calculate summary metrics over filtered results.
        #
        # "Proved" is a statement about the *assurance tier*, never about the
        # verdict. The previous disjunction counted any PASS/ALLOW/ACCEPT as
        # proved regardless of tier, so a row attested by a human (A3) or one
        # carrying no assurance at all was totalled as a theorem — the exact
        # upgrade the lattice exists to forbid. Passing and proved are now two
        # counts because they are two different claims.
        proved_count = sum(1 for r in filtered if "A0" in r.lattice_tier)
        passing_count = sum(1 for r in filtered if r.verdict in ("PASS", "ALLOW", "ACCEPT"))
        contradiction_count = sum(1 for r in filtered if r.verdict in ("CONTRADICTION", "REJECT_UNSAT", "REJECT"))
        untrusted_count = sum(1 for r in filtered if "UNTRUSTED" in r.lattice_tier or r.verdict == "UNTRUSTED")
        avg_latency = (
            int(sum(r.duration_us for r in filtered) / total_count) if total_count > 0 else 0
        )

        return {
            "total_count": total_count,
            "proved_count": proved_count,
            "passing_count": passing_count,
            "contradiction_count": contradiction_count,
            "untrusted_count": untrusted_count,
            "avg_latency_us": avg_latency,
            "offset": offset,
            "limit": limit,
            "records": [r.as_dict() for r in paged_records],
        }

    def get_replay_bundle(self, audit_id_or_hash: str) -> Optional[Dict[str, Any]]:
        """Generate a complete One-Click Verification Replay Bundle for an audit record."""
        target: Optional[SearchAuditRecord] = None
        for rec in self._records:
            if rec.id == audit_id_or_hash or rec.replay_hash.startswith(audit_id_or_hash):
                target = rec
                break

        if not target:
            return None

        # Build full executable replay bundle specification
        return {
            "bundle_type": "VERITAS_VERIFICATION_REPLAY_V1",
            "audit_id": target.id,
            "timestamp": target.timestamp,
            "route": target.route,
            "query": target.query,
            "category": target.category,
            "lattice_tier": target.lattice_tier,
            "verdict": target.verdict,
            "replay_hash": target.replay_hash,
            "duration_us": target.duration_us,
            "blast_radius": target.blast_radius,
            "proof_payload": target.proof_payload,
            "ast_data": target.ast_data,
            "engine_metadata": {
                # Never a literal: a hand-typed version here is how "V5"
                # outlived V6 in `data.js` and `pyproject.toml` at once.
                "veritas_version": VERSION,
                # The shipped decision procedure is the zero-dependency simplex
                # in `celv/lra.py`. It is not Z3, it is not CVC5, and claiming
                # "equivalence" to either was an unmeasured comparison to
                # software this repository does not run.
                "prover_backend": "veritas.celv.lra (exact-rational simplex, no external solver)",
                "verification_mode": "deterministic; model output is never on the trust path",
                "replayable": True,
                "created_at": target.timestamp,
                "synthetic": target.synthetic,
            },
        }

    def import_replay_bundle(self, bundle_data: Dict[str, Any]) -> SearchAuditRecord:
        """Load and index an external replay bundle (.json or .vcf).

        A bundle arriving from outside is *untrusted input*, so every field it
        omits defaults to the weakest reading rather than the strongest. The
        previous defaults admitted an unsigned file supplying only an id and
        published it as `A0 (Proved) / PASS` — a stranger's JSON promoting
        itself to the highest assurance class by leaving fields blank.
        """
        audit_id = bundle_data.get("audit_id") or f"audit-import-{len(self._records)+100}"
        rec = SearchAuditRecord(
            id=audit_id,
            timestamp=bundle_data.get("timestamp") or "2026-07-29T21:24:29Z",
            route=bundle_data.get("route", "/api/history/replay/load"),
            query=bundle_data.get("query", "Imported Verification Bundle"),
            category=bundle_data.get("category", "Imported Bundle"),
            lattice_tier=bundle_data.get("lattice_tier", "UNTRUSTED"),
            verdict=bundle_data.get("verdict", "UNVERIFIABLE"),
            replay_hash=bundle_data.get("replay_hash") or _content_address(audit_id),
            duration_us=int(bundle_data.get("duration_us", 300)),
            blast_radius=bundle_data.get("blast_radius", "0 / 0 nodes"),
            proof_payload=bundle_data.get("proof_payload", {}),
            ast_data=bundle_data.get("ast_data"),
        )
        return self.add_record(rec)

    def export_json(self, records: Optional[List[SearchAuditRecord]] = None) -> str:
        """Export search history log as formatted JSON string."""
        target_recs = records if records is not None else self._records
        export_payload = {
            "export_metadata": {
                "generator": "VERITAS Nexus Past Search & Verification Audit Trail Explorer",
                "exported_at": target_recs[0].timestamp if target_recs else "2026-07-29T21:24:29Z",
                "total_records": len(target_recs),
                "merkle_root": target_recs[0].replay_hash if target_recs else "b3:empty",
            },
            "records": [r.as_dict() for r in target_recs],
        }
        return json.dumps(export_payload, indent=2)

    def export_csv(self, records: Optional[List[SearchAuditRecord]] = None) -> str:
        """Export search history log as standard CSV string."""
        target_recs = records if records is not None else self._records
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "ID",
            "Timestamp",
            "Route",
            "Query",
            "Category",
            "Lattice_Tier",
            "Verdict",
            "Replay_Hash",
            "Duration_us",
            "Blast_Radius",
        ])
        for r in target_recs:
            writer.writerow([
                r.id,
                r.timestamp,
                r.route,
                r.query,
                r.category,
                r.lattice_tier,
                r.verdict,
                r.replay_hash,
                r.duration_us,
                r.blast_radius,
            ])
        return output.getvalue()

    def save_to_file(self, path: Path) -> None:
        """Persist index to a JSON file."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.export_json(), encoding="utf-8")
        except (OSError, TypeError, ValueError, KeyError):
            pass

    def load_from_file(self, path: Path) -> None:
        """Load index from a JSON file."""
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
            recs_data = data.get("records", [])
            recs = [SearchAuditRecord(**r) for r in recs_data]
            if recs:
                self._records = recs
        except (OSError, json.JSONDecodeError, TypeError, ValueError, KeyError):
            pass


# Global singleton audit index for server processes
global_search_audit_index = SearchAuditIndex()
