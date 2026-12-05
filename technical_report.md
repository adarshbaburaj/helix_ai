# Technical report — `helix_ai`, tiktik

- **Challenge partner:** SFS
- **Challenge:** SFS Product Knowledge Assistant - Trusted answers from technical product documentation
- **Event:** On-site Basel
- **Team:** tiktik — Adarsh Baburaj, Joel
- **Demo:** `TODO: demo video link (≤ 2 min)`
- **Code:** this repository; run instructions in [README.md](README.md)

## 1. Summary

Field engineers ask short, concrete questions: "material number of the BS-6,1×300?", "which rpm in timber?", "does it
work on concrete?". Most expected answers are **a single value from a table**, **a refusal** (price, EAN, wind-load
design, untested values) or **a question back** ("which sleeve?"). In the practice set, 9 of 15 golden items are not
plain answers. So helix_ai is built **evidence-first**:

1. A deterministic **product registry** (SQLite: 391 product variants, 136 fastener/sleeve combinations, 235
   overview-matrix cells, 119 pull-through values, 168 pre-drilling cells, 369 catalogue article numbers) is parsed from
   the product sheets, the System and Product Overview, the DE/FR/IT catalogues, the pre-drilling tables and the
   pull-through workbook. Every row keeps its source document and page and must appear in that page's text.
2. A **rule router** maps each question to one of 15 intents. Policy questions and false premises (a length that does
   not exist) are decided by code, not by a model.
3. When the intent is certain, the answer is **rendered from DE/EN/FR/IT templates** filled with registry values, with
   no LLM call. Everything else is written by **Apertus v1.5** from registry facts plus retrieved pages, as a JSON
   contract with a verbatim quote per claim.
4. A **code verifier** drops claims whose quote is not in the evidence, rejects any number, material number or product
   code not in the evidence, and triggers one repair round with the 70B model.

Answers come back in the user's language with SFS-style citations (`Product Sheet BS-6,1 | EN | V3.01, p. 2`), a
confidence level set by code, and a dashboard that shows the cited page with the row highlighted.

**Results.** Dev (n = 20, judge v2; v3's language rule changes no dev verdict): **17/20 fully correct** (mean 1.80 / 2), **18/20 right outcome**, **0 must-not-say
violations**, cited document and page right in 7/7 gold-source items (13/17 document, 11/17 page when the sources
quoted in the reviewed extra answers are counted too). Held-out test (n = 5, run once): **5/5 right outcome**, 3/5 fully correct,
0 must-not-say violations. On dev + synthetic (n = 65, cache off), **62 % of questions are answered without an LLM
call**; p50 latency **0.02 s**, p95 **19.3 s** (was 13.7 s / 31.4 s before templates; §5). The knowledge auditor
surfaces 249 places where the source documents disagree (§5.2). For contrast, Apertus-70B *without documents*
hallucinates in 45 % of dev and 46 % of DBQ answers; the full pipeline in 0 % / 3 %, and gets the right outcome on 99 % of DBQ (§5, ladder).
A second machine (Windows, RTX 5080) ran all 25 practice questions once on the submitted code, cache off: 19 fully
correct, 4 partly, 2 wrong, 0 must-not-say; 16/25 without an LLM call; p50 0.0 s, p95 16.3 s, max 28.6 s.

## 2. Architecture

![helix_ai architecture](docs/architecture.svg)

**Data flow.** (1) *Ingest* (`ingest/`): pypdfium2 word boxes → layout text per page; DOCX, PPTX, XLSX and SRT/TXT
transcripts → 8,770 page records with doc type, version and language from path and title. (2) *Registry*
(`registry/`): coordinate and regex table parsing, no LLM; `validate.py` rejects any value not literally on its page;
13 lookup tools return `{data, citations}`. (3) *Index* (`index/`): SQLite FTS5 over 6,586 pages plus BGE-M3 dense
vectors, DE/FR/IT → EN glossary expansion, reciprocal rank fusion, bge-reranker-v2-m3, doc-type priors (product
sheet 1.0 … warranty 0.3), at most 2 pages per document. (4) *Engine* (`engine/`): normalise → route → facts →
retrieve → template or Apertus → verify → render. `pipeline.ask()` returns answer, outcome, citations, confidence,
visualisation spec and per-stage timings. (5) *Surfaces*: FastAPI (`/api/ask`, `/api/ask_multimodal`, page images
with highlight boxes, registry endpoints, `/ws/session` for glasses), the React dashboard (bundled, no CDN, fonts or
telemetry), and the batch runner that produces the scored xlsx.

**Evidence-first routing.** System 0 is code: 9 intents (policy, clarify, false premise, material-number lookup,
pull-through, …) need no retrieval, and when the intent is certain the answer is a template checked by the same verifier
as model output. System 1 is Apertus-8B for deterministic intents that are not template-certain. System 2 is
Apertus-70B for open questions and repair rounds, with a hard 25 s cap per call (`LLM_MAIN_TIMEOUT_S`); on timeout the
8B answers and the verifier checks it.

**Reliability: fallback chain and offline mode.** LLM answers go through a fixed chain: Apertus-70B (25 s cap) →
Apertus-8B → an optional second Apertus endpoint (`LLM_FALLBACK_*`; any non-Apertus model is refused at runtime) →
verified registry facts only, or "deferred, needs a connection" (the question is queued). An endpoint that refused
the connection is skipped for 30 s (`LLM_DOWN_S`). **Offline mode** (`HELIX_OFFLINE=1` or the dashboard toggle)
makes no LLM calls at all: templates, registry lookups, the photo-label check and all safety checks still answer, and
LLM questions are deferred. `python -m helix_ai.preflight` runs 15 readiness checks before a demo or batch run.

**Evidence record.** Every answer carries a record for review: cited document, version/date and page, the supporting
text, which checks passed, failed or were not assessed, model, answer path (template / 8B / 70B / fallback) and
latency. The dashboard shows it per answer and offers it as a JSON download. It is a record for a reviewer, not a
certification.

**Knowledge auditor.** A dashboard tab lists places where the documents disagree, each value with its own document
and page, labelled "needs review" and never resolved automatically; the answering pipeline keeps citing the
documents as they are (findings in §5.2).

**Two numbering systems.** Product sheets carry the SFS material number (Mat.-Nr.); the catalogues partly carry other
article numbers (BS-6,1×90: 2155014 in the product sheet, 1747710 in Flachdach-Katalog 2025). Both are stored with
type and source; answers give the product-sheet number first unless the user asks for the catalogue number.

### Target architecture (mandatory)

**Deployable as a) on-premise and b) air-gapped; c) a sovereign Swiss cloud works unchanged.** The only runtime
network dependency is an OpenAI-compatible Apertus endpoint (`LLM_BASE_URL`): the CSCS/Keera gateway for the
hackathon; on-premise or air-gapped, vLLM serving the open Apertus weights on own GPUs (70B BF16 needs 2 × 80 GB;
the 8B runs on one 24 GB GPU). `config.py` enforces a runtime host allow-list (LLM host, vision host, TTS host only if
enabled). The Docker image contains code, the dashboard bundle and the retrieval model weights, and no SFS data:
`data/` is a mounted volume, and on first start the container builds parsed pages, registry and index from `data/raw`.

| Component | Build time (needs network) | Runtime |
|---|---|---|
| Python / JS code | PyPI, npm; pinned in `uv.lock`, `package-lock.json` | none |
| SFS documents | zip download → `data/raw` on the host (mounted, never in the image) | local volume |
| BGE-M3, bge-reranker-v2-m3 | Hugging Face, baked into the image | local, `HF_HUB_OFFLINE=1` |
| Apertus v1.5 70B / 8B | none (on-prem: model weights for vLLM) | `LLM_BASE_URL` (gateway or own vLLM) |
| Torch | CPU wheels (Docker) / MPS (Mac) | local |
| Voice output (optional) | Kokoro weights if used | local; ElevenLabs only with `TTS_PROVIDER=elevenlabs`, default `none` |

Swiss cloud: the same container on any Swiss-hosted VM next to an Apertus endpoint. SFS integration: the engine is a
plain Python package, so it can also run as a Databricks job; the SQLite registry maps 1:1 to Delta tables.

## 3. Use of Apertus

| Model (gateway name) | Where | Role |
|---|---|---|
| `apertus-v1-5-70b` | Keera / CSCS gateway | **Answering** open questions and comparisons; **repair** rounds after verifier violations; **judge** in the evaluation; **teacher labelling** of router training data (intent, outcome, entities, missing info; `reflex/build.py`); **extraction** of label text from photos (`vision/perceive.py`) |
| `apertus-v1-5-8b` | Keera / CSCS gateway | **Answering** deterministic intents that are not template-certain; 70B timeout fallback; query translation to EN/DE for retrieval; question generation and paraphrases for router data |

- **No other LLM writes user-facing text.** Templates contain only fixed wording plus registry values.
- **Settings:** temperature 0 for answering, routing, labelling and judging. Every call is cached on disk
  (`data/cache`, keyed by sha256 of model + messages + params), so reruns reproduce. Structured output via
  `json_schema`, falling back to `json_object` or prompt + parser by gateway capability (`LLM_JSON_MODE`).
- **Prompt contract** (`engine/answer.py`): numbered evidence, registry facts `[r…]` authoritative, pages `[e…]`
  supporting. Output `{outcome ∈ answer|no_answer|clarify, answer, claims[{evidence_id, quote}], confidence, viz}`;
  Swiss Standard German (`ss`, never `ß`); never invent or round numbers, material numbers, prices, EANs or loads.
  Prompt versions and their measured effect are in `docs/prompt_changelog.json`.
- The registry itself is extracted by deterministic parsers, not by an LLM: values must match page text exactly.

**Every other model**

| Model | Version | Role | When |
|---|---|---|---|
| BAAI/bge-m3 | HF `BAAI/bge-m3` (sentence-transformers) | dense retrieval embeddings | build + runtime, local |
| BAAI/bge-reranker-v2-m3 | HF `BAAI/bge-reranker-v2-m3` | cross-encoder rerank of candidate pages | runtime, local |
| ElevenLabs | `eleven_multilingual_v2` (API) | optional voice output for the live demo only; never in the scored batch path | runtime, off by default (`TTS_PROVIDER=none`) |
| Claude Code | Anthropic Claude (Opus) | coding assistant during development | development only, not in the product |


## 4. Data handling

- **SFS document set** (819 files, 1.05 GB), provided by SFS Group Schweiz AG for Hack Apertus use only.
  **Nothing derived from it is in this repository:** no documents, extracted text, registry, embeddings, LLM cache or
  answer traces. All of it lives in `data/` and `outputs/answers_*`, both gitignored; the Docker image is built without
  it (`.dockerignore`). A pre-commit hook (`scripts/pre-commit`) blocks staged `data/`, `*.sqlite` and answer files.
  Committed evaluation reports contain only scores, IDs, routes and timings.
- **Practice set** (`practice_set/`, from the challenge template): 10 training + 10 extra training questions form our
  *dev* split; the 5 test questions are held out and run at most twice.
- **Synthetic set** (`eval/synth.py`): 45 questions from registry templates in four languages, each kept only if its
  expected value appears literally on its cited page; ten spot-checked by hand.
- No personal data is processed; personal and commercial data are blacked out in the source set.

## 5. Evaluation

`eval/run_eval.py` reports outcome accuracy (answer / no answer / clarify), correctness 0–2 and must-have recall from
the Apertus-70B judge (v2: a correct extra fact whose numbers and codes a code check finds in the cited pages or the registry does not lower the score; v3 adds, in code, the SFS requirement to answer in the user's language: an answer in another language gets at most 1); must-not-say violations; source document and page accuracy (fuzzy title match ≥ 85 against the
gold "Source of truth"); latency; verifier activity. With n ≤ 20, every rate carries a Wilson 95 % interval.

| Split (file) | n | Outcome acc. | Fully correct | Mean corr. | Must-have | Must-not viol. | Src doc | Src page | No-LLM | p50 / p95 s |
|---|---|---|---|---|---|---|---|---|---|---|
| dev (`outputs/eval_latest_dev.json`, judge v2) | 20 | 90 % (70–97) | 85 % (64–95) | 1.80 | 0.94 | 0 | 7/7 (13/17\*) | 7/7 (11/17\*) | 45 % | 0.36 / 4.88 |
| test (`outputs/eval_latest_test.json`, run 1 of 2, judge v1) | 5 | 5/5 (57–100) | 3/5 (23–88) | 1.40 | 0.67 | 0 | 4/5 | 3/5 | 60 % | 0.04 / 16.23 |

\* including the sources quoted inside the SFS-reviewed extra answers. Dev: all 10 items with a labelled outcome are
right; 8 of the 10 extra items (no labelled outcome, the judge decides) are too. Test: the three policy / pull-through / false-premise items are
answered by templates and fully correct; the two open questions (FS-007, FS-010) go to the 70B and are partly correct.
The test split was not used for tuning.

**Retrieval recall** (no LLM calls; is the gold page among the evidence pages? 17 dev items with a known source,
`outputs/recall_*.json`):

| Version | doc in top 5 | page in top 5 | page in top 20 |
|---|---|---|---|
| before | 15/17 | 13/17 | 13/17 |
| + catalogue section records, catalogue prior for open questions only, catalogue-row facts | 16/17 | **14/17** | 14/17 |

The three remaining misses (FS-X01, FS-X05, FS-X08) are pages that retrieval does not rank at all, so a larger
top-k would not help.

**Latency and routing** (`outputs/bench_routing_20261205_000900.md`, dev + synthetic, n = 65, LLM cache reads off,
one question at a time as in the batch runner):

| Config | Outcome acc. (95 % CI) | Must-have | p50 s | p95 s | Answered without LLM |
|---|---|---|---|---|---|
| **routed + templates** (submitted) | 100 % (93–100) | 1.00 | **0.02** | **19.29** | **62 %** |
| routed, templates off | 100 % (93–100) | 0.87 | 13.74 | 31.39 | 0 % |

Before templates (dev only): routed 11.7 / 20.6 s, 70B-only 14.3 / 36.3 s, 8B-only 7.2 / 28.1 s with 10 points lower
outcome accuracy. Templates take ≈ 0.01 s, retrieval 1–2 s; the rest is the gateway (8B 1–1.5 s, 70B 9–48 s).

**Benchmark ladder** (`eval/levels.py`, `outputs/ladder_levels.md`): the same questions through L0 Apertus-70B alone
with no documents → L1 naive RAG (BM25 top-5, simple prompt) → L2 hybrid search + reranker → L3 + registry, router and
templates → L4 the full pipeline with verifier → L5 + Reflex. Sets: dev (20) and DBQ, 151 questions generated from
registry rows (DE/EN/FR/IT: Mat.-Nr. / Art.-Nr. lookups, length ranges, non-existent items, wrong substrate,
price / EAN, missing information), each checked against its source page. *Hallucination* = an answer contains a
number, 7-digit number or product code that is not in the question and not in its cited evidence (for L0: not
anywhere in the documents or the registry), or it says a must-not-say fact.

Accuracy only; latency is measured separately (table above), because the ladder ran with LLM cache reads on.
L3 and L4 run on the same code (f584cf8, after the fixes below); judge v3 for every row.
Cells: **hallucination (code-only part) / right outcome** / fully correct / right doc + page.
*Hallucination* = the code check finds a number or product code that is in neither the question nor the cited
evidence (L0: nowhere in the documents or the registry) or a forbidden term, or the judge flags a must-not-say
statement; the bracket is the code check alone. *Right outcome* (answer / no answer / ask back) is counted by code
against the label for all DBQ items and 10 of 20 dev items; for the other 10 dev items the judge decides.
*Fully correct* = judge score 2.

| Level | dev (n = 20) | DBQ (n = 151) |
|---|---|---|
| L0 70B, no documents | **45 % (5 %) / 35 %** / 15 % / 0 % | **46 % (20 %) / 46 %** / 17 % / 0 % |
| L1 BM25 top-5 + simple prompt | **30 % (15 %) / 60 %** / 55 % / 14 % | **17 % (11 %) / 82 %** / 59 % / 19 % |
| L2 hybrid + reranker | **30 % (25 %) / 75 %** / 55 % / 43 % | **30 % (23 %) / 81 %** / 62 % / 50 % |
| L3 + registry, router, templates (no verifier) | **20 % (20 %) / 90 %** / 75 % / 100 % | **9 % (7 %) / 96 %** / 84 % / 96 % |
| **L4 full pipeline (submitted)** | **0 % (0 %) / 95 %** / 80 % / 100 % | **3 % (1 %) / 99 %** / 87 % / 94 % |
| L5 + Reflex | `TODO` (Reflex not wired in) | |

Each step cuts hallucination, from about 45 % without documents to 0–3 % with the full pipeline; the verifier
(L3 → L4) removes the rest of the unsupported numbers. A first run had L4 below L2 on DBQ. All 42 items where L2 was
right and L4 was not were checked by hand (`outputs/dbq_l2_vs_l4.md`): 25 were judge errors (correct extra facts
docked), 14 came from one false template sentence ("nearest documented length"), 2 were needless refusals
("lieferbar" read as a stock question) and 1 was a wrong number on the LLM path. The audit also found a registry
error: `*` in a product table was read as "discontinued", but in that sheet it means "with hexagon inner shaft".
We fixed the judge (`docs/prompt_changelog.json`), the engine defects and the registry, rebuilt the one benchmark
question that depended on the registry error, and re-judged every level (`outputs/ladder_rejudge*.md`).
**Judge agreement with 10 verdicts checked by hand: v1 2/10, v2 5/10, v3 6/10.** The remaining disagreements:
the judge misses a false "nearest length" sentence (2, since fixed in the engine), is lenient on one wrong
material number (1 instead of 0), and one item had a wrong gold answer.

**Reflex router (experiment, not wired in).** A small pre-retrieval classifier distilled from Apertus labels:
frozen BGE-M3 encoder plus one logistic-regression head and one fitted temperature per decision (intent,
needs-clarification, missing slot, structural risk, has-product-code; the route is derived from these). Trained on
708 questions (template seeds plus Apertus-70B-thinking labels), split by template × product family, with anything
close to the practice or synthetic questions removed (BGE-M3 cosine ≥ 0.85). Scored on gold labels: 79 eval items
(40 checked by hand) and 57 held-out paraphrased, spoken-style and multilingual variants (incl. Swiss German).

| System | Mean acc., gold eval (n = 79) | Mean acc., held-out (n = 57) | Structural-risk recall (gold / held-out) |
|---|---|---|---|
| Apertus-70B-thinking, labelling prompt | 0.859 | 0.865 | 0.44 / 0.33 |
| rule router (current) | 0.833 | 0.830 | 0.44 / 0.67 |
| zero-shot Laya (`convaiinnovations/laya-multilingual`) | 0.475 | 0.494 | 0.67 / 0.67 |
| Laya encoder + trained heads | 0.816 | 0.795 | 0.78 / 0.67 |
| **Reflex (BGE-M3 + heads)** | **0.899** | **0.927** | 0.89 / 0.83 |

Latency per question 28 ms p50 on Apple-silicon MPS (127 ms on CPU) against seconds for a 70B call; the heads are
0.07 MB on top of the 2.3 GB encoder. Calibration lowers the worst per-decision ECE from 0.107 to 0.070. **Gate:**
a decision is wired only if it reaches 0.90–0.95 accuracy, ECE ≤ 0.05, structural-risk recall 1.0 and beats the
rules. Reflex beats the rule router on both sets, but no single decision passes every bar (intent 0.77, structural
recall 0.89), so **it stays off** and is shown as an experiment. Caveats: half of the gold eval is templated, held-out
variants are LLM-written (spoken style is simulated, not speech recognition output), and end-to-end answer quality
with the Reflex is untested (ladder L5).

### 5.2 Knowledge auditor findings

| Kind | Count | Example | Label |
|---|---|---|---|
| Catalogue Art.-Nr. ≠ product-sheet Mat.-Nr. for the same item | 212 | BS-6,1×90: 2155014 (sheet) vs 1747710 (Flachdach-Katalog 2025) | different numbering convention, needs review |
| One number assigned to different items | 2 | IT catalogue RP48 rows carry the RP50 numbers 1814915 / 1814916 | possible conflict, needs review |
| Packing unit differs between catalogue and sheet | 32 | BS-4,8×60: 1000 on the sheet, 500 in the DE catalogue | possible conflict, needs review |
| FR Info announces a change to a product current documents still list | 3 | pruning / replacement / renaming circulars | possibly superseded, needs review |

These are findings for SFS to review, not errors we corrected: the assistant cites the documents as they are.

### 5.3 Errors found and fixed

**Error table (main causes found and fixed; details in `docs/prompt_changelog.json`).**

| Cause | Fix |
|---|---|
| Pre-drilling tables scrambled in page text; 70B mixed up isofast/isotak columns (FS-006) | coordinate parser `registry/predrill.py`; correctness 0 → 2 |
| Model quoted catalogue article number instead of product-sheet material number | material numbers in lookups must come from a registry fact |
| 8B dropped details of verified facts (FS-X06, FS-X07, FS-003) | verifier coverage check → 70B repair |
| Benchmark run overwrote the eval cache (FS-X02 dropped) | benchmarks read the cache but never write it |
| DoP language table of contents never retrieved (FS-010 type) | ToC pages inherit the document's product code |
| System comparisons (isoweld vs isotak) took 52–60 s through the 70B | template from the overview matrix; 0.03 s |
| "In which languages is the DoP available?" refused as a stock question | document words are exempt from the stock rule |

## 6. Limitations

- **Wrong-page citations on some LLM answers.** When Apertus answers an open question from retrieved pages, it can cite
  a related page instead of the gold one; 3 of 17 dev gold pages are not retrieved at all (test FS-007 cited a different document than the Aquapanel pre-drilling sheet; FS-010 cited the right DoP
  but not its table-of-contents page). Template answers always cite the registry row's page.
- **Offline mode** answers only what the registry and templates cover (40 % of dev, 62 % of dev + synthetic); other
  questions are deferred until a connection is back.
- **Gateway latency.** 70B answers take 9–48 s on the shared gateway and dominate p95; the 25 s cap trades some
  quality for a bound. On dedicated vLLM hardware this would drop substantially (not measured).
- **Silent reranker fallback.** If the reranker weights are not in the local cache, the engine logs one line and
  answers without reranking; on the second machine this lowered practice-set quality until the weights were loaded.
- **Catalogue vs product-sheet numbers.** Catalogues use partly different article numbers and packing units than the
  product sheets. Both are stored, but catalogue rows wrapping over several lines are missed, catalogue packing units
  are not stored, and which number SFS staff expect by default needs confirmation.
- **Verifier and registry limits.** A number that appears somewhere in the evidence passes even if the model attaches
  it to the wrong property. The registry covers deterministically parsed tables only; FR Infos, ETAs and DoPs rely on
  retrieval + Apertus, and superseded FR Infos are flagged by the auditor but not resolved automatically.
- **Small samples.** n = 20 dev and n = 5 test: intervals are wide. The judge compares with golden answers, not with
  the documents.
- **Photos:** identification works through printed labels only, not by shape; near-miss material numbers are
  confirmed with the user rather than answered.

## 7. Reproducibility

- **Hardware:** MacBook (Apple silicon, MPS) for ingest, embeddings and the API; Apertus via the CSCS/Keera gateway.
  Docker image: linux, CPU-only torch.
- **Determinism:** temperature 0, on-disk LLM cache, fixed synthetic seed (`--seed 7`), pinned dependencies
  (`uv.lock`, `package-lock.json`), retrieval models pinned by name and baked into the image.
- **Docker (verified 5 Dec 2026):** from a clean checkout with no `data/` and no `.env`, `docker compose build`
  succeeds; the image holds no SFS data (no `/app/data`); the container starts, serves the dashboard, and
  `/api/health` returns `ok` with `index: false` until `data/raw` is mounted. Image ≈ 4.3 GB retrieval models + 1.6 GB
  Python env.
- **Timing:** registry extraction takes seconds; BGE-M3 embeddings of 6,586 pages take 7 min on MPS (CPU in Docker is
  slower).
- **Commands:** Docker and local quick start, batch run and evaluation commands are in [README.md](README.md);
  `uv run pytest -q` (76 tests), `uv run python -m helix_ai.preflight` (15 readiness checks),
  `uv run python -m helix_ai.eval.levels` (ladder).
- **PDF of this report:** `uv run --with markdown python docs/make_report_pdf.py`.

## License

Creative Commons Attribution 4.0 (CC-BY-4.0). All HackApertus projects are open-sourced.

## References

- Apertus v1.5 model cards: huggingface.co/swiss-ai/Apertus-v1.5-8B, huggingface.co/swiss-ai/Apertus-v1.5-70B
- Chen et al., *BGE M3-Embedding* (2024); BAAI bge-reranker-v2-m3
- Cormack, Clarke, Büttcher, *Reciprocal Rank Fusion* (SIGIR 2009)
- Wilson, *Probable inference, the law of succession, and statistical inference* (JASA 1927)
