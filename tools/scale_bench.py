"""
Scale benchmark: measured latency curves for the graph plane (V4.2, Gap 10).

"Many architectures claim horizontal scalability. What matters is evidence."
This tool builds deterministic synthetic judgment DAGs (layered, fan-in 2,
seeded ids — no RNG imports, a counter-based construction) at increasing sizes
and measures the three operations whose complexity claims appear in the docs:

  * `VKG.propagate`      — claimed O(|V|+|E|)
  * `VKG.dirty_set`      — claimed O(|affected|)
  * `what_if` (root)     — dirty_set + topo restriction

Output: JSON rows {n, edges, propagate_ms, dirty_root_ms, whatif_ms,
ms_per_node} and a markdown table. Linear-time claims are checked the honest
way: ms_per_node should be ~flat as n grows; the table lets a reader verify
rather than trust.

Usage:  PYTHONPATH=src python tools/scale_bench.py [--sizes 100 1000 5000 10000]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from veritas.celv import parse_prop
from veritas.graph.counterfactual import what_if
from veritas.graph.vkg import VKG
from veritas.judgment.model import Judgment, Kind


def build_graph(n: int) -> tuple[VKG, str]:
    """Layered DAG: node i depends on nodes i-1 and i-2 (fan-in 2), so
    |E| ≈ 2n and the root's blast radius is the whole graph — worst case."""
    g = VKG()
    ids: list[str] = []
    for i in range(n):
        deps = tuple(ids[j] for j in (i - 1, i - 2) if j >= 0)
        j = Judgment(
            kind=Kind.CONSISTENCY,
            proposition=parse_prop(f"x <= {i + 1} [m]"),
            assumptions=deps,
            label=f"n{i}",
        )
        ids.append(g.add(j))
    return g, ids[0]


def _ms(fn) -> float:
    t0 = time.perf_counter()
    fn()
    return (time.perf_counter() - t0) * 1000.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[100, 500, 1000, 5000, 10000])
    ap.add_argument("--json", help="write raw rows here")
    args = ap.parse_args()

    rows = []
    for n in args.sizes:
        g, root = build_graph(n)
        row = {
            "n": n,
            "edges": len(g.edges),
            "propagate_ms": round(_ms(g.propagate), 2),
            # `g` and `root` are bound as default arguments rather than captured.
            # Both lambdas are invoked EAGERLY by `_ms` within this same
            # iteration, so free-variable capture would in fact observe the
            # correct values here -- ruff's B023 is a false positive at this call
            # site. Binding them anyway removes the latent hazard: if either
            # lambda were ever stored and called after the loop advanced, capture
            # would silently measure the last graph. Defaults make the timing
            # robust to that refactor and cost nothing.
            "dirty_root_ms": round(_ms(lambda g=g, root=root: g.dirty_set([root])), 2),
            "whatif_root_ms": round(_ms(lambda g=g, root=root: what_if(g, [root])), 2),
        }
        row["propagate_us_per_node"] = round(1000 * row["propagate_ms"] / n, 2)
        rows.append(row)
        print(row)

    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")

    print("\n| n | edges | propagate (ms) | dirty_set root (ms) | what_if root (ms) | propagate µs/node |")
    print("|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        print(
            f"| {r['n']} | {r['edges']} | {r['propagate_ms']} | {r['dirty_root_ms']} "
            f"| {r['whatif_root_ms']} | {r['propagate_us_per_node']} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
