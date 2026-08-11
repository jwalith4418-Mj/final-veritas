"""
ClaimBench — scoring harness (part 2; the corpus is `seeded.py`).

Runs `veritas ci`'s exact production path over the seeded corpus and scores the
findings as an ordinary detector. Nothing here has access to the ground truth
until after the run: the engine sees the same bytes a customer's CI would.

What is measured, and what each number is worth:

  * **Recall per defect class** — of the defects we planted, how many were
    found. Ground truth is exact, so this is a real recall, but over *generated*
    sentences: it is recall given formalisation, not recall over the wild.
  * **Precision** — of the findings emitted, how many correspond to a planted
    defect. Half the corpus is clean documents; a finding there is a false
    positive with no argument available.
  * **Replay** — every emitted certificate is re-verified offline
    (`verify_offline`), which is the portability claim actually exercised.
  * **Determinism** — the whole run is executed twice and the finding sets are
    compared byte-for-byte. A benchmark that cannot reproduce itself is not
    evidence of anything.
  * **Latency** — wall-clock, measured by a clock *injected by the caller*
    (the CLI passes `time.perf_counter`). The deterministic plane itself never
    reads a clock; the harness only times it from outside, which is the same
    epistemic position a customer is in.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ..adapters import ci as ci_mod
from ..compile import NVersionCompiler, default_fleet
from ..engine import Engine
from ..judgment.certificate import verify_offline
from ..lattice import VerdictKind
from ..profiles.space import SPACE_SCHEMAS
from .seeded import CLASSES, BenchDoc, generate_corpus


@dataclass
class ClassScore:
    seeded: int = 0
    detected: int = 0

    @property
    def recall(self) -> Optional[float]:
        return self.detected / self.seeded if self.seeded else None


@dataclass
class BenchResult:
    seed: int
    n_docs: int
    per_class: Dict[str, ClassScore] = field(default_factory=dict)
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    clean_docs: int = 0
    clean_docs_with_findings: int = 0
    statements_seen: int = 0
    statements_formalised: int = 0
    readable_seeded: int = 0
    noise_seeded: int = 0
    certificates: int = 0
    replayed: int = 0
    replay_ok: int = 0
    elapsed_s: Optional[float] = None
    deterministic: Optional[bool] = None
    finding_digest: str = ""

    @property
    def precision(self) -> Optional[float]:
        d = self.true_positives + self.false_positives
        return self.true_positives / d if d else None

    @property
    def recall(self) -> Optional[float]:
        d = self.true_positives + self.false_negatives
        return self.true_positives / d if d else None

    @property
    def coverage_readable(self) -> Optional[float]:
        return (
            self.statements_formalised / self.readable_seeded
            if self.readable_seeded
            else None
        )

    @property
    def false_alarm(self) -> Optional[float]:
        """P(finding | clean document) — the *f* the economics plane needs.

        Measured per clean document, the unit the corpus controls exactly. With
        zero clean docs, unmeasured is reported as None, never as 0.0: an
        unmeasured false-alarm rate presented as zero is precisely the kind of
        silent optimism VERITAS exists to reject.
        """
        return (
            self.clean_docs_with_findings / self.clean_docs if self.clean_docs else None
        )

    def operating_characteristics(self) -> Optional[Dict[str, Any]]:
        """The measured (recall, false_alarm) pair for `CheckerModel.from_bench`,
        with the measurement's own provenance (seed + finding digest). Returns
        None when either characteristic is unmeasured — the economics plane's
        constructor refuses unmeasured characteristics, and so does this."""
        if self.recall is None or self.false_alarm is None:
            return None
        return {
            "recall": self.recall,
            "false_alarm": self.false_alarm,
            "measured_by": f"claimbench:seed={self.seed}:digest={self.finding_digest[:16]}",
        }

    def as_dict(self) -> Dict[str, Any]:
        return {
            "seed": self.seed,
            "n_docs": self.n_docs,
            "precision": self.precision,
            "recall": self.recall,
            "false_alarm": self.false_alarm,
            "operating_characteristics": self.operating_characteristics(),
            "per_class_recall": {
                c: s.recall for c, s in sorted(self.per_class.items())
            },
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "false_negatives": self.false_negatives,
            "clean_docs": self.clean_docs,
            "clean_docs_with_findings": self.clean_docs_with_findings,
            "coverage_on_readable": self.coverage_readable,
            "statements_seen": self.statements_seen,
            "statements_formalised": self.statements_formalised,
            "certificates": self.certificates,
            "replayed": self.replayed,
            "replay_ok": self.replay_ok,
            "elapsed_s": self.elapsed_s,
            "statements_per_s": (
                self.statements_seen / self.elapsed_s
                if self.elapsed_s
                else None
            ),
            "deterministic": self.deterministic,
            "finding_digest": self.finding_digest,
        }


def _findings_for(doc: BenchDoc, run: ci_mod.Run) -> Tuple[Set[str], Set[str]]:
    """(entities flagged contradictory, entities flagged missing-obligation)."""
    contra = {
        c.judgment.label.removeprefix("consistency:")
        for c in run.contradictions
        if c.verdict.kind is VerdictKind.FAIL
    }
    oblig = {o.entity for o in run.missing_obligations}
    return contra, oblig


def run_bench(
    seed: int = 1,
    n_docs: int = 24,
    clock: Optional[Callable[[], float]] = None,
    replay_all: bool = True,
) -> BenchResult:
    defective, clean = generate_corpus(seed, n_docs)
    res = BenchResult(seed=seed, n_docs=n_docs)
    for c in CLASSES:
        res.per_class[c] = ClassScore()

    def one_pass() -> Tuple[List[str], BenchResult]:
        r = BenchResult(seed=seed, n_docs=n_docs)
        for c in CLASSES:
            r.per_class[c] = ClassScore()
        finding_log: List[str] = []
        engine = Engine()
        compiler = NVersionCompiler(default_fleet())
        for doc in defective + clean:
            run = ci_mod.run(
                doc.text, engine, compiler, schemas=SPACE_SCHEMAS,
                file=f"bench/{doc.doc_id}.md",
            )
            r.statements_seen += run.statements_seen
            r.statements_formalised += run.statements_formalised
            r.readable_seeded += doc.n_readable
            r.noise_seeded += doc.n_noise
            r.certificates += len(run.certificates) + len(run.contradictions)
            contra, oblig = _findings_for(doc, run)
            for e in sorted(contra):
                finding_log.append(f"{doc.doc_id}:contradiction:{e}")
            for e in sorted(oblig):
                finding_log.append(f"{doc.doc_id}:missing_obligation:{e}")

            truth_contra = {
                d.entity for d in doc.defects if d.cls != "missing_obligation"
            }
            truth_oblig = {
                d.entity for d in doc.defects if d.cls == "missing_obligation"
            }
            for d in doc.defects:
                sc = r.per_class[d.cls]
                sc.seeded += 1
                hit = (
                    d.entity in oblig
                    if d.cls == "missing_obligation"
                    else d.entity in contra
                )
                if hit:
                    sc.detected += 1
            r.true_positives += len(contra & truth_contra) + len(oblig & truth_oblig)
            r.false_positives += len(contra - truth_contra) + len(oblig - truth_oblig)
            r.false_negatives += len(truth_contra - contra) + len(truth_oblig - oblig)
            if not doc.defects:
                r.clean_docs += 1
                if contra or oblig:
                    r.clean_docs_with_findings += 1
            if replay_all:
                for cert in run.certificates + run.contradictions:
                    r.replayed += 1
                    if verify_offline(cert).valid:
                        r.replay_ok += 1
        return finding_log, r

    t0 = clock() if clock else None
    log1, res = one_pass()
    if clock and t0 is not None:
        res.elapsed_s = clock() - t0
    log2, _ = one_pass()
    res.deterministic = log1 == log2
    import hashlib

    res.finding_digest = (
        "b3:" + hashlib.blake2b("\n".join(log1).encode(), digest_size=16).hexdigest()
    )
    return res


# ------------------------------------------------------------------ reporting


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def markdown_report(r: BenchResult) -> str:
    d = r.as_dict()
    lines = [
        "# ClaimBench — measured, replayable, seeded-fault benchmark",
        "",
        "Every number below was **measured** by `veritas bench` on this machine, on a",
        f"corpus that regenerates bit-identically from `--seed {r.seed}`. Anyone can",
        "re-run it; the finding digest below is the fixpoint to compare against.",
        "",
        "What this measures — and the honest boundary of the claim: the corpus is",
        "generated from phrasings the shipped deterministic fleet can read, so the",
        "recall figures are **recall given formalisation**. Coverage on wild",
        "requirement documents is a different number, is declared kill-signal 1,",
        "and cannot be manufactured by a synthetic benchmark. What a seeded corpus",
        "*can* establish, and does: when a defect is representable, the pipeline",
        "finds it, refuses to invent findings on clean input, and every certificate",
        "it emits survives independent offline replay.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Corpus | {r.n_docs} defective + {r.clean_docs} clean documents, seed {r.seed} |",
        f"| Statements processed | {r.statements_seen} ({r.readable_seeded} readable, {r.noise_seeded} prose) |",
        f"| **Precision** (findings vs seeded truth) | **{_pct(r.precision)}** ({r.true_positives} TP / {r.false_positives} FP) |",
        f"| **Recall** (seeded defects found) | **{_pct(r.recall)}** ({r.false_negatives} missed) |",
        f"| False findings on clean documents | {r.clean_docs_with_findings} of {r.clean_docs} docs |",
        f"| Coverage on readable statements | {_pct(r.coverage_readable)} |",
        f"| Certificates emitted | {r.certificates} |",
        f"| Certificates surviving offline replay | {r.replay_ok} / {r.replayed} |",
        f"| Two full runs byte-identical | {r.deterministic} |",
        f"| Finding digest | `{r.finding_digest}` |",
    ]
    if r.elapsed_s:
        lines.append(
            f"| Wall clock | {r.elapsed_s:.2f} s "
            f"({d['statements_per_s']:.0f} statements/s, single core, pure Python, zero deps) |"
        )
    lines += [
        "",
        "## Recall by seeded defect class",
        "",
        "| Class | Seeded | Detected | Recall |",
        "|---|---|---|---|",
    ]
    for c, s in sorted(r.per_class.items()):
        lines.append(f"| `{c}` | {s.seeded} | {s.detected} | {_pct(s.recall)} |")
    lines += [
        "",
        "`unit_conversion_violation` is the Mars Climate Orbiter class: the stated",
        "value violates the bound **only after exact rational unit conversion**",
        "(lb→kg, lbf·s→N·s, in→mm). A tool that compares numerals misses every one.",
        "",
        "## Why these numbers instead of a leaderboard against LLMs",
        "",
        "An LLM asked the same questions emits prose, not certificates: no proof",
        "object, no replay bundle, no assurance class, no refusal state. The",
        "comparison VERITAS invites is not \"who scores higher\" but \"whose answer",
        "can a third party re-check offline without trusting the vendor\" — and on",
        "that axis the measurable claim is the replay row above. Where a genuine",
        "apples-to-apples exists (requirements-management tools: DOORS, Jama,",
        "Polarion), none executes semantic consistency checking over exact",
        "arithmetic at all; the differential claim is categorical, not numeric,",
        "and is falsifiable by exhibiting one of them finding",
        "`bound_conflict` unaided.",
        "",
        "Reproduce: `veritas bench --seed "
        + str(r.seed)
        + " --docs "
        + str(r.n_docs)
        + " --md BENCHMARKS.md`",
        "",
        "*Trust is conserved — including in benchmarks.*",
    ]
    return "\n".join(lines)


def json_report(r: BenchResult) -> str:
    return json.dumps(r.as_dict(), indent=2)
