# helix_ai: pitch deck draft (10 slides)

Draft, 5 Dec 2026. One section per slide: **Say** (on-slide text, ≤ ~40 words), **Show** (chart or screenshot), **Sources**.
Every number carries a source tag. Tags resolve to committed files:

| tag | file | branch / commit |
|---|---|---|
| [LL] | `outputs/ladder_levels.md` (+ `.json`), judge v2 | origin/main f584cf8 |
| [EV] | `outputs/eval_latest_dev.json` (run 20261205_050738_dev, judge v2) | origin/main f584cf8 |
| [ET] | `outputs/eval_latest_test.json` (run once, judge v1) | origin/main f584cf8 |
| [BR] | `outputs/bench_routing_20261205_000900.md` (+ `.svg`), dev + synthetic, LLM cache reads off | origin/main f584cf8 |
| [RG] | `outputs/reflex_gate.md` | reflex 148f20c |
| [RR] | `outputs/reflex_report.md` | reflex 148f20c |
| [RC] | `outputs/reflex_clarify_llm.md` | reflex 148f20c |
| [AU] ⚠ | `technical_report.md` §5.2 (no auditor file exists in `outputs/`) | origin/main f584cf8 |
| [FR] ⚠ | `src/helix_ai/field/README.md`, "Measured" table (no latency file exists in `outputs/`) | origin/main f584cf8 |

⚠ = the number was measured, but it isn't stored in `outputs/`. Before the final deck, either export these numbers to `outputs/` or keep the tag.
**`benchmark_final` does not exist yet.** Slide 8 uses the ladder. When `outputs/benchmark_final.*` lands, swap the L4 row for it.
Not used: the judge-v3 re-judge (`ladder_rejudge_v3.*`), which is uncommitted in the main worktree. Ladder latency columns are not quoted
either, because the ladder ran with cache reads on (use [BR] for speed).

---

## 1. The problem

**Say:** Roofers ask short questions on site: material number, rpm, "does it fit concrete?". The wrong number on a roof
costs money and safety. Apertus-70B with no documents puts an unsupported number or code into 45 % of answers [LL dev L0].

**Show:** One big number "45 %" (dev L0 hallucination) with 46 % (DBQ L0) beneath it [LL]. Photo of a fastener label.

**Sources:** [LL] dev L0 hallucination 45 % (n = 20), DBQ L0 46 % (n = 151).

---

## 2. What we built

**Say:** helix_ai answers SFS product questions in DE / EN / FR / IT from SFS documents only. Every answer cites the
document and page, or refuses, or asks back. Office dashboard, phone mode for the roof.

**Show:** Dashboard screenshot: a question, the cited answer, and the source page with the row highlighted.

**Sources:** No numbers on this slide.

---

## 3. One-page architecture

**Say:** Documents → deterministic product registry + hybrid search (BGE-M3, reranker) → rule router → template or Apertus
→ code verifier → cited answer. If the intent is certain, a template answers and no LLM is called.

**Show:** `docs/architecture.svg` (full slide).

**Sources:** No numbers on this slide.

---

## 4. How Apertus is used

**Say:** Apertus-70B writes open answers, runs repair rounds and judges the eval. Apertus-8B handles fast deterministic intents,
70B timeouts and query translation. No other LLM writes user-facing text. 62 % of questions need no LLM call at all [BR].

**Show:** Two-column table, 70B roles vs 8B roles (from technical_report §3), with the 62 % no-LLM share as a pill.

**Sources:** [BR] no-LLM share 62 % (n = 65, routed + templates).

---

## 5. Trust: verifier + evidence record

**Say:** A code verifier rejects any number or code missing from the evidence, then triggers a 70B repair. Each answer
carries an evidence record: document, version, page, checks passed or failed, model. Dev: 8 claims dropped, 1 repair [EV].

**Show:** Screenshot of the evidence-record panel plus its JSON download. Small callout: "a record for review, not a certification".

**Sources:** [EV] `verifier_claims_dropped` 8, `verifier_repairs` 1 (dev, n = 20).

---

## 6. Knowledge Auditor findings

**Say:** The auditor found 249 places where SFS documents disagree [AU]. Examples: 212 catalogue vs product-sheet numbers,
32 packing units, 2 numbers reused across items, 3 superseded notices. They're flagged for SFS review and never auto-resolved.

**Show:** Screenshot of the auditor tab. Bar chart of the four counts (212 / 32 / 3 / 2) [AU]. Example row: BS-6,1×90,
2155014 (sheet) vs 1747710 (Flachdach-Katalog 2025).

**Sources:** [AU] ⚠ technical_report §5.2: 212 + 2 + 32 + 3 = 249.

---

## 7. Speed: templates first, Reflex as a measured experiment

**Say:** Templates: 0.02 s p50, 19.3 s p95. Without templates: 13.7 s and 31.4 s [BR]. Reflex router (36 ms [RR]):
0.975 on gold, 0.533 on fresh questions [RG]. Its pre-declared gate failed, so it stays off.

**Show:** `outputs/bench_routing_20261205_000900.svg` (left). Right: Reflex gate table with two FAIL rows [RG], optionally
`outputs/reflex_calibration.png` as an inset.

**Sources:** [BR] routed 0.02 / 19.29 s vs routed_no_templates 13.74 / 31.39 s, n = 65, cache off. [RR] Reflex p50 36.03 ms
(MPS, M1 Pro). [RG] v3 needs_clarification acc on gold 0.975 vs fresh60 0.533 (rule router 0.517), fresh60 ECE 0.471. The
gate needed ≥ 0.95 and ECE ≤ 0.05: FAIL. [RC] Apertus as a clarification detector does no better on fresh60:
8B 0.550, 70B-thinking 0.600.

---

## 8. Results, with honest limits

**Say:** Hallucination drops from 45 % to 0 % on dev and from 46 % to 3 % on DBQ [LL]. Dev: 17/20 fully correct, 0 must-not-say
violations [EV]. Test: 5/5 right outcome [ET]. Limits: small samples, some wrong-page citations.

**Show:** Ladder chart L0→L4, built from `outputs/ladder_levels.json` (bars: fully correct, line: hallucination; dev and DBQ
panels). A footer strip carries the limits.

**Sources:** [LL] dev L0 15 % / 45 % → L4 80 % / 0 %; DBQ L0 17 % / 46 % → L4 87 % / 3 % (fully correct / hallucination).
[EV] 17/20 fully correct (CI 64–95 %), 18/20 right outcome, 0 must-not, doc + page 7/7 gold, 11/17 pages incl. extra answers. [ET]
5/5 outcome, 3/5 fully correct (n = 5). Limits to state on the slide: n = 20 / 5; L3 was not rerun after the engine fixes [LL];
the judge compares against gold answers, not against the documents.

---

## 9. Field mode

**Say:** On the roof today: photograph the label, ask by voice. Label lookup: 0.98 s after speech ends. Apertus-8B answer:
6.1 s [FR]. Ray-Ban Meta glasses aren't connected yet, so the demo uses the phone and says so.

**Show:** Phone screenshot (`field.html`) next to the dashboard `#field` tab (roof schematic, photo, cited answer, latency).

**Sources:** [FR] ⚠ EN template 0.98 s (audio 1.70 s), DE template 0.97 s (audio 2.67 s), 8B 6.1 s (audio 6.8 s); Mac M1 Pro,
scripted run with synthetic label photos. Glasses status: "not done yet", phone fallback disclosed.

---

## 10. Sovereign deployment, SFS integration, next steps

**Say:** Only runtime dependency: an Apertus endpoint. Runs on-premise, air-gapped or in a Swiss cloud; the Docker image has no
SFS data. Registry maps to Databricks Delta tables. Next: glasses, Reflex on real field questions, review 249 auditor findings with SFS.

**Show:** Three deployment boxes (on-prem vLLM / air-gapped / Swiss cloud) plus an arrow to "SFS Databricks". Checklist of next steps.

**Sources:** [AU] ⚠ 249 findings. Deployment claims: technical_report §2 "Target architecture" (Docker build verified from a
clean checkout; there are no throughput or GPU numbers measured here, so none are quoted).
