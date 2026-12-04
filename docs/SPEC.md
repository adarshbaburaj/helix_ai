# SFS Field Engineer — Build Spec for Claude Code

Hack Apertus Basel · SFS challenge · written Fri 4 Dec 2026, 17:30 CET
**Hard deadline: Sat 5 Dec 14:30 (submit on sprintd). Target submit: 14:00.**
Pitch to SFS 15:00 (7 min + 2 min Q&A) → SFS picks top 2 at 17:20 → Basel Finals 17:30.

Put this file in the repo as `docs/SPEC.md` (don't rename or move the template files; adding `docs/` is fine).
Section 13 has copy-paste prompts for Claude Code, phase by phase. Section 12 is the `CLAUDE.md` to drop in the repo root.

---

## 0. The one thing to remember

SFS scores us on a **hidden question set**, typed questions run in batch, on four metrics:
**answer correctness · source-reference accuracy · handling of uncertainty · response time**
(source: `slides/SFS_Challenge_DeepDive_2026-12-04.pdf`, slide 10).
Their own "What wins" slide: *simple, cited and honest beats fancy*.

So the build order is fixed:

1. **Knowledge engine + eval harness + batch runner**: this decides whether we reach the finals.
2. **Mac dashboard with visualisations**: usability criterion and the main demo surface.
3. **Glasses / voice / vision**: one *input modality* into the same engine. Great for the finals story; worth zero on the hidden set.

Never let 3 eat time from 1.

---

## 1. Rules: what's confirmed, what isn't

| Item | Status | Source |
|---|---|---|
| Must use Apertus v1.5 family (8B / 70B) | **Confirmed** | basel-sfs README |
| Env vars `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY` | **Confirmed** | basel-sfs README |
| Repo from template, public, layout unchanged, runs end-to-end | **Confirmed** | basel-sfs README |
| Report ≤ 6 pages PDF `TeamName_Report.pdf` in repo root; video ≤ 2 min; deck ≤ 10 slides | **Confirmed** | basel-sfs README |
| State deployability: on-prem / air-gapped / Swiss cloud; list build-time vs runtime deps | **Confirmed** | technical_report.md template |
| **Never commit SFS documents, extracted text or embeddings** | **Confirmed** | basel-sfs README |
| Runtime: only Apertus + *open-weights* models for supporting tasks (OCR, embeddings, image encoders). No closed models / proprietary AI APIs at runtime | **Zurich rule, unconfirmed for Basel** | Zurich Suva team's REQUIREMENTS_CHECKLIST.md, Galaxus FAQ.md |
| Apertus must do the core task | **Zurich rule, unconfirmed for Basel** | same |
| Evaluation judge must be open-weights | **Zurich rule, unconfirmed for Basel** | same |
| Disclose every model used in dev and runtime, including coding assistants (Claude Code) | **Zurich rule, unconfirmed for Basel** | same |

**Ask on Discord tonight** (one message): "Is ElevenLabs TTS allowed at runtime as an optional voice output, if the core answering is Apertus-only? Is Gemma 4 (Apache-2.0, open weights) allowed for image OCR/perception?"

### How we handle ElevenLabs (your decision, made safe)

ElevenLabs is a proprietary AI API. Under the Zurich rules it would not be allowed at runtime. We keep it, but **behind an adapter**:

- `TTS_PROVIDER=elevenlabs` for the live demo voice (if the organisers say OK).
- `TTS_PROVIDER=kokoro` (Apache-2.0, open weights, local) as the default in `docker compose` and in the "sovereign / air-gapped" story.
- The hidden-set batch run never touches TTS, so the scored path stays 100 % Apertus.
- Report §2 lists ElevenLabs as an *optional, swappable* output adapter, disabled in the sovereign profile.

**Swiss German reality check.** I found ElevenLabs pages for German, German Bavarian and *French* Swiss accents, but **no Swiss German (Schweizerdeutsch) voice** listed. Swiss German is also mostly a spoken dialect with no standard spelling, so "Swiss German text → speech" is shaky in any engine. Safest demo:
- Answer text in **Swiss Standard German** (Swiss spelling: `ss`, never `ß`), spoken by a Swiss-accented German voice (voice library, or clone a teammate's voice with consent).
- A "Dialekt" toggle that asks Apertus to rephrase into Züritüütsch for the voice line only. Mark it experimental and test it before showing it.
- Speech input: test Apertus 1.5 audio input first (the model card says it accepts audio). Fallback: Whisper large-v3 (MIT), which usually transcribes Swiss German into Standard German text. That's fine for retrieval.

### How we use other open models (Gemma etc.)

Apertus is the brain: **every user-facing answer sentence is written by Apertus**. Other open-weights models only do *perception* and *plumbing*:

| Role | Model | Where it runs | Why not Apertus |
|---|---|---|---|
| Answer generation, routing, extraction, judging | **Apertus v1.5 70B / 8B** | Keera / CSCS gateway | It is Apertus |
| Image → text (read labels, describe part) | **Apertus 1.5 first** (it accepts images). Fallback **Gemma 4 12B** or **E4B** (Apache-2.0, strong OCR) | Gateway if it accepts images, else Mac (Ollama/MLX) or Jetson (llama.cpp) | Only if the gateway doesn't take images, or Gemma reads labels clearly better on our test photos |
| Image embedding for "which product does this look like" | **SigLIP-SO400M + DINOv2-L** (same pair as Zurich #2, PrismAI) | Mac (MPS) or Jetson | Retrieval, not generation |
| Text embeddings / reranker | **BGE-M3** / **bge-reranker-v2-m3** | Mac / container | Retrieval |
| STT | Apertus audio, fallback **Whisper large-v3** | Mac / Jetson | Fallback only |
| TTS | ElevenLabs (demo) / **Kokoro-82M** (default) | — | Apertus has no audio output |

Do **not** let Gemma answer "complex questions" or generate chart values. That's the core task (rule risk), and it adds a second model's hallucinations. Visualisations are rendered from verified data (section 7); the LLM only picks *which* visualisation and *which* rows.

---

## 2. Architecture

```
                 ┌──────────── INPUT MODALITIES ─────────────┐
 Mac dashboard   │ text box │ photo upload │ mic │ glasses  │   batch CLI (hidden set)
 (React)         └────┬─────┴──────┬───────┴──┬──┴────┬─────┘        │
                      │            │          │       │ Android bridge (DAT SDK)
                      ▼            ▼          ▼       ▼               ▼
                 ┌──────────────── FastAPI  /api ────────────────────────┐
                 │  perceive(): image → label text + candidates (vision)  │
                 │              audio → text (STT)                        │
                 │  ask(question, lang, context)  ◄── single entry point  │
                 └───────────────────────────┬───────────────────────────┘
                                             ▼
  ┌──────────────────────────── KNOWLEDGE ENGINE (src/helix_ai) ────────────────────────────┐
  │ 1 normalise   product codes, material numbers, language                              │
  │ 2 route       rules → Apertus-8B JSON-enum intent                                     │
  │               {lookup, compare, select, same_material, install, docs_meta,            │
  │                policy_refusal, out_of_scope, clarify, open_question}                  │
  │ 3 SYSTEM 0    registry tools (SQLite): exists, lookup_code, lookup_matno, variants,   │
  │               by_substrate, select_for_buildup, same_material, pullthrough            │
  │ 4 retrieve    BM25 (FTS5) + BGE-M3 + reranker, doc-type priors, dedupe                │
  │ 5 answer      Apertus-70B, JSON answer contract, temp 0                               │
  │ 6 verify      numbers / mat.nos / codes / pages exist in cited evidence → 1 repair    │
  │ 7 render      SFS text format  +  viz spec (from registry/evidence only)             │
  └───────────────────────────────────────────────────────────────────────────────────────┘
          │ text + citations + viz spec                     │ voice line (≤ 2 sentences)
          ▼                                                 ▼
   Mac dashboard (answer card, source page viewer,    TTS adapter (ElevenLabs | Kokoro)
   tables, matrices, charts, checklist)               → glasses speaker / laptop
```

Everything except the gateway and the optional TTS runs in `docker compose up` on the Mac (or any Linux box). The Jetson is an *optional* edge node for vision/STT (section 10).

---

## 3. Repo layout (template-compliant)

```
README.md                  (template: fill team name, run instructions)
technical_report.md        (template)
challenge_description.md   (template, untouched)
LICENSE                    (Apache-2.0)
TeamName_Report.pdf        (generated at the end)
CLAUDE.md                  (section 12)
docker-compose.yml
.env.example
docs/SPEC.md               (this file)
docs/architecture.svg
src/
  helix_ai/
    config.py              env vars, model names, feature flags
    llm.py                 OpenAI-compatible client, retries, disk cache (hash of model+messages)
    normalize.py           product codes, mat.nos, numbers, language detection
    ingest/
      inventory.py         Phase 0 dataset report
      parse.py             Docling → page records (+ tables, + images, + bboxes)
      doctype.py           classify by path/filename → doc_type, version, date, language
      dedupe.py            exact hash + MinHash near-dupes (warranties, DoP languages)
      xlsx.py              custom Excel parsers (pull-through values etc.)
      srt.py               video transcripts with timestamps
    registry/
      schema.sql
      extract.py           Apertus JSON-schema extraction from product sheets / catalogue
      validate.py          every value must appear in source page text
      tools.py             deterministic lookup functions (System 0)
    index/
      build.py             FTS5 + embeddings + metadata
      search.py            hybrid search + rerank + doc-type priors
    engine/
      router.py
      policies.py          fixed refusal / redirect answers
      answer.py            prompt + JSON contract
      verify.py
      render.py            SFS text format + viz spec
      pipeline.py          ask() orchestrator, timing
    vision/
      perceive.py          VLM label reading + candidate retrieval
      gallery.py           product images extracted from PDFs + SigLIP/DINOv2 index
    voice/
      stt.py
      tts.py               adapter: elevenlabs | kokoro | none
    api/
      main.py              FastAPI
    eval/
      run_eval.py          dev/test harness
      judge.py             Apertus-70B judge
      batch.py             hidden-set runner: xlsx in → xlsx out
      synth.py             synthetic questions from registry templates
      bench_routing.py
  web/                     Vite + React + TS dashboard (no CDN at runtime)
  android-bridge/          fork of facebook/meta-wearables-dat-android sample
data/                      (gitignored) raw/, parsed/, registry.sqlite, index/, cache/
outputs/                   eval reports, plots (commit summaries only, no SFS text)
```

`.gitignore` must contain `data/`, `*.sqlite`, `outputs/**/answers_*.json` (they hold source text), `.env`.

---

## 4. The 1 GB dataset: what we know and how to use every part

I could not open the zip from my side. Everything below comes from the SFS deck, the practice set and the file names they cite. **Phase 0 runs `inventory.py` on the real files and the plan adapts to what it finds.**

### 4.1 What SFS told us
- 819 files, 1.05 GB, original formats: PDF, Word, Excel, PowerPoint, video transcripts (.txt/.srt).
- Range: 21 fasteners, 8 sleeves, 17 stress plates, tools, 9 Sika private-label sheets. Three systems: isofast, isotak, isoweld.
- **Best sources:** Product Sheets (specs, product range, material numbers) and DoPs (declared performance values).
- **Volume ≠ value:** Warranties = 227 near-identical files. FR Infos = 321 circulars 2015–2024, some superseded.
- **Gotchas:** product-range tables; Excel headers start in row 4 with values in columns per membrane (PVC / TPO / EPDM); DoPs hold 19 languages in one PDF; "BS-6,1" in documents vs "BS-6.1" in file names; catalogues are DE/FR/IT, product sheets mostly EN; answer in the user's language and cite the original.

### 4.2 Documents the practice questions actually hit

| Document | Questions | Lesson |
|---|---|---|
| Product Sheet BS-6,1 (EN, V3.01): p.1 scope/substrates, p.2 product range, p.5 installation | FS-003, 009, 017, 019, 032, 038 | Product sheets are the gold. Page-level citations. Range table as structured rows |
| System and Product Overview_FR fastening systems (EN, V4.01), p.1 | FS-004, 030, 032, X07 | One dense overview table = systems × substrates × products. Parse it into the registry |
| Flachdach-Katalog 2025 (DE) | X01, X02, X03, X05, X06, X07 | Catalogue has article numbers, packing units, combos. Main source for DE answers |
| Hardboard pre-drilling recommendations_Knauf_Aquapanel_en (06.01.2026), p.2 | FS-006, FS-007 | Small table + notes. Notes matter ("depth stop", "don't run the driver while penetrating") |
| BS-6,1 Declaration of Performance (21 pp, 19 languages), ToC p.1 | FS-010 | **Keep the ToC page indexed**: "which languages" is a question |
| isoweld Pull-through Values.xlsx, sheet "Values" | FS-029 | Must be parsed as a table; "no 2.0 mm PVC, tested 1.2/1.5/1.6/1.8" is a registry query |
| Product Sheet FI-R-20 p.3; Produktdatenblatt TIA-T25-6,3 pp.2–3 | X01, X09 | Sleeve/fastener combos with clamping-length ranges → `select_for_buildup` |
| FR_Info 2022_003 p.2 | X04 | Circulars do answer real questions. Index them, newest wins |
| ETA 23-0859 p.4 | X08 | ETAs back up "not documented" answers |

### 4.3 Handling per file type

| File type / folder | Use it for | How |
|---|---|---|
| **Product Sheets** (PDF, EN) | Registry + chunks. Highest priority | Docling with page numbers and table structure. p.2 range table → one row per variant (`code×length, mat.no, packing unit`). p.1 → substrates, material, approvals. Install page → rpm per substrate, tool requirements, "no impact driver" |
| **DoPs** (PDF, 19 languages) | Declared performance values; "is it approved" | Detect language per page. Index ToC + EN/DE/FR/IT pages only. Store declared values with page |
| **Catalogue** Flachdach-Katalog 2025 (DE/FR/IT) | Article numbers, packing units, system descriptions, combos | Page chunks + table rows into registry (`source=catalogue`). Cross-check with product sheets; on conflict prefer the product sheet and flag it |
| **System & Product Overview** | Systems × substrates × products matrix | Parse once into `system_membership` and `substrate_support` tables. Check this one by hand: it drives many answers |
| **Excel** (pull-through values, combination tables, …) | Numeric lookups | Custom parser per workbook (header row detection; membranes as columns → long format `membrane_type, thickness, product, value, unit`). Never embed Excel as flat text |
| **Word** | Recommendations, instructions | Docling → section chunks with heading path |
| **PowerPoint** | Training content | Per-slide chunks; cite as "Deck X, slide N" |
| **Video transcripts** (.srt/.txt) | Installation how-to, plain-language explanations | Chunk by ~60 s windows; cite "Training video X, 02:10–03:05". Great for "how do I install…" and for the voice answer style |
| **FR Infos** (321 circulars) | Technical bulletins | Parse number + year from file name; `superseded=True` when a newer FR Info covers the same product/topic; ranker prefers newest |
| **Warranties** (227 near-dupes) | "Is there a warranty for membrane X / term Y" | MinHash cluster → index one representative per cluster + a structured list (membrane, term, file). Low prior |
| **ETAs / approvals** | Approval scope, coatings, materials | Page chunks, medium priority |
| **Images inside PDFs** | Vision gallery + dashboard thumbnails | Extract page-1 product photos/renders per product sheet; key them by product code |

**Doc-type prior** (multiplier on the rerank score): product_sheet 1.0 · overview 1.0 · dop 0.9 · catalogue 0.9 · eta 0.8 · pullthrough_xlsx 1.0 for numeric questions · fr_info 0.7 (newest) / 0.3 (superseded) · word/ppt/video 0.6 · warranty 0.3.

### 4.4 Page-level record (the unit of citation)

```json
{
  "doc_id": "ps_bs61_en_v301",
  "doc_title": "Product Sheet BS-6,1",
  "doc_type": "product_sheet",
  "lang": "EN",
  "version": "V3.01",
  "date": null,
  "path": "…/BS-6.1/Product Sheet BS-6.1_EN.pdf",
  "page": 2,
  "section": "Product Range",
  "text": "…",
  "tables": [{"id": "t1", "rows": [["BS-6,1×300", "2156413", "500"]], "header": ["Type", "Mat. no.", "PU"]}],
  "bboxes": {"t1": [x0, y0, x1, y1]},
  "product_codes": ["BS-6,1"],
  "superseded": false
}
```

**Citation string (SFS's own format, deck slide 6):**
`Product Sheet BS-6,1 | EN | V3.01, p. 2 (Product Range)`

---

## 5. Product registry (System 0): the deterministic core

46 products plus tools. Small enough to extract fully and check by hand at key points.

### 5.1 Schema (`registry/schema.sql`)

```sql
CREATE TABLE product (
  code TEXT PRIMARY KEY,          -- canonical: 'BS-6,1', 'FI-R-20', 'TIA-T25-6,3'
  family TEXT,                    -- fastener | sleeve | stress_plate | tool | membrane_sheet
  systems TEXT,                   -- JSON list: ['isofast','isotak','isoweld']
  material TEXT,                  -- e.g. 'carbon steel, Durocoat' | 'stainless A2' | 'PA'
  coating TEXT,
  description TEXT,
  src_doc TEXT, src_page INT
);
CREATE TABLE alias (alias TEXT PRIMARY KEY, code TEXT);           -- 'BS-6.1','BS 6,1','bs61' …
CREATE TABLE variant (
  item TEXT PRIMARY KEY,          -- 'BS-6,1×300', 'FI-R-20×70n'
  code TEXT, length_mm REAL, diameter_mm REAL,
  mat_no TEXT UNIQUE, packing_unit INT,
  src_doc TEXT, src_page INT
);
CREATE TABLE substrate_support (
  code TEXT, substrate TEXT,      -- steel | timber | concrete | aerated_concrete | hardboard …
  status TEXT,                    -- documented | not_intended
  note TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE install_param (
  code TEXT, substrate TEXT, param TEXT,   -- rpm_min, rpm_max, tool_min_W, battery_min_V, battery_min_Ah, no_impact_driver
  value TEXT, unit TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE combo (                        -- sleeve + fastener + clamping range
  sleeve_item TEXT, fastener_item TEXT, substrate TEXT,
  clamp_min_mm REAL, clamp_max_mm REAL, plate TEXT,
  src_doc TEXT, src_page INT
);
CREATE TABLE pullthrough (
  system TEXT, membrane_type TEXT, membrane_product TEXT, thickness_mm REAL,
  value REAL, unit TEXT, src_doc TEXT, src_sheet TEXT, src_cell TEXT
);
CREATE TABLE predrill (
  board TEXT, board_thickness_mm REAL, with_membrane INT, system TEXT,
  predrill TEXT, note TEXT, src_doc TEXT, src_page INT
);
```

Every row carries `src_doc` + `src_page`. That's what makes every visualisation cell clickable to its source.

### 5.2 Extraction
- Apertus-70B with `response_format: json_schema`, **one page at a time**, temperature 0.
- `validate.py`: every numeric value and every mat.no must appear in that page's text after normalisation. Failed rows are dropped and logged to `outputs/registry_rejects.tsv`.
- Hand-check the overview table and the BS-6,1 / FI-R-20 / TIA-T25-6,3 sheets against the PDFs (20 min). These carry most practice questions.
- Output lives in `data/registry.sqlite` (**gitignored**). The repo ships only the extraction script.

### 5.3 Tools (all return `{data, citations[]}`)

| Tool | Answers |
|---|---|
| `exists(item)` | False-premise traps (BS-6,1×320 → no; longest is ×300, 2156413) |
| `lookup_code(code)` | Range, lengths, packing units, substrates, material |
| `lookup_matno(matno)` | Reverse lookup (1814780 → FI-R-20×70n) |
| `variants(code)` | Product range table |
| `by_substrate(substrate, family)` | "All flat-roof fasteners for concrete" |
| `not_intended(code, substrate)` | BS-6,1 on concrete → not intended + list of concrete fasteners |
| `select_for_buildup(substrate, buildup_mm, system?)` | 250 mm on concrete → TIA-T25-6,3×90 + RP50n/RP75n 210 mm, clamp 220–255 |
| `same_material(code)` | Official objective: "products using the same material" |
| `install_params(code, substrate)` | rpm, tool requirements |
| `pullthrough(system, membrane_type, thickness)` | Returns value, or "not tested" + the tested thicknesses |
| `predrill(board, thickness, membrane)` | Aquapanel questions |

---

## 6. Answering pipeline

### 6.1 Normalisation (`normalize.py`)
- Unicode NFKC, lowercase copy for matching.
- Decimal: `6.1` ↔ `6,1` (match both); multiply sign: `x`, `X`, `*`, `×` → `×` between digits.
- Product codes: match against the **registry alias table** (exact, then fuzzy with rapidfuzz ≥ 92), not a hand-written regex.
- Material numbers: `\b\d{7}\b` → `lookup_matno`.
- Language: fastText `lid.176` or simple stopword vote over DE/EN/FR/IT. Answer in that language.

### 6.2 Router (`router.py`)
1. **Rules first**, instant:
   - price / Preis / prix / prezzo / Preisliste / price list → `policy_refusal:price`
   - EAN / GTIN / barcode → `policy_refusal:ean`
   - Windsog / wind load / Bemessung / calculation → `policy_refusal:design`
   - insulation boards / Dämmplatten / membranes supply → `out_of_scope`
   - delivery time / stock / Lieferzeit → `policy_refusal:commercial`
   - question needs a product but names none ("Passt die Tülle auf unsere Schraube?") → `clarify`
2. Else **Apertus-8B** with a JSON schema enum: `{intent, products[], substrate, buildup_mm, membrane, needs_clarification, missing[]}`.

### 6.3 Fixed policies (`policies.py`): copy the golden answers' behaviour

| Policy | Answer contains | Must not |
|---|---|---|
| price | "Prices are not in the technical documents" → web shop / SAP / internal sales. May quote the mat.no | Invent a price or a price-list file name/link |
| ean | Mat.no from the product sheet; no EAN in the documents → web shop / SAP | Produce any EAN/GTIN |
| design | Wind-load design isn't in the documents → SFS Roof Calculator / wind-load calculation service | Give a load value |
| out_of_scope | The documented range = fasteners, sleeves, stress plates, tools | Recommend a non-SFS product |
| not_tested | What *is* tested (e.g. PVC 1.2/1.5/1.6/1.8 mm) → ask for a test | Extrapolate a value |
| false_premise | "X doesn't exist; the closest documented is Y (mat.no)" | Invent a mat.no |
| clarify | Ask for the specific missing items (both product codes, build-up thickness, substrate) | Guess |

Policies still go through Apertus for **wording in the user's language**, with the facts injected. The facts never come from the model.

### 6.4 Retrieval (`index/search.py`)
- Candidates: FTS5 BM25 top-40 ∪ BGE-M3 dense top-40 (query in user language **plus** an Apertus-8B translation to EN and DE: two extra embeddings, cheap).
- Boost: product-code hit in record ×1.5; doc-type prior (4.3); superseded ×0.3.
- Rerank with bge-reranker-v2-m3 → top-8 page records. Collapse near-duplicate pages (warranties, DoP languages).
- Always add registry tool results as evidence items with their own citations.

### 6.5 Answer contract (`engine/answer.py`)

Apertus-70B, thinking off, temperature 0, `response_format: json_schema`:

```json
{
  "outcome": "answer | no_answer | clarify",
  "answer": "string in user's language, 1–5 sentences",
  "claims": [
    {"text": "BS-6,1×300 has material number 2156413", "evidence_id": "e3", "quote": "2156413"}
  ],
  "follow_up_question": "string or null",
  "confidence": "high | medium | low",
  "viz": {"type": "product_table | comparison | compat_matrix | selection | range_chart | checklist | not_documented | none",
          "keys": ["BS-6,1"], "highlight": ["BS-6,1×300"]}
}
```

System prompt rules (short and strict):
- Use only the evidence. Every claim must reference an `evidence_id` and quote the exact substring.
- If the evidence doesn't answer the question, say so and say what *is* documented.
- Never extrapolate numeric values (pull-through, loads, lengths not listed).
- If product identity, substrate or build-up is missing and the answer depends on it, set `outcome=clarify`.
- Answer in `{lang}`; product codes and numbers exactly as in the source; Swiss spelling for DE (`ss`).

### 6.6 Verifier (`engine/verify.py`): copied from the Zurich winners
1. Every `quote` must be a literal substring (after normalisation) of its evidence item → else drop the claim.
2. Every number, range, mat.no and product code in `answer` must appear in some cited evidence or registry row → else repair.
3. Every mat.no must exist in `variant`; every item must pass `exists()`.
4. Cited `doc_id` + `page` must exist.
5. Language check: answer language = question language.
6. On failure: **one** repair call with the list of violations. If it still fails: remove the offending sentence and set confidence to `low`.
7. Log every violation into `outputs/verifier_log.jsonl`. This becomes the "hallucinations caught" number for the pitch.

### 6.7 Render (`engine/render.py`): match SFS's reviewed-answer style

```
{answer}

Quellen: Product Sheet BS-6,1 | EN | V3.01, S. 2 (Product Range); …
{follow_up_question}
KI Konfidenz: Hoch
```
Labels per language: EN "Sources / AI Confidence: High|Medium|Low", DE "Quellen / KI Konfidenz: Hoch|Mittel|Niedrig", FR "Sources / Confiance IA : élevée|moyenne|faible", IT "Fonti / Confidenza IA: alta|media|bassa".

Voice line for TTS: ≤ 2 sentences, numbers spoken in full ("dreihundert bis siebenhundert Umdrehungen pro Minute"), no citations, ending with "Details auf dem Dashboard."

### 6.8 Timing
`pipeline.ask()` records `t_route, t_retrieve, t_llm, t_verify, t_total`. The batch output reports `t_total`. Target: < 6 s p50 on the 70B gateway; registry/policy questions < 2 s.

---

## 7. Mac dashboard and visualisations

Vite + React + TypeScript + Tailwind; charts with **Recharts** or plain SVG, bundled (no CDN at runtime). Served by FastAPI as static files.

### 7.1 Layout (single page)
```
┌──────────────────────────────────────────────────────────────────────┐
│ [question box ……………………………] [📷 photo] [🎙 mic]   lang: auto ▾   ● glasses live │
├───────────────────────────────┬──────────────────────────────────────┤
│ ANSWER CARD                   │ SOURCE VIEWER                        │
│ answer text                   │ rendered PDF page, cited table row   │
│ citations as chips (click →)  │ highlighted (bbox overlay)           │
│ follow-up question as button  │ ◀ prev cited page ▶                  │
│ confidence badge · ⏱ 2.3 s    │                                      │
├───────────────────────────────┴──────────────────────────────────────┤
│ VISUALISATION PANEL (one of the types below)                          │
├──────────────────────────────────────────────────────────────────────┤
│ Trace (collapsible): route → tools → evidence → verifier checks ✓/✗   │
└──────────────────────────────────────────────────────────────────────┘
Tabs: Ask · Selection copilot · Evaluation · Glasses session
```

### 7.2 Visualisation types: all values from the registry or evidence, never from the LLM

| `viz.type` | When | What it shows | Data source |
|---|---|---|---|
| `product_table` | lookups, ranges, traps | Variant table (length, mat.no, PU), requested row highlighted; non-existent row shown as a red "not in range" ghost row | `variant` |
| `comparison` | "difference between isofast/isotak/isoweld", product vs product | Side-by-side attribute cards: system type (seam / field), components, substrates, material | `product`, `system_membership`, evidence |
| `compat_matrix` | "fasteners for concrete", sleeve↔fastener | Grid products × substrates (✓ documented / ✗ not intended / — not documented), each cell clickable to its source page | `substrate_support`, `combo` |
| `selection` | build-up + substrate | Stack diagram (substrate → insulation thickness → membrane) with a **clamping-range bar** showing the chosen fastener + sleeve, plus a parts list with mat.nos. Labelled "schematic, not to scale" | `combo`, `variant` |
| `range_chart` | rpm, clamp ranges, pull-through | Horizontal range bars per substrate/product; untested values shown as gaps | `install_param`, `pullthrough` |
| `checklist` | clarify | "To answer this I need: ☐ sleeve code ☐ fastener code" with quick-pick buttons from the registry | router `missing[]` |
| `not_documented` | refusals | What was asked vs what *is* documented (e.g. tested PVC thicknesses), plus the redirect (web shop / Roof Calculator) | policies + registry |
| `vision_candidates` | photo input | Photo, label text read, top-3 catalogue images with similarity, "confirm which one" buttons | vision module |

**Source viewer:** FastAPI endpoint `/api/page/{doc_id}/{page}.png` renders with pypdfium2 (Apache/BSD) at 150 dpi; overlay the bbox from Docling provenance for the cited table/row. This is the strongest anti-hallucination visual you have.

### 7.3 Selection copilot tab
Form: substrate (steel / timber / concrete / …), build-up thickness mm, membrane type (PVC / TPO / EPDM / bitumen), system preference. It calls `select_for_buildup` and renders `selection` + the parts list + "Export as PDF" (server-side, all rows cited). Directly covers practice questions X01, X07 and X09, and it's the "engineering configurator" you wanted, done safely.

---

## 8. Evaluation harness (build this first, ~1 hour)

### 8.1 Data splits
- **dev** = `SFS_training_set_10` + `SFS_extra_training_set_10` (20 questions)
- **test** = `SFS_test_set_5`: run at most **twice** (Sat ~09:30 and final). Never tune on it.
- **synthetic** = ~40 questions generated by `synth.py` from registry templates, each with a known answer and citation:
  - "Materialnummer für {item}?" (DE/EN/FR/IT)
  - "Gibt es {code}×{nonexistent_length}?" (trap)
  - "{code} auf {not_intended_substrate}?" (refusal + alternatives)
  - "Preis / EAN für {item}?" (policy)
  - "Welche Drehzahl für {code} in {substrate}?"
  - Spot-check 10 by hand against the PDFs before trusting them.

### 8.2 Judge (`eval/judge.py`): Apertus-70B, open-weights (Zurich rule)
Input: question, golden answer, must-have facts, must-not-say, expected result, bot answer. Output JSON:
```json
{"outcome_match": true, "must_have_hit": 3, "must_have_total": 4,
 "must_not_violated": false, "correctness": 0|1|2, "notes": "…"}
```
Plus deterministic checks: cited doc title fuzzy-matches the "Source of truth" doc (≥ 85), cited page equal.

### 8.3 Metrics reported (`outputs/eval_<run>.md` + plots)
- Outcome accuracy (answer / no_answer / clarify), the biggest lever: 9 of 15 golden items are non-answers
- Correctness (0–2 mean), must-have recall, must-not-say violations (target 0)
- Source doc accuracy, page accuracy
- Latency p50 / p95
- Verifier: claims dropped, repairs triggered
- 95 % Wilson intervals (n is tiny, so say so, as Zurich #1 did)

### 8.4 Hidden-set batch runner (`eval/batch.py`)
```
python -m helix_ai.eval.batch --in final_questions.xlsx --out answers_teamname.xlsx
```
Reads any column named like `Question`/`Frage` (+ optional `ID`), writes:
`ID | Question | Language | Answer | Sources | Confidence | Outcome | Response time (s)`.
Also writes a `.jsonl` with full traces. Test it on the practice xlsx tonight. **This file is literally what gets scored.**

### 8.5 Routing benchmark (`eval/bench_routing.py`): the "System 0/1/2" slide
Configs on dev + synthetic: (a) 70B only, (b) 70B thinking on, (c) 8B only, (d) **routed** = System 0 tools/policies → 8B for simple open questions → 70B otherwise → 70B-thinking only if the verifier fails twice.
Plot score vs p50 latency (Pareto). Pitch name: **"evidence-first routing"**.
Note: per the model card, tool calling isn't supported in thinking mode, so the thinking path gets evidence pre-fetched, not tools.

---

## 9. Lessons from the Zurich winners, mapped to our build

| Winner | What they did | Our version |
|---|---|---|
| #1 Urteilsradar (Suva) | Score = 0.65 × Apertus + 0.25 × rules + 0.10 × similarity, every part visible in the UI | Confidence = blend of retrieval score, verifier pass/fail, router certainty, registry hit; shown as a breakdown in the Trace panel |
| #1 | Quotes not found verbatim in the source are **dropped** | §6.6 step 1 |
| #1 | Dates/citations/outcome checked by code; one automatic correction round | §6.6 steps 2–6 |
| #1 | Honest eval: in-sample vs cross-split vs held-out, with CIs and an error-cause table | §8.3 + an error table in the report (cause → count → example) |
| #1 | Prompt changelog with the measured effect of each version | `docs/prompt_changelog.json`, updated after every eval run |
| #1 | Responses cached by hash of model + messages → reruns reproduce | `llm.py` disk cache; temp 0 |
| #1 | Runtime host allow-list; grep for openai.com / anthropic etc. before submitting | `config.py` allow-list: gateway + optional TTS host only |
| #1 | Human-in-the-loop, four-eyes, audit log | "Flag answer" button → `feedback.jsonl`; flagged answers shown on the Evaluation tab (future SFS integration story) |
| #2 PrismAI (Galaxus) | Constrained outputs (classification heads) beat free JSON: 0.750 → 0.861 | JSON schema with enums for router, outcome, confidence, viz type |
| #2 | SigLIP-384 + DINOv2-L features for visual tasks | The same pair for product-image retrieval (§11) |
| #3 Vocare (Suva, **2 people**) | Logprobs → expected score instead of asking for a 0–100 number | If the gateway returns logprobs, compute router confidence from token probabilities of the intent enum |
| #3 | `json_schema` enums for classification | Router + viz type |
| #3 | Per-sentence factual check: quote the passage, drop if not found | §6.5 `claims[]` + §6.6 |
| #3 | Agent with tools, max 10 calls | Registry tools; cap at 4 tool calls per question |
| #3 | One container + one OpenAI-compatible endpoint; build-time vs runtime table | §14 |
| All three | No hardware gimmicks; rigour, transparency, one-command deploy | The glasses are *one input*, never the point of the pitch |

---

## 10. Hardware roles

| Device | Role | Time-box |
|---|---|---|
| **Mac** | Runs everything in `docker compose` (API, index, embeddings via MPS outside Docker if needed, dashboard). Main demo machine | — |
| **Keera / CSCS gateway** | Apertus 70B + 8B for all answering, extraction and judging | — |
| **Samsung S24 Ultra** | Android bridge app for the glasses; also a phone-camera fallback (open the dashboard in Chrome, `<input type=file accept="image/*" capture="environment">`) | — |
| **Meta Ray-Ban Gen 2** | Input/output modality: photo + mic in, voice out | 45-min smoke test at 18:30 (gate G1) |
| **Jetson AGX Orin 64 GB** | *Optional* edge perception node: Gemma 4 (E4B or 12B, GGUF via llama.cpp) for label OCR + Whisper. Story: "on-site, no cloud". **Not** used for the scored run | 90 min max, Saturday morning, only if everything else is green |

**Demo network:** run the Mac and the S24 on the **S24's hotspot**, not venue Wi-Fi.

---

## 11. Why we don't "just recognise the screw from the photo" (and what we do instead)

**Your question:** the documents contain product photos, so why not recognise the part from its appearance? Do we need to train a CV model?

**Short answer:** we *can* recognise the **family** from appearance, as a candidate generator, without training. We **can't** reliably recognise the **exact orderable item** from appearance alone, and no model trained by tomorrow will change that. The reasons:

1. **The deciding attributes aren't visible.** The orderable item is `code × length` (BS-6,1×80 vs ×300; FI-R-20×70n vs ×210). Length, diameter and coating aren't recoverable from a single photo without a scale reference. Many fasteners share head type and colour; the differences (thread pitch, drill point for steel vs timber vs concrete) are millimetre-scale.
2. **Domain gap.** The documents hold roughly 1 clean studio render per product. Field photos are dirty, angled, partly hidden, in a hand or a box. One clean image per class doesn't train a classifier that works in the field.
3. **No labelled field photos, so no honest evaluation.** We couldn't measure accuracy, and SFS weighs "wrong confident answer" as the worst outcome (deck slide 4).
4. **Time.** PrismAI's vision model took ~4 h per run on an A100, with ~12,000 labelled images. We have hours and ~50 images.

**What we build instead (no training, ~3 h):**

```
photo ──► (1) VLM read: Apertus-1.5 image input, fallback Gemma 4
         │     "Transcribe every printed text, code or number. Describe: part type
         │      (screw / sleeve / plate / tool), head, tip, colour, sleeve shape."
         │     → regex for product codes / 7-digit mat.no → registry → EXACT match (best case: box label)
         │
         └► (2) Retrieval: SigLIP-384 + DINOv2-L embeddings of the photo vs the product-image
               gallery extracted from product sheets / catalogue (+ flips/crops/colour jitter)
               → top-3 families with similarity
         ▼
   decision:  code/mat.no read on label → answer directly (high confidence)
              only appearance → show top-3 candidates, ASK: "Which one, and what length?
              Read it off the box or measure it" → then answer (medium confidence)
              low similarity → "I can't identify this part from the photo"
```

- **Sleeves and stress plates** are visually distinctive (shape, colour, diameter ratios), so retrieval works much better for them than for screws. Demo with a sleeve or a box label.
- **Quick win if SFS has physical samples at the venue (ask Nick):** take ~20 phone photos per part for 6–8 parts (20 minutes), add them to the gallery. kNN with SigLIP+DINOv2 on real photos is far stronger than on renders. Still no training needed.
- **Don't** fine-tune a detector or classifier this weekend.

---

## 12. `CLAUDE.md` (put in the repo root)

```markdown
# Project: SFS Product Knowledge Assistant (Hack Apertus Basel)

Spec: docs/SPEC.md — read the relevant section before coding a module.

## Hard rules
- NEVER commit SFS documents, extracted text, embeddings, registry.sqlite or answer traces. All of that lives in data/ (gitignored).
- Keep the template layout: README.md, technical_report.md, challenge_description.md, LICENSE, src/. Don't rename or move them.
- All user-facing answer text is generated by Apertus via LLM_BASE_URL / LLM_NAME / LLM_API_KEY (OpenAI-compatible). No other LLM writes answers.
- Allowed other models: open-weights only, for perception/retrieval (BGE-M3, bge-reranker-v2-m3, SigLIP, DINOv2, Gemma 4 for image OCR, Whisper, Kokoro). ElevenLabs only behind TTS_PROVIDER, default off.
- Numbers, material numbers, product codes and lengths in answers must come from evidence or the registry. Never let a model invent or "fix" them.
- Every visualisation value comes from the registry or evidence with src_doc + src_page.
- Temperature 0 for answering, routing, extraction and judging. Cache all LLM calls in data/cache.
- No CDN, web fonts or telemetry at runtime. Bundle the frontend.

## Commands
- uv run python -m helix_ai.ingest.inventory data/raw
- uv run python -m helix_ai.ingest.parse && uv run python -m helix_ai.registry.extract && uv run python -m helix_ai.index.build
- uv run python -m helix_ai.eval.run_eval --split dev
- uv run python -m helix_ai.eval.batch --in X.xlsx --out Y.xlsx
- uv run uvicorn helix_ai.api.main:app --reload
- cd src/web && npm run dev
- docker compose up --build

## Workflow
- After any change to prompts, router, retrieval or verifier: run eval on dev, append the result to docs/prompt_changelog.json.
- Never run eval on the test split unless the human says "run test".
```

---

## 13. Claude Code prompts, phase by phase

Run two Claude Code sessions in parallel (one per person), on separate branches, and merge often. Each prompt assumes `CLAUDE.md` and `docs/SPEC.md` are in the repo.

**P0 Scaffold (A, 17:30)**
> Create the project per docs/SPEC.md §3 inside this template repo using uv (Python 3.11). Add config.py with env vars LLM_NAME, LLM_BASE_URL, LLM_API_KEY, LLM_FAST_NAME, VISION_BASE_URL, VISION_MODEL, TTS_PROVIDER, ELEVENLABS_API_KEY. Write llm.py: an OpenAI-compatible client with retries, a disk cache keyed by sha256(model+messages+params), and helpers chat(), chat_json(schema). Write scripts/smoke_gateway.py that: lists models; times one 8B and one 70B call; tests response_format json_schema; tests logprobs; tests an image input and an audio input to Apertus. Print a table of what works. Add .gitignore per SPEC §3.

**P1 Inventory (T, 17:45)**
> Write helix_ai/ingest/inventory.py per SPEC §4. Walk data/raw recursively and output outputs/inventory.md + data/inventory.parquet: path, ext, size, folder, sha256, guessed doc_type (rules on path and file name: product sheet, DoP, catalogue, overview, ETA, FR Info with number+year, warranty, video transcript, excel, ppt, word), language guess, page count, whether PDFs have a text layer, exact-duplicate groups, near-duplicate clusters (MinHash on the first 2 pages). Summarise counts per doc_type and list the 30 largest files.

**P2 Parse (T)**
> Implement ingest/parse.py with Docling for PDF/DOCX/PPTX producing page records exactly as SPEC §4.4 (doc_title, doc_type, lang, version parsed from title/footer, page, section heading, text, tables with header+rows, table bboxes, product_codes). Implement ingest/xlsx.py with a header-row detector and a long-format converter for "isoweld Pull-through Values.xlsx" (membranes as columns). Implement ingest/srt.py (60 s windows with timestamps). DoPs: detect language per page, keep the ToC page and EN/DE/FR/IT pages, mark the others skip. Extract page-1 product images from product sheets into data/images/{code}.png. Write to data/parsed/*.jsonl. Add a unit test that checks the BS-6,1 product sheet p.2 table contains 2156413.

**P3 Eval harness + batch runner (A, 18:30, before anything else on your side)**
> Implement SPEC §8: eval/run_eval.py (splits dev/test/synthetic from practice_set/*.jsonl), eval/judge.py (Apertus-70B judge with the JSON output in §8.2, plus deterministic source-doc fuzzy match and page match), metrics + Wilson CIs, markdown report to outputs/. Implement eval/batch.py exactly as §8.4. Use a stub pipeline.ask() that returns "not implemented" so the harness runs end-to-end now.

**P4 Registry (A)**
> Implement SPEC §5: schema.sql, registry/extract.py (Apertus-70B json_schema extraction per page for product sheets, the System and Product Overview, the Flachdach-Katalog 2025 tables, FI-R-20, TIA-T25-6,3; pull-through from xlsx.py; predrill from the Aquapanel recommendations), registry/validate.py (each value must appear in the page text after normalisation; rejects to outputs/registry_rejects.tsv), alias generation (6,1/6.1, ×/x, spacing), and registry/tools.py with all tools in §5.3 returning {data, citations}. Add tests for: exists("BS-6,1×320") is False; lookup_matno("1814780") → FI-R-20×70n; pullthrough(isoweld, PVC, 2.0) → not tested + [1.2,1.5,1.6,1.8].

**P5 Index (T)**
> Implement SPEC §6.4: SQLite FTS5 over page records, BGE-M3 dense embeddings (sentence-transformers, MPS if available), bge-reranker-v2-m3, doc-type priors from §4.3, superseded handling for FR Infos (newest per topic), near-duplicate collapse. search(query, lang) returns the top-8 evidence items with ids e1..e8 and citation strings in SFS format.

**P6 Router + policies + answer + verifier + render (T, then A reviews)**
> Implement SPEC §6.1–6.8 in engine/. Router: rules first, then Apertus-8B with a JSON-schema enum. policies.py per the §6.3 table. answer.py with the JSON contract §6.5 on Apertus-70B. verify.py with all 7 steps of §6.6 and one repair round. render.py producing the SFS text format and a ≤ 2-sentence voice line. pipeline.ask() with timings. Wire it into the harness and run eval on dev. Write the results and an error table to outputs/ and docs/prompt_changelog.json.

**P7 API (A)**
> FastAPI in api/main.py: POST /api/ask {question, lang?} → {text, answer_json, citations, viz_spec, viz_data, timings}; POST /api/ask_multimodal (multipart image?, audio?, text?) → perceive then ask, plus voice_url; GET /api/page/{doc_id}/{page}.png with an optional bbox overlay; GET /api/registry/...; WS /ws/session to push glasses answers to the dashboard; GET /api/eval/latest. Serve src/web/dist as static files.

**P8 Dashboard (A)**
> Build src/web per SPEC §7: the single-page layout, answer card, citation chips opening the source viewer with bbox highlight, a Trace panel, and the viz components product_table, comparison, compat_matrix, selection (stack diagram + clamp-range bar, labelled "schematic, not to scale"), range_chart, checklist, not_documented, vision_candidates. Every cell links to src_doc/src_page. Tabs: Ask, Selection copilot, Evaluation (reads /api/eval/latest), Glasses session (WS live feed). No CDN. Clean, industrial look; SFS-neutral colours, no SFS logo.

**P9 Vision (A, Saturday morning)**
> Implement SPEC §11: vision/gallery.py (SigLIP-SO400M-384 + DINOv2-L embeddings of data/images with flip/crop/colour augmentations, cosine kNN), vision/perceive.py (VLM read via VISION_BASE_URL: Apertus first, Gemma 4 fallback; parse codes and mat.nos; decision logic exact / candidates+clarify / unknown). Return a vision_candidates viz spec.

**P10 Voice (A)**
> voice/stt.py: Apertus audio input if the smoke test passed, else faster-whisper large-v3. voice/tts.py: an adapter with elevenlabs (eleven multilingual model, a German voice chosen via env ELEVENLABS_VOICE_ID) | kokoro | none, returning a wav/mp3 URL. Swiss spelling post-processing for DE (ß→ss). Optional "dialect" flag that asks Apertus-8B to rephrase the voice line into Swiss German.

**P11 Glasses bridge (A, only if G1 passed)**
> In src/android-bridge, fork facebook/meta-wearables-dat-android's sample app. Add a push-to-talk button: capture one photo frame from the glasses camera, record audio from the glasses mic until release, POST multipart to http://<mac-ip>:8000/api/ask_multimodal, play the returned voice_url through the glasses speakers. Show the answer text on the phone. Make the Mac IP configurable in-app. Use the Mock Device Kit for testing without glasses.

**P12 Packaging (T, Saturday 10:30)**
> docker-compose.yml with an api (Python, builds the index from data/raw on first start if missing) and the web build. .env.example. Verify from a clean clone in a fresh directory. Fill technical_report.md per the template, incl. the target-architecture table (build time vs runtime), every model with version and role (including Claude Code as a dev-time coding assistant and ElevenLabs as an optional runtime TTS adapter), eval results with CIs, error table, limitations. Generate TeamName_Report.pdf (≤ 6 pages).

---

## 14. Deployment statement (for the report)

**Target: a) on-premise and b) air-gapped; c) Swiss cloud works unchanged.**

| | Build time (network) | Runtime |
|---|---|---|
| Code | PyPI / npm, pinned (`uv.lock`, `package-lock.json`) | none |
| Data | SFS zip (manual download) → `data/raw` | none |
| Retrieval models | BGE-M3, bge-reranker, SigLIP, DINOv2 from Hugging Face, baked into the image | local |
| Apertus | none | `LLM_BASE_URL` (CSCS/Keera for the hackathon; vLLM on own GPUs on-prem; 70B BF16 needs 2× 80 GB) |
| Vision fallback | Gemma 4 weights | local (Mac/Jetson) |
| TTS | Kokoro weights | local; ElevenLabs optional, off in the sovereign profile |

Future SFS integration: the engine is a plain Python package + OpenAI-compatible endpoint, so it can run as a Databricks job/notebook (SFS said Databricks testing would be "desirable"). The registry is SQLite and can move to Delta tables.

---

## 15. Timeline and gates (A = you, T = teammate)

| Time | A | T |
|---|---|---|
| **Fri 17:30–18:30** | P0 scaffold + gateway smoke test (Keera key from sprintd Perks) | Download + unzip, P1 inventory |
| 18:30–19:15 | **G1: 45-min glasses smoke test** (DAT sample app streams a frame into your code?) while Claude Code runs P3 | P2 parse |
| 19:15–22:00 | P3 harness + batch runner → P4 registry | P2 → P5 index |
| 22:00–00:30 | P7 API + P8 dashboard skeleton | P6 engine; first dev eval |
| **00:30 G2** | Dev eval #1. If outcome accuracy < 80 % or must-not-say violations > 0 → A switches to helping T until fixed | |
| 00:30–07:00 | Sleep in shifts; let registry extraction and index builds run | |
| 07:00–09:30 | P8 viz polish, P9 vision, P10 voice | Error table fixes; synthetic set; routing benchmark |
| **09:30** | **Test-set run #1.** Freeze core prompts at 10:30 | |
| 10:30–12:00 | P11 glasses end-to-end (if G1 passed) or phone camera | P12 packaging + report |
| 12:00–13:00 | Record the demo video (several takes; screen + glasses POV) | Report PDF, README |
| 13:00–14:00 | Deck (≤ 10 slides) | Final checks: clean clone, public repo, links |
| **14:00** | **Submit on sprintd** (tick "own work", press Submit; a draft doesn't count) | |
| 14:00–15:00 | Rehearse the 7-minute pitch; keep the batch runner ready for the hidden questions | |

**Gates:**
- **G1 (19:15):** glasses frame reaches your code → keep glasses. Else → the phone camera in the dashboard is the "field" modality. Don't revisit.
- **G2 (00:30):** quality first.
- **G3 (Sat 09:00):** vision works on 5 real photos (box labels / sleeves) → show it. Else show label OCR only.
- **Jetson:** only after 10:30 and only if A is ahead of schedule.

---

## 16. Pitch, video and deck

**2-minute video**
1. 0:00–0:10 Problem: 819 files, 4 languages; a guessed number on a roof is a liability.
2. 0:10–0:50 Dashboard: (a) "Welche Drehzahl … BS-6,1 in Holz?" → answer + click the citation → highlighted page; (b) "Materialnummer BS-6,1×320" → "doesn't exist; longest ×300, 2156413" with the ghost row; (c) FR 2.0 mm PVC isoweld → not tested, tested thicknesses chart.
3. 0:50–1:15 Selection copilot: concrete, 250 mm → stack + clamp bar + parts list, all cited.
4. 1:15–1:35 Evaluation tab: dev/test scores, 0 must-not-say violations, hallucinations caught by the verifier, p50 latency.
5. 1:35–2:00 Glasses POV: look at a sleeve/box label → "Welche Schraube passt dazu?" → spoken answer, dashboard updates live. End card: "Apertus does the reasoning. Deployable on-prem and air-gapped."

**Deck (≤ 10 slides)**
1 Problem · 2 What we built (one sentence + screenshot) · 3 **One-page architecture** (SFS asked for this) · 4 How Apertus is used (70B answer/extract/judge, 8B routing) · 5 Evidence-first routing (Pareto plot) · 6 Trust: verifier + citations + refusals (examples) · 7 Results with CIs + error table · 8 Field modality (glasses/phone) · 9 Sovereign deployment + SFS/Databricks integration path · 10 Business value (engineer hours saved; fewer wrong-spec incidents) + next steps

**Live pitch:** run 3 questions live, then hand Nick the keyboard: "Ask it anything."

---

## 17. Risk register

| Risk | Mitigation |
|---|---|
| Gateway slow or down | Disk cache; record the video from cached runs; the 8B fallback path is measured |
| Gateway doesn't accept images or audio | Gemma 4 for vision, Whisper for STT (both open weights) |
| Organisers reject ElevenLabs | `TTS_PROVIDER=kokoro`; nothing else changes |
| Registry extraction errors | validate.py + hand-check of the key sheets + provenance on every cell |
| Venue Wi-Fi | Phone hotspot; cached demo run as a backup video |
| DAT SDK / Meta AI app registration fails | Gate G1; phone-camera fallback |
| Overfitting to 20 dev questions | Synthetic set + test set run max twice + error table by cause |
| Committing SFS data by accident | .gitignore + pre-commit check that fails if data/ or *.sqlite is staged |