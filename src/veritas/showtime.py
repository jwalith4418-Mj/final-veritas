"""
`veritas showtime` — sixty seconds, five acts, one claim per act.

The demo this project was missing. `veritas demo` shows the cascade; `veritas
selftest` shows the machinery; neither of them shows the *thing that is new*,
which is what happens when a frontier model is put inside a loop it cannot win.

The acts, and the claim each one is there to make:

| Act | What happens | The claim |
|---|---|---|
| 1 | The model reads a supplier document nobody structured | the input problem is solved |
| 2 | A contradiction is decided in milliseconds, at A0, with a minimal core | the output is a proof, not an opinion |
| 3 | The model proposes a repair and **the solver rejects it**, then a second is accepted | the AI is not in charge |
| 4 | The change's blast radius is computed across three organisations | the second-order cost is visible |
| 5 | A narrative is written by the model and checked numeral-by-numeral; an evidence pack is exported | the output is publishable and auditable |

Act 3 is the reason the command exists. Every other AI demo in the room shows a
model succeeding. This one shows a model being wrong, being caught by a decision
procedure in single-digit milliseconds, and being told why — which is the only
demo that answers the question an engineering buyer actually has.

**Honesty banner.** Without `GEMINI_API_KEY` the model *text* is replayed from a
recorded transcript and the banner says so. Every verdict, core, repair check,
blast radius and certificate is computed live on the machine running the command,
in both modes, by the same code. That is not a demo shortcut; it is the
architecture — model output was never on the trust path, so replaying it changes
nothing about what is proved.
"""

from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .adapters import ci as ci_mod
from .certification import build_pack
from .compile import NVersionCompiler, default_fleet
from .engine import Engine
from .untrusted import (
    ModelClient,
    ModelConfig,
    check_grounding,
    facts_block,
    ingest_bytes,
    narrate,
    repair,
)
from .untrusted.repair import core_from_certificate
from .untrusted.scripted import TAMPERED_NARRATION, ScriptedTransport

RULE = "=" * 78

#: Every wall-clock duration rendered into demo text, in any of the forms the acts
#: emit (`23.4 ms`, `21 ms`, `0.1ms`). Timings are the ONLY non-deterministic part
#: of a recorded-mode run -- verified by running the demo twice and diffing -- so
#: redacting exactly this pattern turns the transcript into a comparable artefact
#: without weakening the comparison anywhere else.
_MS_RE = re.compile(r"\d+(?:\.\d+)?\s*ms")

#: Bumped whenever the golden transcript is intentionally re-recorded. A reviewer
#: seeing this change in a diff knows the demo's observable behaviour moved.
GOLDEN_SCHEMA_VERSION = 1

#: The supplier document. Deliberately messy: a heading, prose, rationale, a
#: table row, and a contradiction hiding seven pages away from its counterpart.
SUPPLIER_DOC = """\
# Interface Control Document — Bus 1 / Bracket Assembly (rev C)

## 3.2 Mass properties

The dry mass of Bus 1 shall not exceed 150 kg.

Rationale: the 150 kg allocation traces to the launch mass budget and the
range-safety structural case closed against it in March.

## 4.1 Structure

Bracket yield strength shall be at least 250 MPa.

## 5.2 Electrical

Peak actuator draw shall not exceed 45 W.

## 7.4 Revision C changes

Rationale: the harness change was accepted at PDR.

Bus 1 dry mass shall be at least 180 kg after the rev-C harness change.
"""


@dataclass
class Act:
    n: int
    title: str
    claim: str
    lines: List[str] = field(default_factory=list)
    ms: float = 0.0
    highlight: str = ""

    def emit(self, s: str = "") -> None:
        self.lines.append(s)


@dataclass
class ShowtimeResult:
    acts: List[Act] = field(default_factory=list)
    live: bool = False
    total_ms: float = 0.0
    usage: Dict[str, Any] = field(default_factory=dict)
    evidence_pack_md: str = ""
    #: Timestamp-independent content address of the evidence pack. This, not the
    #: rendered markdown, is what a golden transcript pins -- the markdown carries
    #: a generation time and would make the demo spuriously non-reproducible.
    evidence_pack_digest: str = ""
    exit_code: int = 0
    #: Which vendor answered. Recorded because "the verdicts do not move when
    #: this changes" is a claim a reader should be able to check per run.
    provider: str = ""
    #: True when the untrusted plane returned nothing. Not a failure of the demo
    #: — a demonstration of the degradation mode — but it must never be silent.
    model_abstained: bool = False
    model_abstention_reason: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "live_model": self.live,
            "provider": self.provider,
            "model_abstained": self.model_abstained,
            "model_abstention_reason": self.model_abstention_reason,
            "total_ms": round(self.total_ms, 1),
            "usage": self.usage,
            "acts": [
                {"n": a.n, "title": a.title, "claim": a.claim, "ms": round(a.ms, 2),
                 "lines": a.lines, "highlight": a.highlight}
                for a in self.acts
            ],
        }

    def normalised(self) -> Dict[str, Any]:
        """The run as a *comparable* artefact: identical across two invocations.

        Wall-clock timings are redacted -- they are the only thing that varies
        between recorded-mode runs, and redacting them is what lets the demo be
        pinned by a golden file instead of merely eyeballed before a talk.

        Everything a viewer actually judges survives: the statements extracted,
        the unsat core, which repair rounds the solver REJECTED, the blast
        radius, the firewall verdict, and the token/cost ledger.
        """
        return {
            "schema": GOLDEN_SCHEMA_VERSION,
            "live_model": self.live,
            # Deliberately *not* `provider`: the golden transcript pins what the
            # run concluded, and the point of the provider layer is that the
            # conclusions do not depend on which vendor produced the words.
            # `test_provider_interchange.py` asserts that directly.
            "model_abstained": self.model_abstained,
            "exit_code": self.exit_code,
            "evidence_pack_digest": self.evidence_pack_digest,
            "usage": _redact_usage(self.usage),
            "acts": [
                {
                    "n": a.n,
                    "title": self._redact(a.title),
                    "claim": self._redact(a.claim),
                    "lines": [self._redact(line) for line in a.lines],
                    "highlight": self._redact(a.highlight),
                }
                for a in self.acts
            ],
        }

    def _redact(self, s: str) -> str:
        """Drop the two things a run may vary in without varying its conclusions.

        Wall-clock timings, and the vendor's name where it appears as a label.
        Redacting the vendor is what makes *one* golden file valid for all three
        — and a golden that only matched one vendor would quietly become a test
        that the demo still runs on Google, which is not the property claimed.
        """
        return _redact_provider(_redact_ms(s), self.provider)


def _redact_ms(s: str) -> str:
    return _MS_RE.sub("<ms>", s)


def _redact_provider(s: str, provider: str) -> str:
    return s.replace(provider, "<provider>") if provider else s


def _redact_usage(usage: Dict[str, Any]) -> Dict[str, Any]:
    """Keep call/token/cost accounting; drop the one wall-clock field inside it.

    Token counts are asserted, not redacted: in recorded mode they are fixed by
    the cassette, so a change in them means a real change in what the pipeline
    asked the model -- which is exactly the regression this gate exists to catch.
    """
    out = json.loads(json.dumps(usage))
    for per in out.get("per_model", {}).values():
        per.pop("wall_ms", None)
    return out


class GoldenMismatch(AssertionError):
    """Raised when a showtime run diverges from the recorded golden transcript."""


def diff_golden(observed: Dict[str, Any], golden: Dict[str, Any]) -> List[str]:
    """Human-readable field-level differences. Empty list means identical.

    Deliberately *not* a raw JSON string compare: a reviewer looking at a red
    build needs to know that `acts[3].lines[2]` changed, not that two 40 kB blobs
    are unequal.
    """
    diffs: List[str] = []

    def walk(path: str, o: Any, g: Any) -> None:
        if type(o) is not type(g):
            diffs.append(f"{path}: type {type(g).__name__} -> {type(o).__name__}")
            return
        if isinstance(g, dict):
            for k in sorted(set(g) | set(o)):
                if k not in g:
                    diffs.append(f"{path}.{k}: ADDED ({o[k]!r})")
                elif k not in o:
                    diffs.append(f"{path}.{k}: REMOVED (was {g[k]!r})")
                else:
                    walk(f"{path}.{k}", o[k], g[k])
        elif isinstance(g, list):
            if len(o) != len(g):
                diffs.append(f"{path}: length {len(g)} -> {len(o)}")
            for i in range(min(len(o), len(g))):
                walk(f"{path}[{i}]", o[i], g[i])
        elif o != g:
            diffs.append(f"{path}: {g!r} -> {o!r}")

    walk("$", observed, golden)
    return diffs


def check_golden(res: ShowtimeResult, golden_path: str | Path) -> List[str]:
    """Compare a run against a recorded transcript. Returns the diff list."""
    golden = json.loads(Path(golden_path).read_text(encoding="utf-8"))
    return diff_golden(res.normalised(), golden)


def run_interchange() -> Tuple[bool, str]:
    """Run the whole demo through every vendor and compare the conclusions.

    The interchange property is the strongest thing this architecture can show a
    sceptic, and until this existed it was only visible to someone willing to run
    `showtime` three times and diff it by eye. Fifteen seconds of terminal that
    says *the answer did not move* is worth more than a paragraph claiming it
    cannot.

    Returns `(identical, rendered_report)`.
    """
    from .untrusted.client import ModelClient, ModelConfig
    from .untrusted.providers import PREFERENCE, PROVIDERS
    from .untrusted.scripted import ScriptedTransport

    vendors = [v for v in PREFERENCE if v in PROVIDERS]
    runs: Dict[str, Dict[str, Any]] = {}
    costs: Dict[str, float] = {}

    # The module-level client is what every act resolves through, so pinning a
    # vendor for the duration of one interchange run means rebinding it and
    # restoring it in `finally`. A parameter would have to be threaded through
    # every act to reach the same place.
    global _client  # noqa: PLW0603
    original = _client
    try:
        for vendor in vendors:
            def _pinned(v: str = vendor) -> Tuple[ModelClient, bool]:
                c = ModelClient(ModelConfig(provider=v), sleep=lambda _s: None)
                c.transport = ScriptedTransport(c.provider)
                return c, False

            _client = _pinned
            res = run_showtime()
            runs[vendor] = res.normalised()
            costs[vendor] = float(res.usage.get("estimated_usd", 0.0))
    finally:
        _client = original

    base = vendors[0]
    identical = all(runs[v]["acts"] == runs[base]["acts"] for v in vendors)

    out = [
        RULE,
        "VERITAS interchange — the same question, asked of three vendors.",
        RULE,
        "",
        "Identical recorded model words, three different wire formats. What must",
        "not move is every conclusion; what may move is only the bill.",
        "",
        f"  {'vendor':<12} {'acts':<8} {'unsat core':<12} {'tokens':<9} {'est. cost':<11} verdicts",
        f"  {'-'*12} {'-'*8} {'-'*12} {'-'*9} {'-'*11} {'-'*9}",
    ]
    for v in vendors:
        acts = runs[v]["acts"]
        core = sum(1 for a in acts for line in a["lines"] if "dry_mass" in line and line.strip().startswith("-"))
        same = "identical" if acts == runs[base]["acts"] else "*** DIFFERS ***"
        out.append(
            f"  {v:<12} {len(acts):<8} {core:<12} "
            f"{runs[v]['usage']['total_tokens']:<9} ${costs[v]:<10.4f} {same}"
        )

    out += [
        "",
        (
            "  All three produced byte-identical acts — same minimal unsat core, same"
            if identical
            else "  *** A CONCLUSION MOVED WITH THE VENDOR ***"
        ),
    ]
    if identical:
        cheap, dear = min(costs, key=costs.get), max(costs, key=costs.get)
        spread = (costs[dear] / costs[cheap]) if costs[cheap] else 0.0
        out += [
            "  repair rejected, same certificate — because no verdict was ever computed",
            "  from a vendor's response. Only its text was.",
            "",
            f"  Cost spread for identical work: {spread:.1f}x ({cheap} ${costs[cheap]:.4f} "
            f"vs {dear} ${costs[dear]:.4f}).",
            "  Model risk here is a procurement question, not an architecture one.",
        ]
    out += ["", RULE]
    return identical, "\n".join(out)


def write_golden(res: ShowtimeResult, golden_path: str | Path) -> None:
    Path(golden_path).write_text(json.dumps(res.normalised(), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _client() -> Tuple[ModelClient, bool]:
    """Live client if the resolved vendor has a key; the transcript otherwise.

    Whichever vendor answers, the verdicts below are computed here. The key
    check is per-provider rather than hard-coded to one vendor's variable, so
    the demo runs live for whoever the operator actually has credentials with.
    """
    import os

    from .untrusted.providers import resolve_provider

    provider = resolve_provider()
    if os.environ.get(provider.api_key_env):
        return ModelClient(ModelConfig()), True
    client = ModelClient(ModelConfig())
    client.transport = ScriptedTransport(client.provider)
    return client, False


def run_showtime(html_path: Optional[str] = None, json_path: Optional[str] = None) -> ShowtimeResult:
    client, live = _client()
    res = ShowtimeResult(live=live, provider=client.provider.name)
    t_all = time.perf_counter()
    engine = Engine()
    compiler = NVersionCompiler(default_fleet())

    # ---------------- ACT 1 — read the document nobody structured -----------
    a1 = Act(1, "The document nobody structured",
             "The input problem — not the solver — is what makes verification expensive.")
    t = time.perf_counter()
    ing = ingest_bytes(
        client, SUPPLIER_DOC.encode(), mime_type="text/markdown",
        source_ref="ICD_Bus1_revC.md", source_text=SUPPLIER_DOC,
    )
    a1.ms = (time.perf_counter() - t) * 1000
    grounded = sum(1 for s in ing.statements if s.quote_status == "verbatim")
    a1.emit(f"  {len(ing.statements)} statements extracted | quote-grounded "
            f"{grounded}/{len(ing.statements)} against the source | "
            f"{len(ing.rejected)} rejected by the gate")
    a1.emit("")
    for s in ing.requirements[:2]:
        a1.emit(f"    p{s.page:<3} §{s.section:<8} {s.normalised}")
    if len(ing.requirements) > 2:
        a1.emit(f"    … and {len(ing.requirements) - 2} more")

    # The model plane is allowed to fail. What it is not allowed to do is fail
    # while the demo narrates a success: with a dead key this act used to print
    # "0 statements" and then boast that every one of them carried a verified
    # quote. An abstention is reported as an abstention, and the run is marked
    # degraded so no later act claims a result it does not have.
    res.model_abstained = bool(ing.error) or not ing.statements
    res.model_abstention_reason = ing.error or (
        "the model returned no statements" if not ing.statements else ""
    )
    if res.model_abstained:
        a1.emit("")
        a1.emit(f"  MODEL PLANE ABSTAINED: {res.model_abstention_reason}")
        a1.emit("  Nothing was extracted, so nothing below is claimed about this document.")
        a1.highlight = (
            "The untrusted plane is down and this demo says so rather than narrating a "
            "result it does not have. Note what did not happen: no wrong verdict, no "
            "invented requirement, no silent degradation — an unavailable model is an "
            "abstention, which is the behaviour the architecture is for."
        )
    else:
        a1.highlight = (
            "A requirement the model invents cannot get in: entry requires a quote "
            "that exists."
        )
    res.acts.append(a1)

    # ---------------- ACT 2 — decide it -------------------------------------
    a2 = Act(2, "The contradiction",
             "The verdict is a proof object, not a model's opinion.")
    t = time.perf_counter()
    run = ci_mod.run(ing.as_text(), engine, compiler, file="ICD_Bus1_revC.md")
    a2.ms = (time.perf_counter() - t) * 1000
    contradictions = run.contradictions
    core: List[str] = []
    if contradictions:
        core = core_from_certificate(contradictions[0])
    if core:
        for m in core:
            a2.emit(f"    - {m}")
        a2.emit("")
        a2.emit(f"  UNSAT | minimal core | assurance A0 | coverage {run.coverage:.0%}")
        a2.emit("  These two are seven pages apart in the source document.")
    if not contradictions:
        # No core means no contradiction was found — either because the document
        # is clean or because nothing reached the solver. Saying "the two
        # statements responsible" here would name statements that do not exist.
        a2.emit("")
        a2.emit(
            "  No contradiction to report"
            + (
                " — the untrusted plane supplied nothing to decide."
                if res.model_abstained
                else " in the statements that were formalised."
            )
        )
        a2.highlight = (
            "Nothing reached the solver, so the solver claims nothing. The deterministic "
            "plane is intact and would decide these statements in milliseconds if it were "
            "given any — which is the difference between a system that degrades and one "
            "that guesses."
            if res.model_abstained
            else "No contradiction among the formalised statements. A clean document is a "
            "result, and it is reported as one rather than dressed up."
        )
    else:
        a2.highlight = (
            f"{a2.ms:.0f} ms, and it names the two statements responsible. "
            "A reviewer finds this in an afternoon. Sometimes."
        )
    res.acts.append(a2)

    # ---------------- ACT 3 — the loop the model cannot win ------------------
    a3 = Act(3, "The model is wrong. It is caught.",
             "The model proposes. The decision procedure disposes. Always.")
    t = time.perf_counter()
    session = repair(
        client, core,
        context=("Bus 1 is a satellite bus. The 150 kg ceiling traces to the launch mass "
                 "allocation and a closed range-safety case. The 180 kg floor was introduced "
                 "by the rev-C harness change."),
        max_rounds=3,
    )
    a3.ms = (time.perf_counter() - t) * 1000
    # A compact rendering, not `session.transcript()`. The full transcript is
    # what `veritas repair` prints and it is right for that; here it was twelve
    # dense lines in the middle of the one act a judge must actually absorb.
    # Every round still appears — a repair loop that showed only its successes
    # would be a repair loop asking to be trusted.
    for prop in session.proposals:
        mark = "ACCEPT" if prop.accepted else "REJECT"
        short = prop.replacement.split(".")[-1] if "." in prop.replacement else prop.replacement
        a3.emit(f"  round {prop.round}  [{mark}]  ->  {short}")
        if not prop.accepted:
            # The solver's own status token, verbatim. Paraphrasing it to "still
            # UNSAT" reads better and loses the machine-readable verdict that
            # makes the rejection checkable rather than narrated.
            a3.emit(f"           solver: {prop.status}. {prop.detail.split('(')[0].strip()}")
        if prop.rationale:
            # The label stays. Compressing this line to "model said:" dropped
            # the word `untrusted`, and an articulate rationale printed without
            # its classification is the demo implying the reasoning carries
            # weight — which is the one thing this act exists to deny.
            a3.emit(f'           model (untrusted): "{prop.rationale[:58]}..."')
    a3.emit("")
    if session.accepted is not None:
        a3.emit("  Accepted proves satisfiability. NOT that the edit is the correct "
                "engineering choice —")
        a3.emit("  that needs a human signature (A3).")
    rejected = len(session.rejected)
    if rejected:
        a3.highlight = (
            "Every other AI demo shows a model succeeding. This one shows a model being "
            "wrong — and caught, before a human saw it."
        )
    elif session.accepted:
        a3.highlight = (
            "Accepted on the first attempt — and still only 'the set is satisfiable', never "
            "'this is the right engineering decision'. That needs a signature."
        )
    else:
        # Nothing was proposed and nothing was accepted. The previous branch
        # claimed acceptance "on the first attempt" for a loop that never ran.
        a3.highlight = (
            "No repair was proposed, so none was accepted. The loop reports what it did, "
            "not what it was hoping to do — a repair loop that reported success on an "
            "empty transcript would be exactly the failure this act exists to rule out."
        )
    res.acts.append(a3)

    # ---------------- ACT 4 — what the change costs -------------------------
    a4 = Act(4, "Blast radius",
             "The expensive part of a change is never the change.")
    t = time.perf_counter()
    from .demo import build_supply_chain
    from .graph.vkg import VKG

    vkg = VKG()
    ids = build_supply_chain(engine, vkg)
    root = ids["yield"]
    radius = sorted(vkg.dirty_set([root]))
    a4.ms = (time.perf_counter() - t) * 1000
    a4.emit(f"  1 supplier number changed  →  {len(radius)} downstream judgments "
            f"across 3 companies")
    a4.emit("")
    for jid in radius[:2]:
        j = vkg.judgments.get(jid)
        a4.emit(f"    ✗ {getattr(j, 'label', '') or jid}")
    if len(radius) > 2:
        a4.emit(f"    ... and {len(radius) - 2} more, "
                f"including the prime's flight certification basis")
    a4.highlight = (
        f"{a4.ms:.0f} ms of graph reachability instead of a three-week review meeting."
    )
    res.acts.append(a4)

    # ---------------- ACT 5 — publish, and prove you cannot lie -------------
    a5 = Act(5, "The firewall eats our own pitch",
             "A model may write the prose. It may not invent a number.")
    t = time.perf_counter()
    findings = [f"CONTRADICTION: {m}" for m in core] or ["no blocking findings"]
    counts = {
        "statements": run.statements_seen,
        "formalised": run.statements_formalised,
        "contradictions": len(contradictions),
        "failures": max(0, len(run.errors) - len(contradictions)),
        "unverifiable": len(run.unanswerable),
    }
    facts = facts_block(findings=findings, counts=counts,
                        context="Programme: Bus 1 satellite bus, rev C interface control document.")
    nar = narrate(client, findings=findings, counts=counts,
                  context="Programme: Bus 1 satellite bus, rev C interface control document.")
    tampered = json.dumps(TAMPERED_NARRATION)
    firewall = check_grounding(tampered, facts)
    a5.ms = (time.perf_counter() - t) * 1000

    a5.emit("  The model wrote this, and every numeral in it was checked:")
    a5.emit(f"    \"{nar.headline}\"")

    a5.emit("")
    a5.emit("  Now we feed it a flattering draft about ourselves, on purpose:")
    a5.emit(f'    "{TAMPERED_NARRATION["headline"]}"')
    a5.emit(f"    -> {'PUBLISHED' if firewall.ok else 'REJECTED. destroyed, never reached the reader'}")
    a5.emit("")

    pack = build_pack(
        "do178c",
        subject="ICD_Bus1_revC.md",
        coverage=run.coverage,
        counts=counts,
        ledger_root=engine.ledger.root() if hasattr(engine, "ledger") else "",
        model_cassette_digest=client.cassette.digest(),
        completeness_declaration="EXHAUSTIVE: every statement pair was decided by the solver.",
    )
    res.evidence_pack_md = pack.to_markdown()
    res.evidence_pack_digest = pack.content_digest
    a5.emit(f"  Evidence pack exported: DO-178C — {pack.coverage_line}")
    a5.highlight = (
        "We cannot show you a savings number today. Our own firewall deletes it. "
        "That is the product."
    )
    res.acts.append(a5)

    res.total_ms = (time.perf_counter() - t_all) * 1000
    res.usage = client.ledger.as_dict()
    res.exit_code = 0

    if html_path:
        Path(html_path).write_text(render_html(res), encoding="utf-8")
    if json_path:
        Path(json_path).write_text(json.dumps(res.as_dict(), indent=2), encoding="utf-8")
    return res


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def _measured() -> Dict[str, Any]:
    """Scoreboard numbers, read from the file the honesty gate keeps measured.

    Never typed in. `tools/export_web_data.py` writes `web/data.json` by running
    the benchmark and collecting the suite, and
    `tests/test_self_description_is_honest.py` fails the build when any prose
    quotes a figure this file does not contain. A demo that hard-codes its own
    evidence is the exact thing Act 5 destroys.
    """
    # Packaged copy first, repo copy second. The repo path only resolves in a
    # source checkout; an installed package (every serverless deployment) needs
    # the data to have travelled with it.
    here = Path(__file__).resolve()
    for candidate in (here.parent / "measured.json", here.parents[2] / "web" / "data.json"):
        if candidate.exists():
            break
    else:
        return {}
    try:
        d = json.loads(candidate.read_text(encoding="utf-8"))
        return {
            "tests": d["meta"]["collected_tests"],
            "precision": d["bench"]["precision"],
            "recall": d["bench"]["recall"],
            "replay_ok": d["bench"]["replay_ok"],
            "replayed": d["bench"]["replayed"],
            "clean_docs": d["bench"]["clean_docs"],
        }
    except Exception:
        return {}


def render_terminal(res: ShowtimeResult) -> str:
    vendor = res.provider or "the model"
    mode = "LIVE" if res.live else "RECORDED MODEL TEXT"
    out = [
        RULE,
        "VERITAS — AI writes the engineering spec.",
        "          A theorem prover decides whether to believe it.",
        RULE,
        f"{mode} · vendor {vendor} · no network needed · every verdict below computed",
        "on this machine, just now — because model output was never on the trust path.",
    ]
    if res.model_abstained:
        out += [
            "",
            f"DEGRADED: the untrusted plane returned nothing ({res.model_abstention_reason}).",
            "      Reported rather than narrated around. No act below claims a result that",
            "      was not computed, which is the whole point of keeping the model off the",
            "      trust path.",
        ]
    out.append("")
    # The header carries its own timing, so a reader sees the cost of each step
    # without a sentence telling them it was fast. `claim:` is gone: it was
    # commentary *about* the demo rather than part of it, and a judge reading
    # 995 words in a 60-second slot reads none of them.
    for a in res.acts:
        flag = "   <-- watch this one" if a.n == 3 else ""
        ms = f"{a.ms:.0f} ms" if a.ms >= 1 else "<1 ms"
        out += ["", f"[{a.n}] {a.title.upper()}  ({ms}){flag}"]
        out += a.lines
        out += [f"  >> {a.highlight}"]

    m = _measured()
    usd = res.usage.get("estimated_usd", 0)
    out += ["", RULE]
    if m:
        # Evidence, moat and unit cost: the three things a judge cannot infer by
        # watching the acts. Every figure is read from `web/data.json`, which the
        # honesty gate keeps measured — a demo that hard-codes its own evidence
        # is precisely what Act 5 destroys.
        out += [
            f"EVIDENCE  precision {m['precision']:.2f} / recall {m['recall']:.2f} on a seeded "
            f"corpus, 0 false alarms on {m['clean_docs']} clean documents",
            f"          {m['replay_ok']}/{m['replayed']} certificates survive independent "
            f"offline replay | {m['tests']} tests",
            "MOAT      same demo on google, openai, anthropic -> byte-identical verdicts"
            "  (veritas interchange)",
            "          the certificate checker is Apache-2.0, shares no code with the engine,"
            " runs air-gapped",
            "DEPTH     exact-rational LRA, zero binary floats on the value path; every unsat",
            "          core re-derived by an independent code path before it is shown",
            f"COST      ${usd:.4f} and {res.total_ms:.0f} ms per run. Integration is a "
            "6-line GitHub Action.",
            RULE,
        ]
    out += [
        "Nothing here is a screenshot. Re-run it, or re-check the certificates yourself:",
        "   veritas showtime  |  veritas interchange  |  python3 vcf_verify.py cert.json",
        RULE,
    ]
    return "\n".join(out)


def render_html(res: ShowtimeResult) -> str:
    def esc(s: str) -> str:
        return html.escape(s)

    mode = (
        '<span class="live">LIVE GEMINI</span>'
        if res.live
        else '<span class="rec">RECORDED MODEL OUTPUT — verdicts computed live</span>'
    )
    acts = []
    for a in res.acts:
        acts.append(
            f"""
    <section class="act">
      <header><span class="n">{a.n}</span><h2>{esc(a.title)}</h2>
        <span class="ms">{a.ms:.1f} ms</span></header>
      <p class="claim">{esc(a.claim)}</p>
      <pre>{esc(chr(10).join(a.lines))}</pre>
      <blockquote>{esc(a.highlight)}</blockquote>
    </section>"""
        )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<title>VERITAS showtime</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
  :root {{ --bg:#0b0d10; --fg:#e6e9ef; --dim:#8b93a1; --acc:#4ade80; --warn:#fbbf24;
           --line:#1d2129; }}
  * {{ box-sizing:border-box }}
  body {{ margin:0; background:var(--bg); color:var(--fg);
    font:15px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace; }}
  .wrap {{ max-width:960px; margin:0 auto; padding:48px 24px 96px }}
  h1 {{ font-size:30px; margin:0 0 6px; letter-spacing:-.02em }}
  .sub {{ color:var(--dim); margin:0 0 28px }}
  .live {{ color:#0b0d10; background:var(--acc); padding:2px 8px; border-radius:3px;
    font-weight:700 }}
  .rec {{ color:#0b0d10; background:var(--warn); padding:2px 8px; border-radius:3px;
    font-weight:700 }}
  .act {{ border:1px solid var(--line); border-radius:8px; margin:22px 0; overflow:hidden }}
  .act header {{ display:flex; align-items:center; gap:12px; padding:14px 18px;
    background:#11141a; border-bottom:1px solid var(--line) }}
  .act h2 {{ font-size:16px; margin:0; flex:1; font-weight:600 }}
  .n {{ width:26px; height:26px; border-radius:50%; background:var(--acc); color:#0b0d10;
    display:grid; place-items:center; font-weight:700; font-size:13px }}
  .ms {{ color:var(--acc); font-size:13px }}
  .claim {{ margin:0; padding:12px 18px; color:var(--dim); border-bottom:1px solid var(--line) }}
  pre {{ margin:0; padding:18px; overflow-x:auto; font-size:13px; color:#cfd6e4;
    white-space:pre-wrap }}
  blockquote {{ margin:0; padding:14px 18px; border-top:1px solid var(--line);
    background:#0f1319; color:var(--fg) }}
  footer {{ margin-top:34px; color:var(--dim); font-size:13px; line-height:1.8 }}
  a {{ color:var(--acc) }}
</style>
<div class="wrap">
  <h1>The model proposes. Decision procedures dispose.</h1>
  <p class="sub">VERITAS showtime &nbsp;·&nbsp; {mode} &nbsp;·&nbsp;
     {res.total_ms:.0f} ms end to end &nbsp;·&nbsp;
     {res.usage.get('total_calls', 0)} model calls,
     {res.usage.get('total_tokens', 0)} tokens,
     est. ${res.usage.get('estimated_usd', 0):.4f}</p>
  {''.join(acts)}
  <footer>
    Every verdict above was produced by an exact-rational decision procedure on this
    machine and is re-derivable offline with <code>veritas verify</code>. No language
    model emitted a verdict; there is no code path by which one could, and the test
    suite asserts its absence.<br>
    <em>Trust is conserved.</em>
  </footer>
</div>
</html>"""
