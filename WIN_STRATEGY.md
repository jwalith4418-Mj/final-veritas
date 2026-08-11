# Win strategy

## The disagreement worth stating first

The brief that produced this pass assumed the repository's weaknesses were
product, narrative, moat, and customer validation — that the engineering was
fine and the *story* needed work.

Three sessions of measurement did not support that. Every defect found was
mechanical:

- the flagship demo had **zero** regression protection;
- the only checker issuing A2 verdicts reported **intervals narrower than its
  own stated confidence**;
- the artefact intended for a regulator **could not be re-derived**;
- the same checker was **untestable at any price a test could pay**.

None of these would have been fixed by a better pitch. Two of them are the exact
failure the project claims to eliminate — a system reporting more confidence
than its evidence supports — occurring *inside the system that opposes it*. That
is the single most dangerous class of finding this repository can contain, and no
amount of positioning would have surfaced it.

So the strategy here is not "tell a better story". It is: **the story was already
good and was not yet fully true. Make it true, then the story needs no help.**

---

## Why this improves the hackathon position

### 1. The demo can no longer fail live

This is the highest-expected-value change in the pass, and it is unglamorous.

`veritas showtime` is what a judge sees. Act 3 — Gemini proposing a repair and
the LRA solver **rejecting** it — is the only moment in the demo that a
competitor cannot reproduce with a prompt, because it requires a decision
procedure that is not a model. Before this pass, that moment was protected by
nothing. A refactor in `repair`, `celv/lra`, or `engine` could have turned the
first proposal satisfiable, the solver would have accepted it, Act 3 would have
become an ordinary LLM success story, and **every test would still have passed.**

It is now pinned two ways: a golden transcript catching drift nobody anticipated,
and explicit assertions that `[REJECT]` precedes `[ACCEPT]`, that the unsat core
is exactly the 180/150 pair, that Act 1 is 100% quote-grounded, and that the
numeral firewall still destroys the fabricated $4.2M figure.

And the gate was proven capable of failing — by injecting a fault (round-1 repair
160 kg → 140 kg, making it satisfiable) and confirming the gate named the field.
A gate that has never been observed to fail is decoration.

**What this is worth in the room:** the demo's differentiating moment is now
load-bearing infrastructure rather than a thing that happened to work last time
it was run. That is a claim about reliability that most hackathon projects cannot
make and cannot fake, because it is visible in CI.

### 2. Two defects were found *by the project's own philosophy*

The strongest available answer to "why should I trust this?" is not a benchmark.
It is: *we applied our own standard to ourselves and it caught us.*

The L3 quantile defect is a small masterpiece of the failure mode this project
exists to oppose. A constant fallback `z = 3`, commented "conservative ... never
narrower", which was **unsound for every δ < 1/1000** and got worse the more
confidence the caller requested. The error was **anti-correlated with caution** —
structurally identical to the coverage-gate defect already documented in
`pyproject.toml`, where leaving code untested *raised* the reported score.

That is a story a DeepMind engineer or a FAANG staff engineer will recognise
instantly, because they have shipped that bug. It demonstrates the thesis better
than any slide: plausible-looking safety margins are exactly what a decision
procedure is for, and prose review does not catch them.

**Use this in the demo narrative.** Not "our system is rigorous" — instead: *"we
ran our own discipline against our own statistical checker and found it
overstating its confidence. Here is the commit."*

### 3. The Gemini-replaceability objection is answered structurally, not verbally

The recurring judge question is *"would Claude work here?"*, and the honest
answer for most projects is yes.

This repository's answer does not depend on Gemini's quality at all, which is
what makes it robust. The architecture classifies the model `UNTRUSTED` and
enforces it structurally — `test_purity.py` fails the build if the verdict-
emitting plane ever gains an import edge to the Gemini plane. The consequence is
an asymmetry worth saying out loud: **because the model is untrusted, VERITAS can
afford to use it aggressively.** Ten repair proposals of which nine are wrong
costs a fraction of a cent and zero risk. A system that *trusted* its model would
have to be cautious and would get less value from it.

That argument was already in the repository and was already true. What this pass
added is that the moment demonstrating it is now regression-gated, so it will
still be true on demo day.

### 4. Reproducibility is now demonstrable on stage in one command

`EvidencePack.content_digest` makes the README's central invitation — *check it
without trusting us* — followable for the artefact that actually leaves the
building. Generate a pack, generate it again a week later on a different machine,
compare one field.

This pairs with the existing `vcf_verify.py` story (stdlib-only, zero
dependencies, shares no code with the engine, Apache-2.0) into a single coherent
claim: **every artefact this system emits can be checked by someone who does not
trust it and does not run its code.** That was true for certificates before this
pass and is now true for evidence packs too.

---

## Technical moat: what actually got harder to copy

Honest accounting, since the brief asked for defensibility and defensibility is
where hand-waving is most tempting.

**Not a moat, and was never claimed as one:** the architecture. A strong team
could rebuild a judgment plane with an untrusted formalizer in a few months.

**What is genuinely hard to copy, in rough order:**

1. **The soundness discipline as an accumulated asset.** The value is not any
   individual invariant; it is that ~1054 tests encode specific, non-obvious
   failure modes that were found by doing the work — a coverage gate
   anti-correlated with quality, a currency dimensionality collapse making ₹1 =
   $1, a mutation-equivalence registry drifting under refactoring, and now an
   unsound quantile fallback. A competitor can copy the architecture in months
   and will rediscover this list one production incident at a time.

2. **Zero required dependencies in the deterministic plane.** This is a
   distribution moat disguised as an engineering choice. The beachhead — defence,
   aerospace, regulated primes — cannot send requirements to a startup's cloud.
   Air-gapped deployment being *cheap by construction* rather than by heroics is
   what makes that market addressable at all, and it is very hard to retrofit,
   because dependencies accrete by default and removing them later means
   rewriting.

3. **The published format with a giveaway verifier.** Engine proprietary, format
   and verifier Apache-2.0. A supplier must be able to check a prime's
   certificate at zero cost and zero procurement, or certificates never cross an
   organisational boundary and there is no plane — only a linter. This is the one
   genuine *ecosystem* play in the repository, and it is already implemented, not
   promised.

4. **Bit-identical cross-platform replay.** Exact rational arithmetic everywhere,
   no libm on any decision path. This is why the L3 optimisation kept exact
   rationals despite floats being far faster — the guarantee is load-bearing for
   the certificate's replay bundle, and a competitor who reaches for `math.log`
   loses it silently and will not notice for a long time.

**What is still not a moat:** adoption, proprietary data, network effects. There
are none. The certificate-format-as-standard play is the credible path to one,
and it is a real path, but nothing in this pass advanced it and it would be
dishonest to imply otherwise.

---

## What a hostile reviewer should still attack

Written as the objections rather than as reassurances, because the useful version
of this section is the one that survives contact.

**A DeepMind engineer / FAANG staff engineer would ask:**

- *"L3 takes 43 ms per sample. At the default 20 000 samples that is fourteen
  minutes for one probabilistic verdict. What is the production story?"* — There
  isn't one yet. This is the sharpest remaining technical objection and it is not
  answered. The 2.3× improvement made L3 *testable*; it did not make it *fast*.
- *"`cli.py` is 55% covered and it is the primary user interface."* — Correct.
  Not addressed.
- *"68% on L3 still leaves the `triangular` and `lognormal` branches and the
  `_bracket_check` soundness-incident path unreached."* — Correct. The
  soundness-incident path is the most interesting untested code in the repository
  and needs a constructed L1/L3 disagreement.

**A YC partner would ask:**

- *"Who has used this?"* — Nobody. No pilots, no users, no external validation.
  Unchanged by this pass and not fixable by engineering.
- *"What does it cost a customer and what do they save?"* — There is a
  `veritas price` command and an economics module, but no validated figure from a
  real programme. Do not present modelled numbers as measured ones.

**A Gemini judge would ask:**

- *"Show me the model doing something no other model could."* — The honest answer
  is that the *architecture* is what is differentiated, and the multimodal ingest
  path (`veritas ingest` on a PDF, scan, or photo) is the capability with no
  offline substitute. Lead with that, and do not overclaim model-specific
  capability elsewhere.

**The rule for demo day:** every number stated aloud must be one the repository
can recompute in front of the person asking. 1054 tests, 81% branch coverage,
the sample counts, the token ledger, the wall-clock timings — all measured, all
re-derivable. The uplift figures, ROI, adoption, and market size are not, and
should not be said.

That constraint is not a limitation to work around. It is the product.
