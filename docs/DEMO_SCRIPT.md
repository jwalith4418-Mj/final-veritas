# Demo script — sixty seconds

> One command. Five acts. The memorable one is Act 3, where the AI is wrong and
> gets caught in seventeen milliseconds.

```bash
veritas showtime
```

Runs in **under 100 ms** end to end. Works with no API key, on aeroplane wifi, in
a room with no internet. The banner states which mode you are in, every time.

For a screen-share, add `--html`:

```bash
veritas showtime --html trust.html --pack evidence.md
```

---

## The line to open with

> Every AI demo you will see today shows a model succeeding.
> This one shows a model being wrong, and being caught by a theorem prover
> before anybody saw it. That is the product.

---

## Act-by-act, with what to say over it

### Act 1 — Gemini reads a document nobody structured (0:00–0:12)

```
  source            : ICD_Bus1_revC.md
  extracted         : 5 statements, 4 of them checkable
  quote-grounded    : 5/5 verified verbatim against the source
  rejected by gate  : 0
```

**Say:** "This is a supplier interface control document. Headings, rationale
paragraphs, a table. Gemini read it. Every statement it produced carries a quote
that we checked character-for-character against the source — a requirement it
invented cannot get in, because getting in requires a substring that exists.

Every formal verification tool ever built starts *after* somebody retyped this.
That retyping is the cost."

### Act 2 — a decision procedure finds the contradiction (0:12–0:22)

```
  contradictions    : 1
  decided in        : 17.3 ms, at assurance A0

  MINIMAL UNSAT CORE — these cannot all hold at once:
    - Bus_1.dry_mass >= 180[kg]
    - Bus_1.dry_mass <= 150[kg]
```

**Say:** "Page 4 and page 11. Seven pages apart, in different sections, written
by different people. Seventeen milliseconds, and it names the two statements
responsible and blames nothing else.

A0 is the highest assurance this system can emit. Not a confidence score — a
proof object, re-derived by an independent code path before it was printed."

### Act 3 — the moment (0:22–0:38) ⟵ **this is the demo**

```
  round 1  [REJECT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 160[kg]
            solver: REJECTED_UNSAT. still unsatisfiable with this edit applied
            model's rationale (untrusted): Relax the rev-C floor toward the
            original allocation; 160 kg keeps the harness change...

  round 2  [ACCEPT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 145[kg]
            solver: ACCEPTED. LRA: a model exists
```

**Say — slowly:**

> "Gemini proposed a fix. Look at round one.
>
> It reads perfectly. The rationale is *engineering-plausible* — relax the
> revision-C floor toward the original allocation. If a senior engineer sent you
> that in an email you would approve it.
>
> It does not work. One-sixty is still above one-fifty. The set is still
> unsatisfiable, and the solver said so in single-digit milliseconds, and the
> model was told exactly why and asked again.
>
> Round two works. And even then — " *(point at the last line)* —

```
  Accepted after 2 round(s). What that proves:
    that the requirement set becomes satisfiable with this edit applied. NOT
    that the edit is the correct engineering choice: that is a design decision
    and requires attestation by a design_authority (A3).
```

> "— the system will not claim it was the *right* engineering call. That needs a
> human signature, at a named assurance class, from a gated role.
>
> That is the whole architecture in one screen. The model proposes. The decision
> procedure disposes. A wrong proposal costs nothing, because it never leaves the
> loop."

### Act 4 — what the change actually costs (0:38–0:48)

```
  judgments in graph: 14 across 3 organisations
  affected by one revised number: 8
```

**Say:** "One supplier changes one number. Eight downstream judgments across
three companies stop being supported — and the prime contractor's flight
certification basis is one of them. Computed by graph reachability. No meeting.
No email thread. No engineer who happens to remember which supplier that number
came from."

### Act 5 — publish, and prove you cannot lie (0:48–1:00)

```
  FIREWALL, DEMONSTRATED — a draft claiming business results is fed in on purpose:
    draft: "Verification saved an estimated $4.2 million and 11 weeks of schedule"
    result: REJECTED, NOT SHOWN TO THE READER
    reason: ungrounded numerals: 11, 18, 312, 4.2, 61, 99.4
```

**Say:** "Gemini wrote the executive summary above. Every numeral in it was
checked against the certificate set before you saw it.

Now watch. Here is a draft that invents four-point-two million dollars in
savings — exactly the sentence every AI product in this building would happily
print. It is destroyed by twenty lines of string containment, because a grader
that can be wrong is not a firewall.

And that is the DO-178C evidence pack, exported. It lists the clauses we
*cannot* evidence, by name, in the same table. Every compliance tool claims full
coverage. An assessor cannot use a document like that."

---

## The close (1:00–1:15)

> "Three things you can check without trusting me:
>
> `veritas verify` re-derives any verdict offline on your hardware.
> `pytest` runs 1361 tests, including ones that assert the *absence* of code
> paths — the plane that emits verdicts cannot even import the plane that talks
> to Gemini.
> And the model calls themselves are content-addressed and replayable, so the
> untrusted inputs to a decision are logged alongside the decision.
>
> Trust is conserved."

---

## If a judge asks…

**"Isn't this just prompt engineering with a linter?"**
The gates are a rational-arithmetic LRA solver, an SMT equivalence check, and set
membership. None of them is a model, none is heuristic, and each returns a proof
object. Run `veritas showtime --json` and read the derivations.

**"What happens when Gemini is down?"**
`veritas gemini-status`. The deterministic N=3 fleet runs at full strength and
every verdict in the system is still available. Degradation is in *coverage* —
which documents we can read — never in correctness.

**"You recorded the model output for the demo. Isn't that cheating?"**
It would be if a verdict were recorded. None is. The model's *words* are
replayed; the parser, the solver, the unsat core, the repair check, the blast
radius and every certificate are computed live on this machine. That is sound
precisely because model output was never on the trust path — which is the claim
the demo exists to make. Set `GEMINI_API_KEY` and the identical code runs live.

**"How is this defensible in five years?"**
Not the code. `veritas flywheel` mines every phrasing that defeats the
deterministic parser into a corpus pattern, admitted only on an SMT equivalence
proof, so coverage compounds and correctness cannot degrade. The patterns hold no
customer content by construction, which is what makes the asset shareable across
customers legally. Forking the repository gets you the loop and none of the
asset.

**"Who buys this?"**
Anyone who currently pays senior engineers to assemble a certification evidence
package by hand — automotive (ISO 26262), aerospace (DO-178C), industrial
(IEC 61508), and now anyone shipping AI into a regulated product (EU AI Act
Art. 12/14). `veritas evidence-pack list`.
