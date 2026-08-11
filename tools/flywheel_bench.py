#!/usr/bin/env python3
"""
Measure the flywheel, or find out that it does not turn.

The moat claim in `docs/STRATEGY.md` is economic: *verification gets cheaper the
more you verify*, because every phrasing that defeats the deterministic parser is
mined into a corpus pattern, and the corpus is a compounding asset that a
competitor cannot obtain by forking the repository.

That is a claim, and this repository's whole posture is that claims are cheap.
So this script measures it, and is written so it can come back negative:

    for each round:
        present a batch of unseen phrasings
        measure how many the DETERMINISTIC fleet reads for free   <- the asset
        the rest would need a model call                          <- the cost
        mine the failures into candidate patterns
        admit a pattern ONLY on an SMT equivalence proof
        carry the grown corpus into the next round

If the curve is flat, the flywheel is a story and the strategy document is wrong.
`--assert-declining` makes that a build failure rather than a discussion.

WHAT THIS IS NOT
----------------
The phrasings here are *generated*, not harvested from real specifications. They
are drawn from a fixed, seeded bank of surface transformations that real
requirement documents actually exhibit (passive voice, unit aliases, table
fragments, regional phrasing), and the seed makes the run bit-reproducible — but
a generated corpus is a weaker instrument than a real one. What this measures
honestly is whether the *mechanism* compounds: whether mined patterns generalise
to phrasings they were not derived from, and whether the equivalence gate lets
anything wrong through. It does not measure how fast the curve falls on a real
customer's documents, and no number here should be quoted as if it did.

Every figure printed is measured on the machine that ran it. Nothing is typed in.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from veritas.celv import parse_prop
from veritas.compile.corpus import CORE_PATTERNS, Corpus, Pattern
from veritas.compile.formalizers import (
    RelationKeywordFormalizer,
    TemplatePatternFormalizer,
    UnitAnchoredFormalizer,
)
from veritas.compile.plane import NVersionCompiler, semantically_equal
from veritas.untrusted.flywheel import _abstract, _gate, mine_relation
from veritas.judgment.model import Kind

#: Surface templates a real specification exhibits. `{s}` subject, `{p}` property,
#: `{n}` number, `{u}` unit. Held out from the core corpus on purpose: these are
#: the phrasings the shipped parser cannot read on day one.
PHRASINGS: List[str] = [
    "{s} shall have a {p} of not more than {n} {u}.",
    "The {p} of {s} is limited to {n} {u}.",
    "Maximum permissible {p}, {s}: {n} {u}.",
    "{s} {p} shall in no case be permitted to exceed {n} {u}.",
    "It shall be ensured that the {p} of {s} remains below {n} {u}.",
    "Under all conditions the {p} of {s} stays under {n} {u}.",
    "No {s} shall present a {p} greater than {n} {u}.",
    "{s} is to be designed such that its {p} does not go beyond {n} {u}.",
    "The {p} of {s} shall be held to a ceiling of {n} {u}.",
    "Design limit — {s} {p}: {n} {u} maximum.",
    "{s} shall exhibit a {p} not in excess of {n} {u}.",
    "The specified upper bound on the {p} of {s} is {n} {u}.",
]

SUBJECTS = ["Bus 1", "Beam 42", "Panel A", "Strut 7", "Harness B", "Tank 3"]
PROPERTIES = ["dry mass", "peak power", "yield strength", "wet mass", "peak current"]
UNITS = [("kg", 150), ("W", 45), ("MPa", 250), ("kg", 980), ("A", 12)]

#: What one model call costs, in USD, at published Gemini 2.5 Flash list price for
#: a formalisation-sized prompt. Declared here rather than buried; it is an
#: estimate from a price that can go stale, and no decision depends on it.
USD_PER_LLM_CALL = 0.00021


@dataclass
class Round:
    n: int
    presented: int = 0
    read_free: int = 0
    needed_model: int = 0
    admitted: int = 0
    admitted_relations: int = 0
    rejected_by_gate: int = 0
    corpus_size: int = 0
    lexicon_size: int = 0

    @property
    def coverage(self) -> float:
        return self.read_free / self.presented if self.presented else 0.0

    @property
    def calls_per_100(self) -> float:
        return 100.0 * self.needed_model / self.presented if self.presented else 0.0

    @property
    def usd_per_100(self) -> float:
        return self.calls_per_100 * USD_PER_LLM_CALL

    def as_dict(self) -> Dict[str, Any]:
        return {
            "round": self.n,
            "presented": self.presented,
            "read_free": self.read_free,
            "needed_model": self.needed_model,
            "coverage": round(self.coverage, 4),
            "llm_calls_per_100_requirements": round(self.calls_per_100, 2),
            "estimated_usd_per_100_requirements": round(self.usd_per_100, 6),
            "patterns_admitted": self.admitted,
            "relations_admitted": self.admitted_relations,
            "lexicon_size": self.lexicon_size,
            "patterns_rejected_by_equivalence_gate": self.rejected_by_gate,
            "corpus_size": self.corpus_size,
        }


def _fleet(corpus: Corpus, learned: Tuple[Tuple[str, str], ...] = ()) -> NVersionCompiler:
    """The deterministic trio. No model, no network, no key — that is the point:
    what this benchmark measures is how much work the *free* path absorbs.

    Two of the three framings consult a learned asset, and they consult
    *different* ones: framing A matches whole-sentence shapes from the corpus,
    framing C classifies a relation from a connective phrase in the lexicon. They
    still fail on different sentences, so their agreement is still evidence — but
    both can now grow, which is what makes coverage able to cross the semantic
    majority threshold at all. Growing only one cannot: one framing out of three
    is never a majority, and this benchmark is how that was established.
    """
    return NVersionCompiler(
        [
            TemplatePatternFormalizer(corpus=corpus),
            UnitAnchoredFormalizer(),
            RelationKeywordFormalizer(learned=learned),
        ]
    )


def _batch(rng: random.Random, size: int) -> List[Tuple[str, str, str]]:
    """(sentence, baseline_symbol, rendered_baseline) triples."""
    out = []
    for _ in range(size):
        s = rng.choice(SUBJECTS)
        p = rng.choice(PROPERTIES)
        u, n = rng.choice(UNITS)
        phr = rng.choice(PHRASINGS)
        sentence = phr.format(s=s, p=p, n=n, u=u)
        sym = f"{s.replace(' ', '_')}.{p.replace(' ', '_')}"
        out.append((sentence, sym, f"{sym} <= {n}[{u}]"))
    return out


def run(rounds: int, batch: int, seed: int) -> Tuple[List[Round], List[str]]:
    rng = random.Random(seed)
    corpus = Corpus(patterns=list(CORE_PATTERNS))
    learned: List[Tuple[str, str]] = []
    #: A pristine fleet, never grown. Used to tell a *pre-existing* misreading
    #: apart from one the flywheel introduced — accusing the flywheel of a defect
    #: that predates it would be exactly the over-claiming this repository hunts.
    virgin = _fleet(Corpus(patterns=list(CORE_PATTERNS)))
    results: List[Round] = []
    #: Wrong readings the flywheel INTRODUCED. Must stay empty: the gate's entire
    #: purpose is that growth adds coverage and cannot add error.
    soundness_incidents: List[str] = []
    #: Wrong readings the shipped parser already produced before any mining. Not a
    #: flywheel failure — a real defect in the core corpus, found by adversarial
    #: phrasing, and worth reporting precisely because a misreading counts as
    #: coverage and therefore hides from every coverage metric.
    pre_existing: List[str] = []

    for r in range(1, rounds + 1):
        rec = Round(r)
        compiler = _fleet(corpus, tuple(learned))
        items = _batch(rng, batch)
        failures: List[Tuple[str, str, Any]] = []

        for sentence, sym, rendered in items:
            rec.presented += 1
            baseline = parse_prop(rendered)
            cr = compiler.compile(sentence, Kind.SATISFACTION)
            if cr.judgment is None:
                rec.needed_model += 1
                failures.append((sentence, sym, baseline))
                continue
            eq, _ = semantically_equal(cr.judgment.proposition, baseline)
            if eq:
                rec.read_free += 1
            else:
                # The fleet read it and got it WRONG. This is the failure mode the
                # gate exists to prevent, so if a mined pattern caused it the
                # benchmark must say so loudly rather than average it away.
                rec.needed_model += 1
                # Attribute it. Did the *ungrown* fleet make the same mistake?
                vc = virgin.compile(sentence, Kind.SATISFACTION)
                already_wrong = vc.judgment is not None and not semantically_equal(
                    vc.judgment.proposition, baseline
                )[0]
                note = (
                    f"round {r}: {sentence!r} read as {cr.judgment.rendered()} "
                    f"but baseline is {rendered}"
                )
                (pre_existing if already_wrong else soundness_incidents).append(note)

        # Mine the failures. Only patterns that PROVE equivalence are admitted.
        for sentence, sym, baseline in failures:
            derived = _abstract(sentence, sym, "<=")
            if derived is None:
                rec.rejected_by_gate += 1
                continue
            regex, template = derived
            try:
                re.compile(regex)
            except re.error:
                rec.rejected_by_gate += 1
                continue
            pat = Pattern(f"mined.{abs(hash(regex)) % 10**8:08d}", regex, template, "upper_bound", 1)
            if any(p.regex == regex for p in corpus.patterns):
                continue
            ok, _reason = _gate(pat, sentence, baseline)
            if ok:
                corpus.patterns.append(pat)
                rec.admitted += 1
            else:
                rec.rejected_by_gate += 1

        # Mine relation phrasings too. Framing A and framing C learn different
        # things from the same failure, which is what lets coverage cross the
        # majority threshold.
        for sentence, sym, baseline in failures:
            rel = mine_relation(sentence, sym, "<=", baseline)
            if rel is None:
                continue
            if any(rx == rel[0] for rx, _ in learned):
                continue
            learned.append(rel)
            rec.admitted_relations += 1

        rec.corpus_size = len(corpus.patterns)
        rec.lexicon_size = len(learned)
        results.append(rec)

    return results, soundness_incidents, pre_existing


def render(results: List[Round], incidents: List[str], pre_existing: List[str], seed: int) -> str:
    out = [
        "Flywheel benchmark — does the corpus compound?",
        "",
        "Generated phrasings, seeded and bit-reproducible. Measures whether MINED",
        "patterns generalise to phrasings they were not derived from, on the free",
        "deterministic path only. No model was called. See the module docstring for",
        "what this does and does not establish.",
        "",
        f"seed = {seed}",
        "",
        "| round | presented | read free | coverage | LLM calls /100 | est. $/100 | "
        "patterns + | relations + | corpus | lexicon |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        out.append(
            f"| {r.n} | {r.presented} | {r.read_free} | {r.coverage:.0%} | "
            f"{r.calls_per_100:.1f} | ${r.usd_per_100:.4f} | {r.admitted} | "
            f"{r.admitted_relations} | {r.corpus_size} | {r.lexicon_size} |"
        )
    first, last = results[0], results[-1]
    drop = first.calls_per_100 - last.calls_per_100
    out += [
        "",
        f"Coverage moved {first.coverage:.0%} -> {last.coverage:.0%} over {len(results)} rounds.",
        f"Model calls per 100 requirements moved {first.calls_per_100:.1f} -> "
        f"{last.calls_per_100:.1f} ({drop:+.1f}).",
        f"Corpus grew {len(CORE_PATTERNS)} -> {last.corpus_size} patterns, every addition "
        f"admitted only on a machine-checked equivalence proof.",
        "",
    ]
    if incidents:
        out += [
            "FLYWHEEL REGRESSIONS — growth INTRODUCED a wrong reading. This is the failure",
            "the equivalence gate exists to prevent, so a non-empty list here means the",
            "gate is not sufficient and the loop is not safe to ship:",
        ]
        out += [f"  - {i}" for i in incidents[:10]]
    else:
        out.append(
            "No flywheel regression: growth introduced no reading that disagreed with the "
            "baseline. Coverage rose and correctness did not move, which is the only "
            "property that makes a self-improving loop safe inside a verification tool."
        )
    if pre_existing:
        out += [
            "",
            f"PRE-EXISTING MISREADINGS: {len(pre_existing)}. The shipped parser reads these",
            "*incorrectly* rather than declining them — a confident wrong answer, not an",
            "abstention. These predate any mining, so they are not a flywheel failure; they",
            "are a defect in the core corpus that adversarial phrasing exposed, and they are",
            "reported because a misreading counts as coverage and therefore hides from every",
            "coverage metric this project publishes. Sample:",
        ]
        out += [f"  - {i}" for i in pre_existing[:5]]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--batch", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20260727)
    ap.add_argument("--json", help="write measurements here")
    ap.add_argument("--md", help="write the table here")
    ap.add_argument(
        "--assert-declining",
        action="store_true",
        help="exit non-zero if cost per requirement did not fall, or if any mined "
        "pattern produced a wrong reading",
    )
    args = ap.parse_args()

    results, incidents, pre_existing = run(args.rounds, args.batch, args.seed)
    text = render(results, incidents, pre_existing, args.seed)
    print(text)

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "seed": args.seed,
                    "usd_per_llm_call_estimate": USD_PER_LLM_CALL,
                    "estimate_basis": "published list price; may be stale; no decision depends on it",
                    "rounds": [r.as_dict() for r in results],
                    "flywheel_regressions": incidents,
                    "pre_existing_misreadings": pre_existing,
                },
                indent=2,
            )
            + "\n"
        , encoding="utf-8")
    if args.md:
        Path(args.md).write_text(text + "\n", encoding="utf-8")

    if args.assert_declining:
        if incidents:
            print(
                "\nFAIL: growth introduced a wrong reading. The equivalence gate did "
                "not hold.",
                file=sys.stderr,
            )
            return 1
        if results[-1].calls_per_100 >= results[0].calls_per_100:
            print(
                "\nFAIL: cost per requirement did not fall. The flywheel claim in "
                "docs/STRATEGY.md is not supported by this measurement.",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
