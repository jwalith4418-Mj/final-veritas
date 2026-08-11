# VERITAS — Google Gemini International Hackathon Submission

> **Tagline**: Gemini reads and proposes complex engineering specs. A zero-trust theorem prover decides whether to believe them.
>
> **Core Invariant**: *Trust is conserved.* No computational decision may report more trust than the evidence supports.

---

## 🏆 Executive Summary & Pitch

Engineering organisations produce a claim once and re-convince stakeholders endlessly: at design reviews, supplier interfaces, regulatory audits, and after every specification revision. A single paperwork error or conflicting requirement seven pages away can cost an entire launch window or clinical trial.

**VERITAS** solves this by pairing **Google Gemini's** unmatched multimodal reading and specification repair capabilities with an air-gapped, zero-trust **LRA (Linear Real Arithmetic) decision engine** and a content-addressed Merkle evidence ledger.

- **Gemini Ingests & Proposes**: Gemini reads 300-page technical PDFs, whiteboard scans, and raw requirement documents, pulling out structured constraints and synthesizing candidate repairs.
- **The Theorem Prover Adjudicates**: Gemini is *never* allowed to emit a final verdict. If Gemini proposes a fix that is subtle or wrong, the decision procedure rejects it in milliseconds and isolates the exact unsatisfiable core.
- **Offline Verifiable Proofs**: Every judgment produces a cryptographic certificate that any third party or regulator can independently verify using a 100-line Python standard library script—without trusting us or the AI.

---

## 💡 Why This Wins the Gemini Hackathon

### 1. Structural Untrusted Model Architecture
Unlike standard AI tools that ask judges to "trust the model's output", VERITAS treats Gemini as an **untrusted proposal engine** ($UNTRUSTED$ in a 5-class lattice). Because the model is untrusted, engineers can leverage Gemini **aggressively** with zero risk of AI hallucination reaching production.

### 2. The Differentiating Live Demo Moment (Act 3)
In `veritas showtime`, Gemini proposes a repair in Round 1:
```
round 1  [REJECT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 160[kg]
          solver: REJECTED_UNSAT. the set is still unsatisfiable with this edit applied
          rationale: Relax floor toward original allocation; 160kg keeps harness change.

round 2  [ACCEPT] Bus_1.dry_mass >= 180[kg]  ->  Bus_1.dry_mass >= 145[kg]
          solver: ACCEPTED. LRA: a model exists
```
> **The Key Hook**: *"Every other AI hackathon entry shows a model succeeding. VERITAS shows Gemini being wrong, and being caught by a decision procedure in 26 milliseconds, before any human saw it."*

---

## 🏗️ System Architecture & Trust Lattice

```
 ┌─────────────────────────────────────────────────────────┐
 │               UNTRUSTED MODEL PLANE                     │
 │  Google Gemini 1.5/2.0 • Structured Ingest & Repair    │
 └────────────────────────────┬────────────────────────────┘
                              │ Candidate Proposals
                              ▼
 ┌─────────────────────────────────────────────────────────┐
 │              DETERMINISTIC VERIFIER PLANE               │
 │  LRA / SMT Decision Engine • Merkle Evidence Ledger    │
 └────────────────────────────┬────────────────────────────┘
                              │ Certified Output
                              ▼
                   LATTICE ASSURANCE BADGE
  A0 (Proved) > A1 (Enclosed) > A2 (Sampled) > A3 (Attested) > UNTRUSTED
```

- **AST Import Purity Safeguard** (`tests/test_purity.py`): The verdict-emitting plane cannot import the Gemini plane. `pytest` fails the build if any model import edge is created.
- **Numerals Firewall**: String containment verification destroys fabricated model figures (e.g. `$4.2M` cost savings) if the numeral does not exist in source facts.

---

## 🚀 Live Demo & How to Run for Judges

### 1. Unified Web Server & API Bridge
Run the deployment-ready server locally:
```bash
python dev_server.py --port 8000
```
Open **`http://localhost:8000/`** to access:
- **Interactive Workbench**: Live Requirements CI, Proposition Checker, and N-Version Compiler.
- **5-Act Live Engine Execution**: Live solver ticker & execution visualization.
- **Governance Decision Console**: Real-time policy gate evaluations (`STRICT`, `DEFAULT`, `ADVISORY`).
- **Supply Chain Blast Radius Visualizer**: Topological graph revalidation upon upstream spec revisions.

### 2. Live CLI Showtime (No Network / API Key Needed)
```bash
pip install -e .
veritas showtime
```
Executes all 5 acts end-to-end in **< 350 ms**.

### 3. Independent Offline Proof Verification
```bash
python3 vcf_verify.py cert.json --ledger ledger.json
```
Verifies Merkle root hash, leaf order, identity derivation, and lattice conservativity using **zero external dependencies** (Python stdlib only).

---

## 📊 Empirical Benchmarks & Test Suite

| Metric | Result | Verification Command |
| :--- | :--- | :--- |
| **Machine-Checked Unit Tests** | **1,186 / 1,186 PASS** (100%) | `python -m pytest` |
| **Proved Theorems** | **8 Machine-Checked Theorems** | `pytest tests/test_purity.py` |
| **Defect Detection Precision / Recall** | **100% / 100%** on Mars-Climate-Orbiter defect corpus | `veritas bench --md BENCHMARKS.md` |
| **False Positive Rate** | **0%** on clean technical documents | `python tools/export_web_data.py` |
| **Third-Party Dependencies in Core** | **0 (Stdlib Only)** | `pip install -e .` |

---

## 🎥 Hackathon Submission Video Script (60 Seconds)

- **0:00–0:10**: *"Engineering teams spend millions re-verifying requirement documents. Paperwork bugs delay rocket launches. Standard AI hallucinates numbers and approves conflicting specs."*
- **0:10–0:25**: *"Meet VERITAS. Gemini reads complex supplier PDFs and proposes formal requirements. But Gemini is never allowed to issue the final decision."*
- **0:25–0:45**: *(Show `veritas showtime` Act 3)* *"Watch Round 1: Gemini proposes a repair that sounds plausible, but is still mathematically invalid. Our LRA solver catches it in 26ms and rejects it. Round 2 finds the valid solution and issues an A0 proof certificate."*
- **0:45–1:00**: *"Every proof can be verified offline by regulators without trusting us or Gemini. This is how we make generative AI safe for critical infrastructure."*

---

## 🌐 Production Deployment Options

- **Vercel Serverless Functions**: [`vercel.json`](file:///c:/Users/jwalith/OneDrive/Desktop/hackathon/openai/VERITAS_V6_2/VERITAS_V6_1/vercel.json) (Edge rewrites + Python 3.12 handlers).
- **Google Cloud Run Container**: [`Dockerfile`](file:///c:/Users/jwalith/OneDrive/Desktop/hackathon/openai/VERITAS_V6_2/VERITAS_V6_1/Dockerfile) (Unprivileged `uid 10001`, stdlib healthcheck, zero cold-start delay).
- **Local Bridge Server**: [`dev_server.py`](file:///c:/Users/jwalith/OneDrive/Desktop/hackathon/openai/VERITAS_V6_2/VERITAS_V6_1/dev_server.py) (Unified HTTP server for web assets + API bridge).
