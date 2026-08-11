# VERITAS Threat Model (V4.2)

This document makes the trust boundary explicit: what VERITAS trusts, what it
distrusts, what adversaries it defends against, and what residual risks remain.
Every claim here names the mechanism that enforces it or the test that pins it.
An assumption without a mechanism is listed as a **residual**, not hidden.

## 1. Trusted Computing Base (what we trust)

| Component | Trusted for | Why bounded |
|---|---|---|
| Python runtime + stdlib on the replay host | faithful arithmetic and hashing | pinned by `RUNTIME_DIGEST` in every replay bundle; mismatch is *reported*, never silent |
| BLAKE2b / CBOR canonicalisation | collision resistance, canonical form | standard primitives; swap path exists (§6 evolution) |
| The declared certified library snapshot (L4) | correctness of cited constants | content-addressed; supersession propagates via VKG dirty set |
| Human attestors | faithfulness of formalisation, evidence, environment | attestation is explicitly A3 — *agreement with named evidence, not truth*; the lattice prevents laundering it upward |
| The caller-supplied clock (`age_days`) | lifecycle decay computation | declared residual — see §5 |

Explicitly **not** trusted: LLM formalizers (compile plane output is UNTRUSTED
until attested and independently agreed — N-version discipline), the network
(the deterministic plane cannot import it; `test_purity.py`), VERITAS's own
operator (the ledger's external anchoring bounds what a compromised operator
can rewrite), and any single checker implementation (differential verification,
`resilience/differential.py`).

## 2. Adversary capabilities considered

| Adversary action | Defence | Mechanism |
|---|---|---|
| Forge or tamper with a certificate | detected | content addressing; `verify_offline` recomputes the verdict from the replay bundle |
| Rewrite emission history after compromise of VERITAS | bounded | hash-chained Merkle ledger anchored to an external transparency log; rewrite window ≤ anchor cadence (`ledger.py`) |
| Replay stale evidence as fresh | detected | frontier entries + supersession events; lifecycle plane caps effective assurance at A3 (`lifecycle/temporal.py`) |
| Launder weak evidence into a strong badge | prevented | Conservativity checked at emission; `ConservativityViolation` is release-blocking (`lattice.py`) |
| Smuggle instructions/values through prose | contained | compile plane is untrusted; every number requires typed provenance or is MISSING by construction (`judgment/model.py`) |
| Poison one checker implementation | detected on decisive claims | N-version disagreement raises `DifferentialIncident`; both versions quarantined |
| Force expensive verification (resource exhaustion) | bounded | `timeout_steps` per check; scheduler admits work only under an explicit budget with a proven ½-approximation bound (`scheduler.py`) |
| Compromise a signing key | contained after discovery | supersession of everything attested by the key; blast radius enumerable in one counterfactual query (`graph/counterfactual.py`) |

## 3. Attack surfaces

1. **The compile plane** — largest surface, lowest privilege. Its output enters
   the trusted plane only through attestation + N-version agreement.
2. **The certified library** — a poisoned constant is the classic supply-chain
   attack. Mitigation: versioned, content-addressed entries; supersession
   propagates invalidation; `rank_by_blast` identifies concentration of risk in
   advance.
3. **The ledger anchor channel** — delay attacks widen the rewrite window; the
   window is *reported*, so the attack degrades a bound rather than defeating
   detection.
4. **The decay policy** — an attacker who can set shelf lives to `NEVER`
   disables entropy accounting. The policy is versioned data whose hash appears
   in every `TrustState`; a dispute begins by comparing policy hashes.

## 4. Non-goals

VERITAS does not defend against: a fully compromised replay host lying to its
own operator about its own screen; covert channels in customer documents; or
denial of service against infrastructure VERITAS does not run. It also does not
claim the *requirements themselves* are the right requirements — faithfulness
is attested, never proved (this is the honest ceiling of the whole category).

## 5. Declared residuals

These are known, undetected-by-construction risks, kept in the open (the same
rows appear in `FAILURE_MATRIX.md` with detection `NONE (declared residual)`):

- **Clock**: the lifecycle plane trusts the supplied `age_days`. Pair
  deployments with an attested time source; disputes fall back to ledger anchor
  timestamps.
- **Key compromise before discovery**: signatures made by a stolen key are
  valid until revocation arrives. Bounded by revocation latency and made fully
  enumerable by the counterfactual engine afterwards.
- **Common-mode checker defects**: N-version helps only if implementations are
  genuinely independent; two ports of the same algorithm can agree on the same
  bug. Mitigated by requiring different *decision procedures* (interval vs SMT
  vs Monte Carlo), not different codebases of one procedure.

## 6. Evolution

Cryptographic primitives, decay policies, checker fleets and the planner table
are all versioned, content-addressed data referenced from certificates — the
stable interface is the certificate schema plus the lattice. A post-quantum
hash migration is a new `CERTIFICATE_VERSION` plus dual-hashing during the
transition window, not a redesign.
