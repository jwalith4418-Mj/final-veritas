# Architecture diff — V6.1 → V6.2

Scope note, stated first because it bounds everything below: this pass did **not**
restructure the judgment plane, the lattice, the ledger, the CEL-V pipeline, or
the Gemini trust boundary. Those were examined and found sound. Four things
changed, and each one closes a gap between an architectural *claim* and what the
code could actually support.

---

## 1. The demo moved from `rehearsed` to `gated`

**Before.** `showtime.py` was a leaf: imported by `cli.py`, imported by nothing
else, and — uniquely in the tree — reached by no test. It sits downstream of
almost everything:

```
ingest ──┐
celv/lra ├─→ engine ─┐
graph/vkg┤           ├─→ showtime ──→ cli
gemini/* ┘           │
certification/packs ─┘
```

Every one of those upstream modules is well tested. That is exactly what made
the gap dangerous: each dependency was individually verified, so the *composition*
looked safe, and nothing asserted that the composition still told the intended
story. A refactor in `repair` that changed which proposals the LRA solver rejects
would pass every existing test and silently gut Act 3.

**After.** `showtime` gained a second interface alongside its rendering one:

| Existing | Added |
|---|---|
| `render_terminal(res)` | `res.normalised()` |
| `render_html(res)` | `diff_golden(observed, golden)` |
| `res.as_dict()` | `check_golden(res, path)` / `write_golden(res, path)` |

The architectural point is the split between `as_dict()` and `normalised()`.
`as_dict()` is the *presentation* serialisation — it keeps timings, because a
viewer wants them. `normalised()` is the *comparison* serialisation — it
redacts them, because a gate cannot use them. Conflating the two is why demo
transcripts are normally ungateable, and separating them is what makes the
golden file possible at all.

`ShowtimeResult` also now carries `evidence_pack_digest` rather than having the
gate hash the rendered Markdown. Hashing the render would have coupled the demo
gate to the pack's *formatting*; hashing the content digest couples it to the
pack's *content*, which is the thing worth pinning.

**Consequence.** The demo is now a build artefact with the same standing as a
unit test, and drift is reported as a field path rather than as a diff of blobs.

## 2. `CheckRequest` gained a resource dimension

**Before.** `CheckRequest` carried `seed`, `timeout_steps`, `library_snapshot` —
*correctness* parameters. L3's sample budget was a module constant.

This was a genuine architectural omission, not a missing knob. `timeout_steps`
already establishes the principle that a request may bound the work a checker
does; L3's budget is the same kind of quantity and was the one case where it was
frozen. The result was a checker that could not be exercised at any price a test
could pay, and the coverage number simply recorded that fact.

**After.** `samples: Optional[int] = None`, `None` meaning the checker's default.
The budget is recorded in the verdict's replay bundle, so the trade — narrower
interval for more time — is made **visible in the certificate** rather than
hidden in a constant. This is the same discipline the rest of the system applies
to assurance: state what you paid for, don't imply you paid more.

**Consequence.** L3 is exercisable end-to-end in seconds. Its statistical
properties are pinned separately, by tests against the pure `wilson_interval`
function that need no sampling at all — which is the right layering and was not
available before.

## 3. The soundness boundary inside L3 is now explicit

**Before.** L3 used one numeric helper set for two jobs with different
requirements:

- **deciding** — computing the confidence interval that the verdict rests on.
  Requires *soundness*: bounds must be outward.
- **sampling** — drawing from a declared distribution. Requires *determinism*:
  replay must be bit-identical across machines. Does **not** require soundness,
  because the sampling error is inside the reported interval by construction.

Both went through `_ln_f` / `_sqrt_f`, which are built for the first job. Paying
soundness-grade precision on the sampling path cost several thousand exact
rational operations per draw and bought nothing, since the module's own docstring
already declares the draw an estimate.

**After.** The two paths are separated and each is documented with the property
it actually needs:

```
decide  → sound_z()      → _ln_bounds upper end, rational_sqrt(up=True)
                           → grid-quantised UPWARD only
sample  → _ln_sample()   → _ln_bounds midpoint at reduced iterations
                           → grid-quantised (nearest), no libm
```

Both remain exact-rational, so the cross-platform replay guarantee is unchanged.
Quantisation direction is the load-bearing detail: on the deciding path every
rounding is *up* (wider interval, decisions can only become `INCONCLUSIVE`); on
the sampling path nearest-rounding is admissible precisely because that path
carries no soundness obligation.

**Consequence.** A future reader can tell which numeric helper they are allowed
to make faster. Before, the answer required deriving the A2 argument from
scratch.

## 4. Evidence packs became content-addressed

**Before.** An `EvidencePack` was identified only by its bytes, and its bytes
included a wall-clock generation time. The pack was therefore *outside* the
content-addressing scheme that every other artefact in the system lives inside —
judgments, certificates, ledger leaves and library entries are all addressed by
content, and the pack, the one artefact that leaves the building and goes to a
regulator, was not.

**After.**

```
EvidencePack
├─ generated_utc   ← explicit arg > SOURCE_DATE_EPOCH > wall clock
└─ content_digest  ← sha256 over the canonical body, generated_utc EXCLUDED
```

This brings the pack into line with the rest of the system: identity is derived
from what a thing *asserts*, not from when it was serialised. It also makes the
README's central invitation — *check it without trusting us* — mechanically
followable for packs, which it previously was not.

**Consequence.** "Re-derive the pack and compare" became a one-field comparison
instead of an unfollowable instruction.

---

## What did not change, and why

| Considered | Verdict |
|---|---|
| Restructuring the Gemini trust boundary | No. `test_purity.py` enforces it structurally — the verdict-emitting plane cannot import the Gemini plane, so there is no edge to audit. The property is stronger than anything a reorganisation would add. |
| Replacing exact rationals with floats in L3 | No. It would be far faster and would break the stated bit-identical cross-platform replay guarantee, because libm transcendentals differ between platforms. The guarantee is load-bearing for the certificate's replay bundle. |
| Adding a plugin/SDK layer | No. There is no second consumer yet. A plugin architecture built before its second implementer encodes one caller's assumptions as an interface and is harder to remove than to add. |
| Merging `checkers/interval.py` helpers into L3 | No. They are shared with L1, which has genuinely different soundness requirements; merging would couple them. |

## Residual, stated plainly

- **L3 remains slow.** ~43 ms/draw after a 2.3× improvement; a full-budget
  20 000-sample check is still ~14 minutes. The remaining cost is `_cos` at 24
  terms and `rational_sqrt` at 20 digits in `_box_muller`. Not fixed.
- **L3 coverage is 68%, not higher.** The uncovered remainder is largely the
  `triangular` / `lognormal` distribution branches and the `_bracket_check`
  soundness-incident path, which needs a constructed L1/L3 disagreement. Not
  written.
- **`cli.py` is at 55%.** The largest remaining untested surface. Not addressed
  in this pass.
- **The `stated is None` branch in L5** is reachable only via an interval
  binding, which is now tested — but it was one construction away from being
  dead code, and it is worth deciding whether it should be an explicit
  `UNVERIFIABLE` instead of a silent `continue`. Not changed.
