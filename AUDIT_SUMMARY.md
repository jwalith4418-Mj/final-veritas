# VERITAS V5 — Engineering Due-Diligence & Adversarial Audit Summary

This repository was subjected to a multi-pass, uncompromising engineering
audit. Every claim was re-verified by execution; nothing was trusted on the
strength of documentation, prior audits, or CI badges. This file records what
changed and what was verified. Each change is a reviewable diff in the git
history (see `git log`).

## Verified end state (reproducible)

- **927 tests pass**, 0 skipped (`python -m pytest`)
- **Mutation: 132/155 = 85.2% raw, 100% adjusted, 0 real survivors**
  (`python tools/mutate.py`)
- **Coverage: ~78% branch-inclusive**, honest floor enforced at 75%
  (`python -m coverage run -m pytest && python -m coverage report`)
- **ruff**: clean (bug-catching rule set)
- **mypy**: strict on the safety-critical core (lattice, lra, ledger, vkg) — clean
- **Registry**: 31 equivalence entries, all content-pinned and bound to live mutants
- Tests pass under randomized ordering and 4-way parallel execution
- Wheel builds and ships the `py.typed` marker

## Real defects found and fixed

1. **Coverage-gate inflation (P0)** — CI reported 81% vs a true 71% by excluding
   never-imported modules from its own denominator. Fixed via explicit
   `[tool.coverage.run] source`.
2. **Mutation registry drift (P0)** — line-number-keyed equivalence registry
   drifted silently under edits. Re-keyed to content fingerprints with a
   `--check-registry` staleness gate. This re-keying **exposed a real solver
   bug** the old scheme had masked (a strict lower bound relaxed by a tying
   non-strict bound → `ModelUnsound` on a satisfiable system) — now fixed and
   pinned.
3. **`veritas verify` crashed on default install (P1)** — unused imports dragged
   in FastAPI (an optional extra). Removed; pinned by a dependency-blocking test.
4. **Dead-code logic bug in `signature.compose` (P1)** — a broken always-true
   filter, overwritten by a correct one, with no test on the affected output.
   Removed; behaviour pinned by a mutation-verified regression test.
5. **Unbounded-recursion DoS in the CEL-V parser (HIGH)** — a ~2 KB nested
   payload caused an uncaught `RecursionError` → HTTP 500 through the API.
   Bounded depth across all five recursion vectors; clean `ParseError`/400 now.
6. **ReqIF XXE / billion-laughs (hardened)** — untrusted-XML safety depended on
   an incidental stdlib default. Now an enforced invariant: DTDs refused before
   parsing, no new dependency.
7. **Misleading `check_conservativity` diagnostic (LOW)** — message described a
   weaker rule than the one enforced; corrected and exhaustively tested.
8. Python 3.10 CI job that could never install; root-running unpinned container
   (hardened: non-root, healthcheck, digest-pin discipline).

## Verified sound under attack (not merely assumed)

- Seven machine-checked theorems; T3's depth-3 bound proven complete, not sampled
- T4 monotonicity held on 330 unseen-seed / larger-graph cases
- **Ledger tamper-evidence**: six forgery attacks (forged leaf, wrong position,
  truncated tree size, tampered root, mismatched proof) all correctly rejected
- Zero-dependency runtime; determinism robust across `PYTHONHASHSEED`
- No `eval`/`exec`/`pickle`/`shell=True`; API body capped; XML attacks blocked

## One claim retracted during audit

The `scale_bench` closure-capture "bug" was verified to be a **false positive** —
the lambdas are consumed eagerly, so published timings stand. Flagging it as a
probable defect without tracing execution was an error, corrected on the record.
