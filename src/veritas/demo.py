"""
`veritas demo` — the cascade.

Three minutes, one story, no slides:

  ACT 1  A three-organisation supply chain — supplier, integrator, prime —
         expressed as a judgment graph. Every claim certified, every
         certificate carrying its own evidence. The board is green.
  ACT 2  The supplier revises one number: a batch of brackets comes in at a
         lower yield strength. One `supersede` call. The blast radius is
         computed — not re-discovered in a review meeting three weeks later —
         and the prime's certification collapses for a reason the graph can
         print, with the exact chain of custody from the revised datum to the
         revoked conclusion.
  ACT 3  An engineer repairs the one judgment that actually failed. The cone
         re-certifies. Trust is restored — and the entire episode, including
         the collapse, is replayable offline by a stranger.

Every number is SYNTHETIC and says so. What is *not* synthetic is the
machinery: the propagation, the blast radius, the conservativity of every
certificate, and the offline replay are the same code paths `veritas ci` runs.

The optional `--html` output writes a single self-contained file — no network,
no CDN, no build step — because the beachhead customer is air-gapped and the
demo should hold to the same standard as the product.
"""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .engine import Engine
from .graph.vkg import VKG, EdgeType
from .judgment.certificate import verify_offline
from .judgment.model import Binding, Judgment, Kind, Provenance
from .lattice import Support, VerdictKind
from .celv import parse_prop

BANNER = "=" * 78

SYNTHETIC = (
    "!! Every number below is SYNTHETIC — invented to exercise the machinery.   !!\n"
    "!! The propagation, blast radius, and replay are the production code paths. !!"
)


def _j(
    label: str,
    org: str,
    prop: str,
    bindings: Tuple[Binding, ...] = (),
    assumptions: Tuple[str, ...] = (),
    statement: str = "",
) -> Judgment:
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop(prop),
        bindings=bindings,
        assumptions=assumptions,
        statement=statement or label,
        label=f"{org}:{label}",
    )


def _b(sym: str, unit: str, val: int, prov: Provenance) -> Binding:
    return Binding(symbol=sym, unit=unit, value=Fraction(val), provenance=prov)


def build_supply_chain(engine: Engine, vkg: VKG) -> Dict[str, str]:
    """Three organisations, fourteen judgments, one dependency DAG.

    Returns a name -> judgment-id map. Deliberately small enough to read and
    large enough that the blast radius is not obvious by eye — which is the
    point: at 10^4 claims nothing is obvious by eye, and the graph is the only
    party in the room that knows the answer.
    """
    ids: Dict[str, str] = {}
    lib = Provenance.library("valveco-batch-7741", "2026-A", "ValveCo material cert, batch 7741")
    art = Provenance.artifact("b3:fea-run-0091", "FEA run 0091")
    meas = Provenance.artifact("b3:massprops-0417", "mass properties report 0417")

    def add(name: str, j: Judgment) -> None:
        ids[name] = vkg.add(j)

    # -- SUPPLIER (ValveCo): material and component claims -------------------
    add("yield", _j(
        "bracket yield strength within batch cert", "ValveCo",
        "Bracket.yield_strength = 250[MPa]",
        (_b("Bracket.yield_strength", "MPa", 250, lib),),
        statement="Batch 7741 bracket yield strength is 250 MPa per material cert",
    ))
    add("valve_mass", _j(
        "valve assembly mass within envelope", "ValveCo",
        "Valve.mass <= 12[kg]",
        (_b("Valve.mass", "kg", 9, meas),),
    ))
    add("valve_power", _j(
        "actuator draw within allocation", "ValveCo",
        "Valve.power_draw <= 40[W]",
        (_b("Valve.power_draw", "W", 31, meas),),
    ))

    # -- INTEGRATOR (OrbitalWorks): uses supplier claims as premises ----------
    add("stress", _j(
        "bracket stress within 1.5x margin of supplier yield", "OrbitalWorks",
        "Bracket.stress <= Bracket.yield_strength / 1.5",
        (_b("Bracket.stress", "MPa", 150, art),
         _b("Bracket.yield_strength", "MPa", 250, lib)),
        assumptions=(ids["yield"],),
        statement="Worst-case bracket stress 150 MPa carries a 1.5 factor on batch yield",
    ))
    add("mount", _j(
        "mount deflection within clearance", "OrbitalWorks",
        "Mount.deflection <= 2[mm]",
        (_b("Mount.deflection", "mm", 1, art),),
        assumptions=(ids["stress"],),
    ))
    add("prop_mass", _j(
        "propulsion module mass within allocation", "OrbitalWorks",
        "PropModule.mass <= 58[kg]",
        (_b("PropModule.mass", "kg", 51, meas),),
        assumptions=(ids["valve_mass"],),
    ))
    add("prop_power", _j(
        "propulsion module power within allocation", "OrbitalWorks",
        "PropModule.power_draw <= 90[W]",
        (_b("PropModule.power_draw", "W", 74, meas),),
        assumptions=(ids["valve_power"],),
    ))
    add("vibe", _j(
        "random vibe qualification margin", "OrbitalWorks",
        "PropModule.vibe_margin >= 3[1]",
        (_b("PropModule.vibe_margin", "1", 4, art),),
        assumptions=(ids["stress"], ids["mount"]),
    ))

    # -- PRIME (Meridian Space): system-level conclusions ---------------------
    add("sys_mass", _j(
        "system wet mass within launch allocation", "Meridian",
        "System.wet_mass <= 460[kg]",
        (_b("System.wet_mass", "kg", 431, meas),),
        assumptions=(ids["prop_mass"],),
    ))
    add("sys_power", _j(
        "system power within EPS capability", "Meridian",
        "System.power_draw <= 380[W]",
        (_b("System.power_draw", "W", 344, meas),),
        assumptions=(ids["prop_power"],),
    ))
    add("structure", _j(
        "primary structure margins positive", "Meridian",
        "System.structure_margin >= 1[1]",
        (_b("System.structure_margin", "1", 2, art),),
        assumptions=(ids["stress"], ids["vibe"]),
    ))
    add("safety", _j(
        "range-safety structural case closed", "Meridian",
        "System.safety_case_margin >= 1[1]",
        (_b("System.safety_case_margin", "1", 2, art),),
        assumptions=(ids["structure"],),
    ))
    add("cert", _j(
        "flight certification basis complete", "Meridian",
        "System.cert_open_items <= 0[1]",
        (_b("System.cert_open_items", "1", 0, art),),
        assumptions=(ids["sys_mass"], ids["sys_power"], ids["structure"], ids["safety"]),
    ))
    add("insurance", _j(
        "underwriting technical basis current", "Meridian",
        "System.uw_open_items <= 0[1]",
        (_b("System.uw_open_items", "1", 0, art),),
        assumptions=(ids["cert"],),
    ))

    for name in ids:
        c = engine.certify(vkg.judgments[ids[name]])
        vkg.record(ids[name], c.verdict)
    return ids


def _state(vkg: VKG) -> Dict[str, str]:
    """judgment id -> 'ok' | 'undermined' | 'failed' | 'stale', for display."""
    eff = vkg.propagate()
    out: Dict[str, str] = {}
    for jid, e in eff.items():
        if e.local is VerdictKind.FAIL:
            out[jid] = "failed"
        elif vkg.validity.get(jid, "current") != "current":
            out[jid] = "stale"
        elif e.support is Support.SUPPORTED and e.local is VerdictKind.PASS:
            out[jid] = "ok"
        else:
            out[jid] = "undermined"
    return out


def _board(vkg: VKG, ids: Dict[str, str], title: str) -> str:
    st = _state(vkg)
    glyph = {"ok": "PASS ", "failed": "FAIL ", "undermined": "UNDER", "stale": "STALE"}
    lines = [f"  {title}"]
    for jid in ids.values():
        j = vkg.judgments[jid]
        lines.append(f"    [{glyph[st[jid]]}] {j.label}")
    shown = set(ids.values())
    counts = {k: sum(1 for j in shown if st[j] == k) for k in glyph}
    hist = sum(1 for j, v in st.items() if j not in shown)
    lines.append(
        f"    -- {counts['ok']} supported | {counts['failed']} failed | "
        f"{counts['undermined']} undermined | {counts['stale']} stale"
        + (f"  (+{hist} superseded, kept as history)" if hist else "")
    )
    return "\n".join(lines)


def cascade_demo(html: Optional[str] = None, pause: bool = False) -> int:
    def wait() -> None:
        if pause:
            input("\n  [Enter] ")

    print(BANNER)
    print("VERITAS demo — the cascade.            Trust is conserved.")
    print(BANNER)
    print(SYNTHETIC)

    engine = Engine()
    vkg = VKG()
    ids = build_supply_chain(engine, vkg)
    frames: List[Tuple[str, Dict[str, str]]] = []

    print()
    print("ACT 1 — the board is green")
    print("-" * 78)
    print(_board(vkg, ids, "14 judgments, 3 organisations, 1 dependency graph:"))
    frames.append(("Act 1 — nominal: every claim certified, every premise supported", _state(vkg)))
    fan = vkg.fan_out()
    top = max(ids, key=lambda n: fan[ids[n]])
    print(f"\n  Highest-leverage judgment (fan-out {fan[ids[top]]}): "
          f"{vkg.judgments[ids[top]].label}")
    print("  That number is where an attestation signature is worth buying —")
    print("  centrality is computed, not intuited.")
    wait()

    print()
    print("ACT 2 — the supplier revises one number")
    print("-" * 78)
    print("  ValveCo: 'batch 7742 brackets test at 200 MPa, not 250.'")
    print("  One call: vkg.supersede(yield_judgment, revised_judgment).")
    lib2 = Provenance.library("valveco-batch-7742", "2026-B", "ValveCo material cert, batch 7742")
    revised = _j(
        "bracket yield strength within batch cert (rev B)", "ValveCo",
        "Bracket.yield_strength = 200[MPa]",
        (_b("Bracket.yield_strength", "MPa", 200, lib2),),
        statement="Batch 7742 bracket yield strength is 200 MPa per material cert",
    )
    rid = vkg.add(revised)
    vkg.record(rid, engine.certify(revised).verdict)
    blast = vkg.supersede(ids["yield"], rid, "batch 7742 material cert")
    print(f"\n  Blast radius: {len(blast)} of {len(ids)} judgments, computed in one")
    print("  reachability pass — no meeting, no email thread, no tribal memory:")
    for jid in blast:
        print(f"      -> {vkg.judgments[jid].label}")
    frames.append((
        "Act 2a — supersession: the revised datum stales its entire forward cone",
        _state(vkg),
    ))

    # Re-certify the cone against the revised datum. The stress judgment now
    # carries the new yield value; everything else re-checks unchanged.
    stress2 = _j(
        "bracket stress within 1.5x margin of supplier yield", "OrbitalWorks",
        "Bracket.stress <= Bracket.yield_strength / 1.5",
        (_b("Bracket.stress", "MPa", 150, Provenance.artifact("b3:fea-run-0091", "FEA run 0091")),
         _b("Bracket.yield_strength", "MPa", 200, lib2)),
        assumptions=(rid,),
        statement="Worst-case bracket stress 150 MPa against batch-7742 yield",
    )
    sid = vkg.add(stress2)
    c2 = engine.certify(stress2)
    vkg.record(sid, c2.verdict)
    vkg.supersede(ids["stress"], sid, "recheck against batch 7742")
    # Repoint the cone: judgments that assumed the old stress claim now assume
    # the new one (their propositions are unchanged; their premise moved).
    for e in list(vkg.edges):
        if e.type is EdgeType.DEPENDS_ON and e.dst == ids["stress"] and e.src != sid:
            vkg.edges.remove(e)
            vkg.link(EdgeType.DEPENDS_ON, e.src, sid, "premise superseded")
        if e.type is EdgeType.DEPENDS_ON and e.dst == ids["yield"] and e.src == sid:
            pass
    for jid in blast:
        if jid in (ids["yield"], ids["stress"]):
            continue
        vkg.validity[jid] = "current"  # re-examined below by propagation
    ids["yield"], ids["stress"] = rid, sid

    print()
    print("  Re-check of the cone against batch 7742:")
    print(f"    150 MPa <= 200/1.5 MPa = 133.33 MPa?  ->  {c2.verdict.kind.value}")
    print(f"    ({c2.verdict.reason or 'the margin is gone: 150 > 133.33, exactly'})")
    print()
    print(_board(vkg, ids, "The prime's certification basis, after one supplier email:"))
    st = _state(vkg)
    frames.append(("Act 2b — re-check: the stress case fails; every dependent "
                   "conclusion is undermined, none is silently green", st))
    print()
    print("  Note what did NOT happen: mass and power stayed supported. The graph")
    print("  undermines exactly the cone that depends on the revised datum —")
    print("  no more (panic), no less (silent staleness).")
    wait()

    print()
    print("ACT 3 — repair, re-certify, replay")
    print("-" * 78)
    print("  OrbitalWorks thickens the bracket: new FEA shows 120 MPa worst case.")
    stress3 = _j(
        "bracket stress within 1.5x margin of supplier yield (bracket rev C)",
        "OrbitalWorks",
        "Bracket.stress <= Bracket.yield_strength / 1.5",
        (_b("Bracket.stress", "MPa", 120, Provenance.artifact("b3:fea-run-0107", "FEA run 0107")),
         _b("Bracket.yield_strength", "MPa", 200, lib2)),
        assumptions=(rid,),
        statement="Rev-C bracket worst-case stress 120 MPa against batch-7742 yield",
    )
    tid = vkg.add(stress3)
    c3 = engine.certify(stress3)
    vkg.record(tid, c3.verdict)
    vkg.supersede(sid, tid, "bracket rev C")
    for e in list(vkg.edges):
        if e.type is EdgeType.DEPENDS_ON and e.dst == sid and e.src != tid:
            vkg.edges.remove(e)
            vkg.link(EdgeType.DEPENDS_ON, e.src, tid, "premise repaired")
    for jid in vkg.stale():
        if jid not in (ids["yield"], sid):
            vkg.validity[jid] = "current"
    ids["stress"] = tid

    print(f"    120 MPa <= 133.33 MPa?  ->  {c3.verdict.kind.value} "
          f"at {c3.assurance.value}")
    print()
    print(_board(vkg, ids, "After the one repair the graph said was needed:"))
    frames.append(("Act 3 — repair: one judgment fixed, the cone re-certifies, "
                   "history preserved (nothing was deleted)", _state(vkg)))

    rr = verify_offline(c3)
    print()
    print("  And the certificate is not an assertion — it replays:")
    print(f"    verify_offline(cert) -> reproduced={rr.reproduced} "
          f"conservativity_ok={rr.conservativity_ok} proof_ok={rr.proof_ok}")
    print("  A stranger re-checks this on their hardware, offline, without")
    print("  trusting ValveCo, OrbitalWorks, Meridian — or us.")
    print()
    print(BANNER)
    print("The claim, in one sentence: when one number changes anywhere in a")
    print("supply chain, VERITAS computes exactly which conclusions die, proves")
    print("why, and replays the repair — instead of a review meeting finding out.")
    print(BANNER)

    if html:
        Path(html).write_text(_render_html(vkg, ids, frames), encoding="utf-8")
        print(f"\nself-contained visual -> {html}  (open in any browser; no network)")
    return 0


# ----------------------------------------------------------------- HTML export


def _render_html(vkg: VKG, ids: Dict[str, str], frames: List[Tuple[str, Dict[str, str]]]) -> str:
    """One file, zero dependencies, works from file:// on an air-gapped laptop."""
    order = list(ids.items())
    layer_of = {
        "yield": 0, "valve_mass": 0, "valve_power": 0,
        "stress": 1, "mount": 1, "prop_mass": 1, "prop_power": 1, "vibe": 2,
        "sys_mass": 3, "sys_power": 3, "structure": 3, "safety": 4,
        "cert": 5, "insurance": 6,
    }
    org_of = {n: vkg.judgments[j].label.split(":")[0] for n, j in order}
    cols: Dict[int, List[str]] = {}
    for n, _ in order:
        cols.setdefault(layer_of[n], []).append(n)
    pos: Dict[str, Tuple[int, int]] = {}
    width = 1180
    for layer, names in cols.items():
        for i, n in enumerate(names):
            x = 90 + layer * ((width - 260) // 6)
            y = 90 + i * 96 + (layer % 2) * 26
            pos[n] = (x, y)
    name_of_id = {jid: n for n, jid in ids.items()}
    edges = []
    for e in vkg.edges:
        if e.type is not EdgeType.DEPENDS_ON:
            continue
        a, b = name_of_id.get(e.src), name_of_id.get(e.dst)
        if a and b and a in pos and b in pos:
            edges.append((b, a))  # premise -> dependent, drawn left to right
    edges = sorted(set(edges))
    nodes_js = {
        n: {
            "x": pos[n][0], "y": pos[n][1], "org": org_of[n],
            "label": vkg.judgments[j].label.split(":", 1)[1],
        }
        for n, j in order
    }
    frames_js = [
        {"title": t, "state": {name_of_id[j]: s for j, s in st.items() if j in name_of_id}}
        for t, st in frames
    ]
    data = json.dumps({"nodes": nodes_js, "edges": edges, "frames": frames_js})
    return (
        """<!doctype html><meta charset="utf-8"><title>VERITAS — the cascade</title>
<style>
 body{background:#0b0e14;color:#d7dde8;font:15px/1.45 ui-monospace,Menlo,monospace;margin:0;padding:24px}
 h1{font-size:19px;letter-spacing:.06em;margin:0 0 2px} .sub{color:#7d8799;font-size:13px;margin-bottom:14px}
 .bar{margin:10px 0 16px} button{background:#151a24;color:#d7dde8;border:1px solid #2a3242;
   padding:8px 14px;margin-right:8px;font:inherit;cursor:pointer;border-radius:4px}
 button.active{border-color:#e8c15a;color:#e8c15a}
 #title{color:#e8c15a;min-height:22px;margin:6px 0 10px}
 svg{background:#0e1320;border:1px solid #1d2432;border-radius:6px}
 .node rect{rx:5;stroke-width:1.4}
 .ok rect{fill:#0f2b1c;stroke:#2fbf71}.ok text{fill:#9ae6b4}
 .failed rect{fill:#3a1114;stroke:#ef4444}.failed text{fill:#fda4af}
 .undermined rect{fill:#332508;stroke:#e8a23d}.undermined text{fill:#fcd34d}
 .stale rect{fill:#1c2130;stroke:#64748b}.stale text{fill:#94a3b8}
 .org{fill:#7d8799;font-size:10px}
 .edge{stroke:#33405a;stroke-width:1.2;fill:none;marker-end:url(#a)}
 .edge.hot{stroke:#ef4444;stroke-width:2}
 .legend{color:#7d8799;font-size:12px;margin-top:10px}
 .foot{color:#57607280;font-size:12px;margin-top:14px}
</style>
<h1>VERITAS — the cascade</h1>
<div class="sub">One supplier revision → computed blast radius → one repair → replayable proof.
Synthetic numbers; production propagation. Self-contained file; no network.</div>
<div class="bar" id="bar"></div><div id="title"></div>
<svg id="g" width="1180" height="640"><defs>
<marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
<path d="M0 0L10 5L0 10z" fill="#33405a"/></marker></defs><g id="edges"></g><g id="nodes"></g></svg>
<div class="legend">green = certified &amp; supported &nbsp;·&nbsp; red = FAIL (proved) &nbsp;·&nbsp;
amber = undermined (a premise died) &nbsp;·&nbsp; grey = superseded (history, never deleted)</div>
<div class="foot">Trust is conserved.</div>
<script>const D="""
        + data
        + """;
const NS="http://www.w3.org/2000/svg",E=document.getElementById("edges"),N=document.getElementById("nodes");
function el(t,a){const e=document.createElementNS(NS,t);for(const k in a)e.setAttribute(k,a[k]);return e}
const W=158,H=44;
for(const[a,b]of D.edges){const p=D.nodes[a],q=D.nodes[b];
 const x1=p.x+W,y1=p.y+H/2,x2=q.x,y2=q.y+H/2,mx=(x1+x2)/2;
 const path=el("path",{class:"edge","data-e":a+"|"+b,d:`M${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`});
 E.appendChild(path)}
for(const n in D.nodes){const d=D.nodes[n];const g=el("g",{class:"node ok",id:"n-"+n,transform:`translate(${d.x},${d.y})`});
 g.appendChild(el("rect",{width:W,height:H}));
 const t1=el("text",{x:8,y:17,"font-size":"10.5"});t1.textContent=d.label.slice(0,26);g.appendChild(t1);
 const t2=el("text",{x:8,y:31,"font-size":"10.5"});t2.textContent=d.label.slice(26,52);g.appendChild(t2);
 const o=el("text",{x:8,y:-5,class:"org"});o.textContent=d.org;g.appendChild(o);N.appendChild(g)}
const bar=document.getElementById("bar"),title=document.getElementById("title");
function show(i){const f=D.frames[i];title.textContent=f.title;
 document.querySelectorAll("#bar button").forEach((b,j)=>b.classList.toggle("active",i===j));
 for(const n in D.nodes){const s=f.state[n]||"stale";document.getElementById("n-"+n).setAttribute("class","node "+s)}
 document.querySelectorAll(".edge").forEach(p=>{const[a,b]=p.getAttribute("data-e").split("|");
  const bad=(f.state[a]==="failed"||f.state[a]==="undermined"||f.state[a]==="stale")&&f.state[b]!=="ok";
  p.classList.toggle("hot",bad&&i>0)})}
D.frames.forEach((f,i)=>{const b=document.createElement("button");b.textContent="Act "+(i+1);
 b.onclick=()=>show(i);bar.appendChild(b)});
let i=0;show(0);const auto=setInterval(()=>{i++;if(i>=D.frames.length){clearInterval(auto);return}show(i)},2600);
document.getElementById("bar").addEventListener("click",()=>clearInterval(auto));
</script>"""
    )
