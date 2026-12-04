# Technical report — `helix_ai`, `team name`

A deeper write-up than the README: what we built, how it works, and what the numbers say.

- **Challenge partner:** SFS
- **Challenge:** SFS Product Knowledge Assistant - Trusted answers from technical product documentation
- **Event:** On-site Basel
- **Team:** `team name` — `member`, `member`
- **Demo:** `link to video`

## 1. Summary

Field engineers ask short, concrete questions ("material number of the BS-6,1×300?", "which rpm in timber?", "does it work
on concrete?"). Most of the expected answers are a **single number from a table**, a **refusal** (price, EAN, wind-load
design and other things that are not in the documents) or a **question back** ("which sleeve?"). In the practice set,
9 of 15 golden items are *not* plain answers. So we built helix_ai **evidence-first**:

1. A deterministic **product registry** (SQLite, 391 product variants, 136 fastener/sleeve combinations, 235
   overview-matrix cells, 119 pull-through values, 168 pre-drilling cells, 369 catalogue article numbers next to the
   391 product-sheet material numbers) is extracted from the product sheets, the System and Product Overview, the
   DE/FR/IT catalogues, the pre-drilling tables and the pull-through workbook. Every row keeps its source document and page, and is checked against the page text.
2. A **rule router** sends each question to one of 15 intents. Policy questions (price, EAN, design, delivery) and
   false premises (a length that does not exist) are decided by code, not by the model.
3. When the router's intent is certain (material number, length range, packing unit, non-existent item, wrong
   substrate, list per substrate, pull-through values, and the price/EAN/design/delivery/out-of-scope refusals), the
   answer is **rendered from DE/EN/FR/IT templates** filled with registry values: no LLM call, ≈ 0.01 s.
   Everything else is written by **Apertus v1.5** from the registry facts plus retrieved pages, as a JSON contract with
   per-claim quotes.
4. A **code verifier** drops claims whose quote is not in the evidence. It rejects any number, material number or product
   code that is not in the evidence, and triggers one repair round with the 70B model.

Answers come back in the user's language (DE/EN/FR/IT) with SFS-style citations (document, version, page) and a
dashboard that shows the cited page with the row highlighted.

**Headline result (dev, n = 20, Apertus v1.5 + Apertus-70B judge):** every item with a labelled outcome (answer / no
answer / clarify) is handled correctly (10/10), 15 of 20 answers are fully correct (75 %, 95 % CI 53–89 %), and the cited
source document and page match the gold source in 7/7 cases. Routed p50 latency is 11.7 s (8B answers in 1–1.5 s).
Without any LLM (registry + rules only, §5), all 45 synthetic questions in four languages get the right outcome, the
expected value and the exact source page, at 0.8 s p50.

## 2. Architecture

```
question (text | voice | photo)
   │  voice → Whisper / Apertus audio      photo → VLM label reading → product code / mat. no.
   ▼
normalize ─► router (rules, 15 intents) ─► facts (registry tools, System 0)
                                   │                │
                                   ▼                ▼
                   retrieval: BM25 (FTS5) ∪ BGE-M3 dense → RRF → bge-reranker-v2-m3 → doc-type priors
                                   │
                                   ▼
   certain registry/policy intent? ── yes ──► DE/EN/FR/IT template (no LLM) ──► verifier ──► render
                                   │ no
              Apertus v1.5 (8B for deterministic intents, 70B otherwise, 70B hard cap 25 s → 8B fallback)
                                   → JSON {outcome, answer, claims[quote], …}
                                   │
                                   ▼
              verifier (quotes, numbers, mat. nos, codes, language) ─► 1 repair round (70B) ─► strip offending sentences
                                   │
                                   ▼
              render: SFS text format + citations + visualisation spec (values only from registry/evidence)
```

| Component | Code | Notes |
|---|---|---|
| Ingest | `ingest/parse.py`, `doctype.py`, `inventory.py` | pypdfium2 word boxes → layout text per page; DOCX, PPTX, XLSX, SRT/TXT transcripts. 8,770 page records; doc type, version and language from path/title. |
| Registry | `registry/extract.py`, `validate.py`, `tools.py` | Coordinate/regex table parsing, no LLM. Each value must appear in its source page text; 0 rejects. 13 lookup tools return `{data, citations}`. |
| Index | `index/build.py`, `search.py` | SQLite FTS5 over 6,586 pages + BGE-M3 embeddings; DE/FR/IT → EN glossary expansion; RRF; cross-encoder rerank; priors (product sheet 1.0 … warranty 0.3); max 2 pages per document. |
| Engine | `engine/router.py`, `facts.py`, `templates.py`, `answer.py`, `verify.py`, `render.py`, `pipeline.py` | `ask()` returns answer, outcome, citations, confidence, viz spec and per-stage timings. |
| API | `api/main.py` (FastAPI) | `/api/ask`, `/api/ask_multimodal`, page images with highlight boxes, registry endpoints, `/ws/session` for the glasses feed, `/api/eval/latest`. |
| Dashboard | `src/web` (React, Vite, Tailwind, plain SVG) | Ask / Selection copilot / Evaluation / Glasses session; source viewer; every table cell links to its page. No CDN, fonts or telemetry. |
| Evaluation | `eval/run_eval.py`, `judge.py`, `synth.py`, `batch.py`, `bench_routing.py` | Apertus-70B judge + deterministic source checks, Wilson intervals, synthetic set, hidden-set xlsx runner. |

**Routing ("evidence-first").** System 0 is code: 9 intents (policy, clarify, false premise, material-number lookup,
pull-through, …) need no retrieval at all, and when the intent is *certain* (`templates.certain`: one product, no second
ask such as "why", installation or comparison in the same question) the answer itself is a template filled with
registry values, checked by the same verifier as model output. System 1 is Apertus-8B, which phrases answers for
deterministic intents that are not template-certain. System 2 is Apertus-70B for open questions and every repair round,
with a hard 25 s cap per call (`LLM_MAIN_TIMEOUT_S`, retries included); on timeout the 8B answers and the verifier checks
it, and a timed-out repair keeps the first answer minus unsupported sentences.
`HELIX_ROUTING=main_only|fast_only` and `HELIX_TEMPLATES=0` switch this off for the benchmark (`eval/bench_routing.py`).

**Two numbering systems.** Product sheets carry the SFS material number (Mat.-Nr.), the DE/FR/IT catalogues partly
their own article numbers (Art.-Nr.): BS-6,1×90 is 2155014 in the product sheet and 1747710 in Flachdach-Katalog 2025.
Both are stored with their type and source (`matno` table); a number lookup searches both. Answers use the type the
user asked for ("Katalognummer" → Art.-Nr. first); if unclear, the product-sheet Mat.-Nr. comes first and the catalogue
Art.-Nr. is mentioned with its catalogue and page.

**Photo labels.** Apertus reads label text well but misreads single digits (2156413 → 2158413 in our gateway test).
A 7-digit number from a label that is not in the registry but within edit distance 1 of a registry number, or a valid
number that contradicts the product code printed next to it, is never answered on: the assistant asks "Meinten Sie
2156413 (BS-6,1×300)?" (DE/EN/FR/IT), citing the candidate's source page.

**Confidence** is set by code, not by the model. It is `low` if the verifier still fails. It is `high` for registry
intents with no dropped claims. Otherwise it follows the model's own value, capped at `medium` when claims were dropped
and set to `low` when the retrieval score is weak.

### Target architecture (mandatory)

**Deployable as a) on-premise and b) air-gapped; c) a sovereign Swiss cloud works unchanged.** The only runtime
dependency is an OpenAI-compatible Apertus endpoint (`LLM_BASE_URL`). For the hackathon this is the CSCS/Keera
gateway; on-premise or air-gapped it is vLLM serving the open Apertus weights on your own GPUs (70B BF16 needs 2×80 GB).
`config.py` enforces a host allow-list at runtime: the LLM host plus an optional TTS host, and nothing else.

| | Build time (network) | Runtime |
|---|---|---|
| Code | PyPI / npm, pinned (`uv.lock`, `package-lock.json`) | none |
| SFS data | zip download → `data/raw` (mounted, never in the image) | none |
| Retrieval models | BGE-M3, bge-reranker-v2-m3 from Hugging Face, baked into the Docker image | local, `HF_HUB_OFFLINE=1` |
| Apertus | none | `LLM_BASE_URL` (gateway, or own vLLM) |
| Voice / vision (optional) | Whisper, Kokoro, Gemma weights | local; ElevenLabs only behind `TTS_PROVIDER`, off by default |

One container: `docker compose up --build` builds the dashboard, installs CPU torch, bakes in the retrieval models and
on first start builds registry + index from `data/raw`. The engine is a plain Python package, so it can also run as a
Databricks job; the registry is SQLite and maps 1:1 to Delta tables.

## 3. Use of Apertus

- **Models:** `swiss-ai/Apertus-v1.5-70B` (answers for open questions, repair rounds, judge) and
  `swiss-ai/Apertus-v1.5-8B` (answers for deterministic intents, query translation EN/DE for retrieval).
- **How it is used:** inference with a JSON-schema output contract, plus evaluation (LLM-as-judge).
- **Where it runs:** hosted endpoint (CSCS / Keera gateway), OpenAI-compatible; no other LLM writes user-facing text.
- **Settings:** temperature 0 everywhere; every call is cached on disk under `data/cache`, keyed by
  sha256(model + messages + params), so reruns reproduce exactly. JSON mode is chosen per gateway capability
  (`json_schema` → `json_object` → prompt + parser fallback, `LLM_JSON_MODE`).
- **Prompt contract** (`engine/answer.py`): the model sees numbered evidence. Registry facts `[r…]` are authoritative;
  pages `[e…]` are supporting. It must return `outcome ∈ {answer, no_answer, clarify}`, the answer in the user's language
  (Swiss Standard German: `ss`, never `ß`) and `claims[]`, each with an `evidence_id` and a verbatim quote. It must never
  invent or round numbers, material numbers, prices, EANs or loads. The prompt history and the measured effect of each
  version are in `docs/prompt_changelog.json`.
- **Other models** (open weights, perception and retrieval only): BAAI/bge-m3 (dense retrieval),
  BAAI/bge-reranker-v2-m3 (rerank), optional Whisper (speech-to-text), Gemma (label OCR fallback), Kokoro (TTS).
- **Development tool:** Claude Code was used as a coding assistant during development. It is not part of the runtime.

## 4. Data

- **SFS document set** (819 files, 1.05 GB: product sheets, declarations of performance, catalogues DE/FR/IT, FR Infos,
  ETAs, warranties, workbooks, presentations, video transcripts), provided by SFS Group Schweiz AG for Hack Apertus use
  only (see `DISCLAIMER_READ_FIRST.txt` in the zip). **Nothing derived from it is in this repository:** documents,
  extracted text, the registry, embeddings, caches and answer traces all live in `data/` and `outputs/answers_*`, both
  gitignored. A pre-commit hook (`scripts/pre-commit`) blocks them, and our copies are deleted after the event.
- **Practice set** (`practice_set/`, from the challenge template): 10 training + 10 extra training questions (our *dev*
  split) and 5 test questions (held out, run at most twice).
- **Synthetic set** (`eval/synth.py`): 45 questions generated from registry templates in 4 languages (material number,
  reverse lookup, non-existent length, not-intended substrate, price/EAN policy, setting speed). Each item is kept only if
  its expected value appears literally on its cited page. Ten were spot-checked against the parsed page text, and all six not-intended items against the product sheets' substrate line.
- No personal data is processed; personal and commercial data are blacked out in the source set.

## 5. Evaluation

`eval/run_eval.py` reports outcome accuracy (answer / no answer / clarify), correctness 0–2 and must-have recall from the
Apertus-70B judge. It also reports must-not-say violations, source-document and page accuracy (fuzzy title match ≥ 85
against the "Source of truth" column), latency p50/p95, and verifier activity. With n = 20, every rate carries a
Wilson 95 % interval.

| Run | n | Outcome acc. | Correct (2/2) | Must-have | Must-not viol. | Src doc | Src page | p50 s |
|---|---|---|---|---|---|---|---|---|
| synthetic, registry + rules only, first run | 45 | 87 % (74–94) | – | 0.84 | 0 | 98 % (88–100) | 84 % (71–92) | 8.2* |
| synthetic, after the fixes below | 45 | 100 % (92–100) | – | 1.00 | 0 | 100 % (92–100) | 100 % (92–100) | 0.82 |
| dev, registry + rules only (no LLM) | 20 | 80 % (49–94)† | – | – | 0 | 86 % (49–97) | 86 % (49–97) | 1.43 |
| dev, Apertus routed, v1 (first run) | 20 | 80 % (58–92) | 65 % (43–82) | 0.76 | 1 | 100 % (65–100) | 100 % (65–100) | 11.3 |
| dev, Apertus routed, v6 | 20 | 80 % (58–92)‡ | 75 % (53–89) | 0.89 | 2 | 100 % (65–100) | 100 % (65–100) | see §5.1 |
| synthetic, Apertus routed, v6 | 45 | 100 % (92–100) | – | 0.98 | 0 | 100 % (92–100) | 100 % (92–100) | see §5.1 |
| test (held out) | 5 | `TODO` | | | | | | |

\* first run with 4 parallel workers sharing one GPU while the dense index was being built; later runs use one worker,
as the batch runner does. † 10 of 20 dev items have an expected outcome; the two misses (FS-004, FS-006) are open
questions that need Apertus to write the answer. Retrieval already ranks the gold page first for FS-006.
‡ All 10 items with an expected outcome are correct; the 4 misses are extra-set items without a labelled outcome, where
the judge decides. Mean correctness rose from 1.50 to 1.60 between v1 and v6 (`docs/prompt_changelog.json`).

**Error table (synthetic + dev, no LLM).**

| Cause | Count | Example | Status |
|---|---|---|---|
| Router: FR/IT "numéro de matériel" / "numero di materiale" not recognised → open question | 6 | SYN-003 | fixed, test added |
| Registry: item naming with suffix (`TPA50×230n`) not resolved → false premise missed | 1 | SYN-025 | fixed, test added |
| Registry: overview matrix used `aerated`, product sheets `aerated_concrete` | – | found in review | fixed, test added |
| Verifier accepted any registry material number, not only the one in the evidence | – | found in review | fixed, test added |
| Out-of-scope answers carried no citation (gold: System and Product Overview p. 1) | 1 | FS-030 | fixed |
| Latency: 24-page cross-encoder rerank on registry intents (2.1 s) | 21 | SYN-040 | rerank pool 10 → 0.8 s p50, no accuracy change |
| Pre-drilling tables are scrambled in page text; 70B mixed up the isofast/isotak columns | 1 | FS-006 | coordinate parser (`registry/predrill.py`), 168 rows from 4 boards → correctness 0 → 2 |
| Evidence ids leaked into answers ("siehe r1/r2") | 1 | FS-X07 | stripped in code + prompt rule |
| 8B dropped details of verified facts (type, length, PU, list items) | 3 | FS-X06, FS-X07, FS-003 | verifier coverage check → 70B repair; repair kept when its severity is lower |
| Prompt rule "start with Ja/Nein" flipped a negative question ("Nehmen … Schaden?" → "Ja … keinen Schaden") | 1 | FS-X04 | polarity rule in the prompt |
| 70B returned an empty answer | 1 | FS-X08 | empty answer = violation → repair |
| **Catalogue vs product-sheet numbers:** catalogues list other article numbers (BS-6,1×90: 1747710, PU 250 in Flachdach-Katalog 2025; 2155014, PU 500 in the product sheet); the model quoted the catalogue number | 3 | SYN-011 | for lookups a material number must come from a registry (product-sheet) fact; item lookups get no extra pages |

### 5.1 Routing benchmark and latency

`eval/bench_routing.py` on dev (n = 20), LLM cache reads off, one question at a time (as in the batch runner),
gateway load of the evening of 4 Dec:

| Config | Outcome acc. (95 % CI) | p50 s | p95 s | LLM p50 s |
|---|---|---|---|---|
| **routed** (System 0 → 8B → 70B) | 100 % (72–100) | 11.7 | 20.6 | 7.0 |
| 70B only | 100 % (72–100) | 14.3 | 36.3 | 11.1 |
| 8B only | 90 % (60–98) | 7.2 | 28.1 | 6.1 |

![routing](outputs/bench_routing_20261204_191559.svg)

Routing keeps the 70B's accuracy and cuts p95 by 43 %. Where the time goes: policy, false-premise, material-number
and pre-drilling answers need no retrieval (≈ 0.02 s before the LLM). Registry intents add ≈ 1 s of retrieval, open
questions ≈ 2 s (hybrid search + rerank of 24 pages). The rest is Apertus. The 8B answers in 1–1.5 s; the 70B takes
9–48 s for the same JSON contract depending on output length and gateway load, which dominates p95.
We tried two latency cuts that hurt quality and reverted them (changelog v7): routing fact-backed comparisons to the
8B (FS-004 became a refusal) and dropping per-claim text from the JSON contract (mean correctness 1.55 → 1.45; within
noise, but not worth the risk).

## 6. Limitations

- **Coverage of the registry** is limited to what we parse deterministically: product sheets, the overview matrix,
  combination tables, the pull-through workbook and pre-drilling tables. Questions about FR Infos, ETAs, DoPs and
  catalogues rely on retrieval + Apertus, with the verifier as the only guard.
- **Numbers inside prose** are verified by literal match. A number that appears *somewhere* in the evidence passes, even
  if the model attaches it to the wrong property. Claims-with-quotes reduce this but do not eliminate it.
- **Language:** answers follow the question language. Swiss German dialect input is mapped to DE. Catalogue pages in
  FR/IT are retrieved, but most authoritative tables are English.
- **Two numbering systems:** both numbers are stored and searched; the catalogue rows are parsed from single text lines,
  so FR catalogue rows that wrap over several lines are missed (the number is then found only if it equals the
  product-sheet number), and catalogue packing units are not stored. Which number SFS staff expect by default needs
  confirmation from SFS; we follow the golden answers (product sheet first).
- **Templates** cover only certain intents; a question with a second ask goes to Apertus. Template wording is fixed per
  language and cannot adapt to unusual phrasings.
- **Judge disagreement:** the Apertus judge compares with the golden answer, not with the documents. FS-X07 is marked
  wrong for naming DT-14-4,8, which its product sheet does document for structural concrete.
- **Superseded documents:** FR Infos have numbers and years, but we do not yet resolve "newest per topic" automatically.
- **Images:** product identification from a photo works only through printed labels (code / material number). We do not
  recognise screws by shape: many variants differ only in length or coating (SPEC §11).
- **Not tested:** the 70B "thinking" mode, the full 819-file inventory beyond PDFs/Office/transcripts, load beyond a
  single user, the Docker image on a clean machine (`TODO`).

## 7. Reproducibility

- **Hardware:** MacBook (Apple silicon, MPS) for ingest, embeddings and the API; Apertus via the CSCS/Keera gateway.
  Docker image: CPU-only.
- **Runtime:** registry extraction takes seconds; BGE-M3 embeddings of 6,586 pages take 7 min on Apple-silicon MPS (measured); parse time `TODO measured`.
- **Determinism:** temperature 0, on-disk LLM cache, fixed synthetic seed (`--seed 7`), pinned dependencies (`uv.lock`).
- **Commands:**
  ```bash
  uv sync --extra ml
  uv run python -m helix_ai.ingest.parse && uv run python -m helix_ai.registry.extract && uv run python -m helix_ai.index.build
  uv run pytest -q                                            # 30 registry / router / verifier / template tests
  uv run python -m helix_ai.eval.run_eval --split dev         # → outputs/eval_<run>.md, docs/prompt_changelog.json
  uv run python -m helix_ai.eval.synth && uv run python -m helix_ai.eval.run_eval --split synthetic --no-judge
  uv run python -m helix_ai.eval.bench_routing
  uv run python -m helix_ai.eval.batch --in final_questions.xlsx --out answers.xlsx --concurrency 3
  ```
- **Exact commit:** `TODO: tag the submitted commit`.

## License

Creative Commons Attribution 4.0 (CC-BY-4.0). All HackApertus projects are open-sourced.

## References

- Apertus v1.5 model cards: huggingface.co/swiss-ai/Apertus-v1.5-8B, huggingface.co/swiss-ai/Apertus-v1.5-70B
- Chen et al., *BGE M3-Embedding* (2024); BAAI bge-reranker-v2-m3
- Cormack, Clarke, Büttcher, *Reciprocal Rank Fusion* (SIGIR 2009)
- Wilson, *Probable inference, the law of succession, and statistical inference* (JASA 1927)
