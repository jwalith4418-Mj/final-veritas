# The flywheel, measured — a negative result

**Status: the compounding claim is NOT substantiated. The gate that keeps it safe
IS.**

`docs/STRATEGY.md` argues the moat as a mechanism: every phrasing that defeats
the deterministic parser is mined into a corpus pattern, the corpus is an asset a
competitor cannot obtain by forking the repository, and verification therefore
gets cheaper the more you verify.

`tools/flywheel_bench.py` was written to measure that. It measures it as flat.
This document records the result rather than the intention, because a moat
asserted is a moat that has not been checked, and this repository's entire
posture is that claims are cheap.

---

## What was measured

Flywheel benchmark — does the corpus compound?

Generated phrasings, seeded and bit-reproducible. Measures whether MINED
patterns generalise to phrasings they were not derived from, on the free
deterministic path only. No model was called. See the module docstring for
what this does and does not establish.

seed = 20260727

| round | presented | read free | coverage | LLM calls /100 | est. $/100 | patterns + | relations + | corpus | lexicon |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 60 | 0 | 0% | 100.0 | $0.0210 | 9 | 0 | 18 | 0 |
| 2 | 60 | 0 | 0% | 100.0 | $0.0210 | 0 | 0 | 18 | 0 |
| 3 | 60 | 0 | 0% | 100.0 | $0.0210 | 0 | 0 | 18 | 0 |
| 4 | 60 | 0 | 0% | 100.0 | $0.0210 | 0 | 0 | 18 | 0 |
| 5 | 60 | 0 | 0% | 100.0 | $0.0210 | 0 | 0 | 18 | 0 |
| 6 | 60 | 0 | 0% | 100.0 | $0.0210 | 0 | 0 | 18 | 0 |

Coverage moved 0% -> 0% over 6 rounds.
Model calls per 100 requirements moved 100.0 -> 100.0 (+0.0).
Corpus grew 9 -> 18 patterns, every addition admitted only on a machine-checked equivalence proof.

No flywheel regression: growth introduced no reading that disagreed with the baseline. Coverage rose and correctness did not move, which is the only property that makes a self-improving loop safe inside a verification tool.

PRE-EXISTING MISREADINGS: 39. The shipped parser reads these
*incorrectly* rather than declining them — a confident wrong answer, not an
abstention. These predate any mining, so they are not a flywheel failure; they
are a defect in the core corpus that adversarial phrasing exposed, and they are
reported because a misreading counts as coverage and therefore hides from every
coverage metric this project publishes. Sample:
  - round 1: 'Harness B is to be designed such that its dry mass does not go beyond 150 kg.' read as Harness.B = 150[kg] but baseline is Harness_B.dry_mass <= 150[kg]
  - round 1: 'Panel A is to be designed such that its peak current does not go beyond 250 MPa.' read as Panel.A = 250[MPa] but baseline is Panel_A.peak_current <= 250[MPa]
  - round 1: 'The specified upper bound on the peak current of Strut 7 is 12 A.' read as Strut_7.specified_upper_bound_on_the_peak_current = 12[A] but baseline is Strut_7.peak_current <= 12[A]
  - round 1: 'The specified upper bound on the peak power of Harness B is 45 W.' read as Harness_B.specified_upper_bound_on_the_peak_power = 45[W] but baseline is Harness_B.peak_power <= 45[W]
  - round 1: 'The specified upper bound on the peak current of Tank 3 is 12 A.' read as Tank_3.specified_upper_bound_on_the_peak_current = 12[A] but baseline is Tank_3.peak_current <= 12[A]


---

## Diagnosis

Coverage did not move because of an interaction between two things that are each
individually correct:

1. **A verdict requires a semantic majority.** `NVersionCompiler` emits a
   judgment only when `agreement * 2 > n` — with three framings, two must agree.
   A single framing reading a sentence is not evidence, and treating it as
   evidence is precisely what §8.2 forbids.
2. **Only one framing consulted a learnable asset.** Framing A matches
   whole-sentence patterns from the corpus. Framings B and C do not use the
   corpus at all. So mining lifted hard sentences from *zero* readers to *one* —
   and one of three is never a majority.

The obvious repair — let the mined asset feed a second framing — was implemented
(`RelationKeywordFormalizer.learned`, `flywheel.mine_relation`) and **also did not
move the curve**, for a different reason: what fails on these phrasings is not
framing C's relation vocabulary but its *operand extraction*. Given
"Bus 1 shall have a dry mass of not more than 150 kg", it correctly learns that
"of not more than" signals `<=`, then splits the head into subject `Bus` and
property `1_shall_have_a_dry_mass`. Teaching it the connective does not teach it
the grammar.

So the honest statement is:

> Corpus mining raises the number of framings that can read a sentence. Coverage
> rises only when that number crosses the agreement threshold. On the adversarial
> phrasings measured here it does not, and no amount of mining into a single
> framing will make it.

## What this does not mean

* The **gate works.** Across every run, `flywheel_regressions` is empty: no mined
  pattern has ever produced a reading that disagreed with the baseline the fleet
  already agreed on. Growth added no error. That is the property that makes a
  self-improving loop safe to have inside a verification tool at all, and it is
  the harder half to get right.
* The **mechanism is not wrong, it is insufficient.** A corpus that fed two
  *structurally different* framings — not one framing plus a lexicon for another,
  but two framings that independently improve — would cross the threshold. That
  is a real design, it is written down in the module docstrings, and it is not
  built.
* The **instrument ships.** `--assert-declining` turns the claim into a build
  failure. It is deliberately **not** wired into CI, because it would be red, and
  a permanently-red check is a check everyone learns to ignore. It is wired into
  the next person who wants to make this claim.

## What the attempt found that was worth more than the claim

Two real defects in the shipped parser, neither of which any coverage metric
would ever have shown:

1. **Normal-form mismatch (`gemini/flywheel.py`).** Mined patterns anchored on a
   trailing full stop that `Corpus.match` strips before searching. Every mined
   pattern matched exactly one string — the one it was derived from. The
   coverage curve being *flat rather than noisy* is what exposed it.

2. **First-match instead of first-success (`compile/formalizers.py`).** Framing C
   selected the first relation keyword that *matched* rather than the first that
   *worked*. Because the generic equality keyword matches the bare word "is",
   a sentence like

   > Panel A is to be designed such that its dry mass does not go beyond 980 kg.

   was read as `Panel.A = 980[kg]` — a confident, wrong, *equality* reading of an
   upper bound, on a property called "A". Not an abstention. A misreading.

   The benchmark counted **39** of these in six rounds; the fix brings it to
   **29**, and those 29 are a different and more interesting case (below). They are invisible to
   every coverage metric this project publishes, because a misreading *counts as
   coverage*. Fixed by trying alternatives when the selected relation yields no
   candidate — strictly additive, since a sentence that already produced a
   reading produces the same one.

### The 29 that remain are not the same thing

After the fix, the surviving disagreements all have this shape:

> The specified upper bound on the peak current of Strut 7 is 12 A.

read as `Strut_7.specified_upper_bound_on_the_peak_current = 12[A]` where the
benchmark's baseline is `Strut_7.peak_current <= 12[A]`.

That is **not a misreading in the same sense.** The parser's reading is literally
correct: the sentence does assert an equality, about a quantity called "the
specified upper bound on the peak current". What it does not do is make the
semantic inference *"an upper bound on X being N"* ⟹ *"X ≤ N"*, which is a step no
surface-pattern parser should be expected to take and which VERITAS deliberately
does not take anywhere else either.

So the honest accounting is: **10 defects found and fixed, 19 baseline
disagreements that are a limitation of the benchmark's expectations rather than of
the parser.** Reporting all 29 as defects would be the same over-claiming in the
opposite direction, and is exactly the mistake §24.10 describes — billing a gap in
our own coverage to somebody else.

Defect 2 is the same defect family as every entry in ARCHITECTURE §24: the system
claiming slightly more than it had earned, this time by scoring a wrong answer as
a covered one. It was found by an adversarial generator pointed at the parser,
which is the part of the flywheel that demonstrably *does* work — just not for
the reason it was built.

---

*Trust is conserved — including about the moat.*
