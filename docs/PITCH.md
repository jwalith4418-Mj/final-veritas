# The pitch, and the sixty seconds around it

*Everything in this document is a command you can run. No slide claims anything
the repository cannot demonstrate on the machine in front of you.*

---

## 1. The fifteen-second version

> **AI writes the engineering spec. A theorem prover decides whether to believe it.**
>
> VERITAS reads requirements out of a supplier PDF and tells you which of them
> cannot all be true at once — with a proof you can re-check offline, on your own
> hardware, without trusting us.

If you get one more sentence:

> Gemini reads and proposes. It is never allowed to decide. And when it proposes
> something wrong, you watch a solver reject it in milliseconds and tell it why.

**Do not open with the lattice.** Do not open with "trust is conserved." Those
are the *answer to the second question*, and you will not be asked the second
question if the first one lands.

---

## 2. The sixty-second demo — exact runbook

One command, one terminal, no network, no API key. Measured wall time on the
audit machine: **341 ms end-to-end** (94 ms of computation, the rest is Python
startup). You are not waiting on anything; you are talking over a finished
screen, which is why this demo cannot fail live.

```bash
veritas showtime
```

### Timing

| Time | On screen | What you say |
|---|---|---|
| 0:00–0:08 | banner + Act 1 | "This is a supplier interface control document. Nobody structured it. Gemini just read it and pulled out five statements — and every one carries a verbatim quote that was checked against the source before it was allowed through. A requirement it invented can't get in, because getting in requires a substring that exists." |
| 0:08–0:20 | Act 2 | "Two of those statements contradict. They're seven pages apart. Decided in twenty-six milliseconds, at A0 — the highest assurance class — with a *minimal core*: exactly the two statements responsible, nothing else blamed. A reviewer finds this in an afternoon. Sometimes." |
| 0:20–0:38 | **Act 3** | *(slow down here)* "Now Gemini proposes a fix. Round one: relax the floor from 180 to 160. Read the rationale — it's articulate, it's plausible, and it is wrong, because 160 is still above the 150 ceiling on the other page. **The solver rejected it before a human saw it.** Round two is accepted, and the certificate is explicit that what's been proved is *satisfiability*, not that it's the right engineering call — that still needs a signature." |
| 0:38–0:50 | Act 4 | "One number changed. Eight downstream conclusions across three different companies stop being supported — including the prime's flight certification basis and its insurance basis. Sixty-six milliseconds of graph reachability instead of a three-week review meeting." |
| 0:50–1:00 | Act 5 | "Gemini writes the summary. Then we feed it a fabricated draft on purpose — *'verification saved an estimated $4.2 million'* — and twenty lines of string containment destroy it, because every numeral in the prose has to appear in the facts it was handed. A grader that can be wrong is not a firewall." |

### The one line that decides the room

> **"Every other AI demo you'll see today shows a model succeeding. This one
> shows a model being wrong, and being caught, before anybody saw it."**

Deliver it at 0:20, on Act 3, while `[REJECT]` is on screen.

### If you have thirty more seconds

```bash
python3 vcf_verify.py cert.json --ledger ledger.json
```

> "This is a different program. Stdlib only, zero dependencies, shares no code
> with the engine — it re-implements the format from the published spec. It's
> Apache-2.0. Now watch what happens when I upgrade the assurance badge from A3
> to A0 by hand, and re-run it."

`R2 FAIL — meet over 9 derivation step(s) = A3; declared A0`

> "The engine is ours. The format and the checker are yours. That's the
> difference between a tool and infrastructure."

### Demo failure protocol

Infrastructure demos are fragile; this one is engineered not to be, and you
should say so rather than hope.

* **No API key, no network, no problem.** `showtime` replays model *text* from a
  fixed transcript and computes every verdict live. The banner says which mode
  it is in — never hide it, *lead with it*: "there's no key set on this laptop
  and every verdict on screen was still computed here, thirty seconds ago,
  because model output was never on the trust path."
* **Laptop dies.** `veritas showtime --html out.html` produces the same five
  acts as a self-contained file. Have it pre-generated on a phone.
* **Someone asks you to run it on their document.** Do it. `veritas ci -` reads
  stdin. This is the best possible outcome; do not deflect it.

---

## 3. The five questions you will be asked

**"Couldn't Google build this in six months with twenty engineers?"**
> The engine, yes — it's about ten thousand lines of readable Python and the
> theorems are published. That's why we gave the format away. What compounds
> isn't the code: it's the accumulated corpus of what real requirement documents
> actually say, the obligation schemas distilled from watching which findings
> engineers override, and the ledger history a customer would have to abandon to
> leave. Also, note the incentive: a frontier lab's product *is* the judge. Ours
> is not needing one.

**"Which model is this built on? What happens when they change the terms?"**
> Swap it and nothing moves. `VERITAS_MODEL_PROVIDER=openai veritas showtime`
> gives byte-identical acts to Google and to Anthropic — same unsat core, same
> rejected repair, same certificate — and there's a test that fails the build if
> any conclusion differs. That test isn't a compatibility check; it *is* the
> safety property. A verdict that moved when the vendor changed would prove the
> model was on the trust path.
>
> So the honest answer to "what's your model risk" is: it's a pricing question,
> not an architecture question. The same run costs $0.0033 on OpenAI, $0.0041 on
> Google, $0.031 on Anthropic — identical tokens, identical verdicts. What a
> frontier model buys us is the front door: every formal-methods tool in
> existence starts *after* somebody retyped the 300-page PDF, and native
> document understanding deletes that step. Vendors differ on what they'll
> accept there, so we declare the capability matrix rather than discover it
> live — `veritas model-status`.
>
> The deeper point: because the model is `UNTRUSTED`, we use it *aggressively* —
> ten repair proposals where nine are wrong costs a fraction of a cent. A
> trusted model would have to be cautious.

**"What's your evidence it works?"**
> `veritas bench`. A seeded-fault corpus that regenerates bit-identically:
> measured precision and recall, zero false findings on clean documents, and
> every certificate surviving independent offline replay. And the honest
> boundary, which is in `BENCHMARKS.md` in the same table: that's *recall given
> formalisation*. Coverage on wild documents is a different number, we've named
> it kill-signal 1, and a synthetic benchmark cannot manufacture it.

**"Who's the customer?"**
> A 30–80 person commercial new-space integrator with about twelve suppliers and
> three external reviewers. Supply-chain density is high relative to programme
> size, engineers hold commit rights over their own CI, and the pain event — a
> supplier revision invalidating analysis — recurs monthly. The wedge is one
> YAML file: `veritas ci` in a pull request, zero integration, zero cloud.

**"What would make you shut this down?"**
> Five things, and each is measured by shipped machinery rather than asserted in
> a deck. The sharpest: if no certificate ever crosses an organisational
> boundary, there's no plane — only a linter — and we'd stop. They're listed in
> `docs/STRATEGY.md` under kill-signals.

---

## 4. What not to say

| Don't | Instead |
|---|---|
| "verification substrate with trust conservation" | "it tells you which requirements can't all be true" |
| "assurance DAG", "meet", "lattice" | "it reports the *weakest* thing it relied on, not the strongest" |
| "we're building the judgment plane" | "we're building the format supplier data crosses in" |
| "our mutation score is 100% effective" | "we measure whether our own tests would notice our logic being wrong" |
| any dollar figure of customer savings | *nothing* — you have no pilot, and the firewall in Act 5 exists precisely to destroy that sentence |

That last row is not modesty. In Act 5 you will personally demonstrate a system
destroying a fabricated savings claim. Making one yourself, in the same sixty
seconds, is the only way to lose a room that was already convinced.

---

## 5. The honest state of things, stated first

Say this before anyone finds it:

> "Three things aren't done. There's no pilot customer, so every number in the
> demo is synthetic and it says so on screen. The flywheel mechanism ships and
> the benchmark ships, but the compounding claim doesn't — we measured the
> coverage curve as flat and wrote up why. And coverage on real-world
> requirement prose is the open question that decides whether this is a product
> or an ambiguity detector; it's kill-signal one."

Volunteering the weakest three points converts the hardest judge in the room
from an adversary into a collaborator, and it is the only move that is
consistent with the product. A verification company that oversells itself in its
own pitch has answered the only question that matters about it.

---

*Trust is conserved.*
