# VCF-1 — the VERITAS Certificate Format, version 1

**Status:** stable draft · **Reference implementation:** VERITAS 6.0.0 ·
**Independent verifier:** [`vcf_verify.py`](../../vcf_verify.py) (Apache-2.0) ·
**Conformance suite:** [`tests/test_conformance.py`](../../tests/test_conformance.py)

---

## 0. Why a format, and why this one is licensed away

A certificate that only its issuer's software can check is a receipt. The claim
VERITAS makes — *a stranger can re-check this offline, on their hardware,
without trusting us* — is only true if there exists a checker the stranger
controls. This document specifies the format precisely enough that such a
checker can be written from the text, and `vcf_verify.py` is one, written that
way, sharing no code with the engine.

The engine is proprietary. **This format and its verifier are Apache-2.0.** That
asymmetry is deliberate and it is the commercial strategy, not a concession:
a format is worth what its acceptance is worth, and acceptance is impossible
while checking requires a licence. A supplier must be able to verify a prime's
certificate at zero cost and zero procurement, or certificates never cross the
organisational boundary and there is no plane — which is
[kill-signal 4](../STRATEGY.md).

Two independent implementations that agree are the only evidence a
specification is real. That is the WebAssembly discipline: **the specification
is the test suite.**

---

## 1. Scope

VCF-1 defines:

* the **canonical encoding** under which a judgment has a stable identity (§4);
* the **document structure** of a certificate (§5);
* eight **normative rules** every conforming certificate satisfies (§6);
* the **ledger commitment** format that makes a certificate's history
  independently auditable (§7).

VCF-1 does **not** define how a verdict is computed. A conforming verifier
re-checks that a certificate is internally consistent, correctly addressed,
non-over-claiming and committed to a published history. It does **not** re-run
the decision procedure. Re-deciding is what `veritas verify` and the
`ReplayBundle` are for; the two are complementary and neither subsumes the
other.

> **What this means in practice.** A conforming verifier detects a *forged* or
> *corrupted* certificate. It does not detect a *sound* certificate about a
> false premise — nothing can, and any format claiming otherwise is lying about
> what a signature is.

---

## 2. Terminology

| Term | Meaning |
|---|---|
| **judgment** | the question: a proposition, its bindings, its assumptions, its profile |
| **certificate** | a judgment, the verdict reached, and the derivation that reached it |
| **derivation** | an ordered sequence of steps, each carrying an assurance class |
| **assurance class** | one of `A0 A1 A2 A3 UNTRUSTED` (§3) |
| **content address** | `b3:` + hex BLAKE2b-256 of the canonical encoding (§4) |

`MUST`, `MUST NOT`, `SHOULD` and `MAY` are as in RFC 2119.

---

## 3. The assurance lattice

### 3.1 Classes

```
A0  Proved     a theorem of the declared theory, with a checkable proof object
A1  Enclosed   a sound over-approximation
A2  Sampled    a statistic with a declared seed and interval
A3  Attested   a named party put their signature to it
UNTRUSTED      below the lattice — including everything a language model said
```

Totally ordered, `A0 > A1 > A2 > A3 > UNTRUSTED`. A conforming verifier MUST
reject any class outside this set. There is no extension point: a format whose
trust vocabulary can be extended by the issuer has no trust vocabulary.

### 3.2 Meet

`meet(S)` is the weakest element of `S`. **The empty meet is `UNTRUSTED`** —
fail closed. A derivation with no steps carries no evidence, and carrying no
evidence is not the same as carrying good evidence.

---

## 4. Canonical encoding

The identity of a judgment is a hash of bytes, so the bytes must be a function
of the value alone.

1. Encode as **deterministic CBOR**, RFC 8949, definite-length only.
2. **Map keys** are sorted length-first, then bytewise over their encoded form.
3. **Integers** use the shortest head. Values outside 64-bit range use CBOR tag
   2 (bignum) or tag 3 (negative bignum).
4. **Floats are unrepresentable.** An encoder MUST raise rather than emit one.
   Every rational in VCF-1 is an integer pair `[numerator, denominator]`.
5. Hash with **BLAKE2b, 32-byte digest**. Render as `"b3:" + hex`.

> Rule 4 is not fastidiousness. This format exists to stop precision claims from
> exceeding precision evidence, and IEEE-754 is the single most common way a
> system quietly reports a number it did not compute. `0.1 + 0.2` is where
> over-claiming starts.

The reference encoder is ~60 lines and lives in-tree rather than as a
dependency, because an identity that changes with the presence or version of a
third-party package is not an identity. It is cross-checked byte-for-byte
against `cbor2` by the conformance suite.

### 4.1 Judgment identity

```
judgment_id = "b3:" + blake2b_256( cbor_canonical( certificate["judgment"] ) )
```

The `judgment` object is the **normative form**: exactly the keys `v`, `kind`,
`proposition`, `bindings`, `assumptions`, `profile`. Bindings are sorted by
`symbol`; assumptions are sorted. Nothing else contributes to identity — not the
verdict, not the timestamp, not the issuer. **The same question asked twice has
the same name**, which is what makes cross-organisation deduplication and
supersession possible at all.

---

## 5. Document structure

```jsonc
{
  "v": "2.0.0",
  "judgment_id": "b3:…",
  "judgment": {
    "v": "2.0.0",
    "kind": "SATISFACTION",
    "proposition": [ /* canonical AST */ ],
    "bindings": [
      { "symbol": "Beam.stress", "unit": "MPa",
        "value": [120, 1],
        "provenance": { "kind": "ARTIFACT", "locator": "b3:…", "citation": "" } }
    ],
    "assumptions": [],
    "profile": "core"
  },
  "verdict": {
    "verdict": "PASS",
    "assurance": "A0",
    "margin": "140000000/3",
    "proof": { "type": "interval_enclosure", "exact": true, "enclosures": { … } },
    "checker": "L1.interval",
    "checker_version": "1.0.0"
  },
  "assurance": "A3",
  "conditions": [ { "type": "evidence", "text": "…", "discharged_by": "" } ],
  "derivation": [
    { "stage": "canonicalisation",   "detail": "…", "assurance": "A0", "preservation": "by-construction" },
    { "stage": "binding-evidential", "detail": "Beam.stress is evidence from ARTIFACT(b3:…)",
      "assurance": "A3", "preservation": "not-applicable" }
  ],
  "replay": { … }
}
```

Note the two assurance fields and that they differ. `verdict.assurance` is what
the **checker** achieved: the arithmetic `120 ≤ 166⅔` really is a theorem.
`assurance` is what the **certificate** may claim: `A3`, because one input came
from a handbook. *The arithmetic being a theorem does not launder the evidence.*
Rule R4 is the mechanical form of that sentence.

---

## 6. The rules

A verifier is **conforming** if it implements all of them and rejects on any
failure. Each maps to a check emitted by `vcf_verify.py`.

| Rule | Name | Statement |
|---|---|---|
| **R1** | identity | `judgment_id` equals the content address of `judgment` (§4.1) |
| **R1b** | certificate identity | `id` equals the content address of the normative subset (§6.2) |
| **R1c** | unbound fields | the verifier MUST name every field `id` does not cover |
| **R2** | conservativity | `assurance` equals `meet` over every `derivation[*].assurance` |
| **R3** | untrusted floor | if any derivation step is `UNTRUSTED`, `assurance` is `UNTRUSTED` |
| **R4** | no upgrade | `assurance` is never **stronger** than `verdict.assurance` |
| **R5** | exactness | no IEEE-754 float appears anywhere in the document |
| **R6** | totality | `verdict.verdict` ∈ {`PASS`,`FAIL`,`INCONCLUSIVE`,`UNVERIFIABLE`,`AMBIGUOUS`} |
| **R7** | attestation named | every `A3` step names the evidence it attests to |
| **R8a** | chain order | every leaf's `prev_chain` links to the previous leaf; the head matches |
| **R8b** | anchored root | the recomputed Merkle root does not contradict a published anchor (§7.5) |
| **R8c** | membership | the certificate appears as a leaf in this ledger |

**R2 is the format's entire reason for existing.** It is the machine-checkable
form of *trust is conserved*, and — this is the part worth pausing on — it is
checkable **by a party who does not trust the issuer**, from the published JSON,
with no access to the engine, the inputs, or the network.

**R6 has no `ERROR` and no `null`.** `UNVERIFIABLE` and `AMBIGUOUS` are verdicts,
not failures: *"something is missing and here is exactly what"* and *"your
sentence has two readings and I will not pick one"* are answers. A format
without them forces every checker into a two-valued lie.

### 6.1 Conformance statement

An implementation claiming VCF-1 conformance MUST state which rules it checks.
An implementation checking fewer than R1–R7 **including R1b** MUST NOT describe
itself as a VCF-1 verifier. R8 is conditional on a ledger being supplied.

### 6.2 R1b — binding the answer, not only the question

**R1 binds what was asked. R1b binds what was answered.** The distinction was
found the hard way: a verifier implementing R1–R8 as first published accepted a
certificate whose `verdict` had been edited from `FAIL` to `PASS`. Every rule
passed, because no rule recomputed the certificate's own identity. Any
independent implementation written against the earlier text has that hole, which
is why R1b is normative rather than advisory.

`id` is the content address (§4.1) of exactly these fields, and no others:

```
v, judgment_id, judgment, verdict, assurance,
conditions, derivation, replay, frontier, epoch
```

Fields outside that set — `reading`, `rendered`, `attestations`, `validity`,
`kind_question`, `assurance_meaning`, `trust_boundary_step` — are **presentation
or annotation, and are NOT covered by the signature.** R1c requires a verifier
to say so out loud, listing them, so that a reader cannot mistake the
human-readable `reading` line for evidence. A format that lets prose ride along
unsigned beside a proof has handed the reader a claim it never checked.

---

## 7. Ledger commitment

### 7.1 Leaf encoding

A leaf commits to exactly six fields, canonically encoded per §4:

```
{ event, subject_hash, epoch, seq, prev_chain, code }
```

`event` ∈ {`certificate`, `supersession`, `revocation`, `void`, `override`}.
`subject_hash` is **always a hash, never content** — the leaf type is
structurally incapable of carrying a proposition, a binding or a document span.
Extra fields present in a dump are ignored by the commitment and therefore
cannot be smuggled into history.

### 7.2 Merkle root

Level 0 is `H(0x00 ‖ leaf_bytes)` per leaf. Each level pairs adjacent nodes as
`H(0x01 ‖ left ‖ right)`. **The last node of an odd-length level is promoted
untouched**, not duplicated — this differs from RFC 6962 and a verifier that
assumes duplication will compute a different root and reject valid history.
Empty tree root is `b3:` + 64 zeros.

### 7.3 Hash chain

Independent of the tree, on purpose: **the tree proves membership, the chain
proves order.**

```
chain₀ = "b3:" + 64×"0"
chainᵢ₊₁ = "b3:" + hex(blake2b_256( chainᵢ.utf8 ‖ leaf_bytesᵢ ))
```

A verifier MUST check `seq == i` and `prev_chain == chainᵢ` at every leaf.

### 7.5 R8b severity — absence is not contradiction

R8b has **three outcomes**, and collapsing them is a conformance error that
makes a verifier useless in practice:

| Ledger state | Outcome | Why |
|---|---|---|
| root matches an anchor carrying an `external_ref` | **pass** | the root was published where the issuer cannot retroactively change it |
| root matches an anchor with no `external_ref` | **warn** | a *local* anchor. The issuer holds both the leaves and the anchor and can recompute either, so this binds every party except the issuer |
| ledger carries no anchor at all | **warn** | nothing has been notarised. The certificate is unaffected; this is a statement about the ledger |
| root **contradicts** a published anchor | **fail** | history has been rewritten since it was committed |

A verifier that fails a certificate merely because its ledger is un-notarised
rejects every certificate any implementation produces before it has published a
root anywhere — which is what the reference implementation did, making its own
worked example unreproducible. **Absence of evidence of notarisation is not
evidence of tampering**, and the format distinguishes them.

The warn cases MUST still be reported. Silently passing an un-anchored ledger
would let the weaker property pass for the stronger, which is the failure this
whole document exists to prevent.

### 7.4 What R8 actually establishes — and what it does not

A rewritten leaf breaks §7.2 **and** §7.3 independently, so a forger who repairs
one still fails the other. That is the mechanical content of "even the issuer
cannot rewrite history."

The honest boundary: it holds only **up to the last published anchor**. History
appended after the newest anchor is forgeable by whoever controls the ledger,
and the anchor cadence is exactly the width of that window. `vcf_verify.py`
reports this in the failure text rather than burying it — an unanchored ledger
is not a corrupted one, it is an *un-witnessed* one, and a verifier that renders
those identically is lying about which risk you are carrying.

---

## 8. Worked verification

```console
$ python3 vcf_verify.py cert0.json --ledger ledger.json
PASS  cert0.json
  R1   ok   identity           recomputed b3:a4cfa34f9a8ad137…
  R2   ok   conservativity     meet over 9 derivation step(s) = A3; declared A3
  R3   ok   untrusted-floor    0 untrusted step(s): none
  R4   ok   no-upgrade         checker reported A0; certificate published A3
  R5   ok   exactness          no float anywhere in the document
  R6   ok   totality           verdict kind 'PASS'
  R7   ok   attestation-named  2 attested step(s) named
  R8a  ok   chain-order        3 leaves link in order to b3:7c08e76c134c5…
  R8b  ok   anchored-root      recomputed root b3:fa2f5978d084a… matches anchor at size 3
  R8c  ok   membership         recorded at seq 0
```

Three forgeries, each caught by the implementation that did not produce the
certificate:

| Tamper | Detected by | Reported as |
|---|---|---|
| badge `A3` → `A0` | R2 | `meet over 9 steps = A3; declared A0` |
| binding `120` → `10` | R1, R1b | stored ≠ recomputed content address |
| verdict `FAIL` → `PASS` | **R1b** | the answer is inside the certificate's content address |
| `derivation` truncated | R1b, R2 | identity fails; meet no longer yields the declared class |
| history erased, chain recomputed | R8b | a root committed before the edit contradicts the rewrite |
| ledger leaf rewritten | R8a **and** R8b | chain link broken; root matches no anchor |

Reproduce all of it: `python -m pytest tests/test_conformance.py`.

---

## 9. Versioning

VCF is versioned independently of VERITAS. A change that alters any byte
contributing to §4.1 is a **major** version — it renames every judgment in the
world and is therefore a decision about the whole ecosystem, not a release note.
Additive fields outside the normative form are minor and MUST NOT change
identity. A conforming verifier MUST reject a document whose `v` major it does
not implement, rather than checking it partially.

---

## 10. Implementing VCF-1

1. Read §3, §4, §6.
2. Write your encoder. Check it against `tests/test_conformance.py`.
3. Publish which of R1–R8 you check.
4. Open an issue with your implementation. Interoperability is the asset; we
   would rather have three verifiers than one.

*Trust is conserved — including in the format that carries it.*
