# helix_ai: system overview, glasses runbook, results and plan (Sat 5 Dec 2026, 09:05)

Everything that exists today, how it works, what was measured, and what is left. Numbers are copied from the committed
outputs (paths given); "verified" means seen working on this machine today; "untested" means built but not yet seen on
real hardware.

---

## 1. Getting the glasses to work (runbook)

### 1.1 What you need running

| Piece | How | Check |
|---|---|---|
| Helix server (one instance, plain HTTP) | `uv run uvicorn helix_ai.api.main:app --host 127.0.0.1 --port 8001` | http://localhost:8001 opens the dashboard |
| Phone link (wireless debugging) | `scripts/glasses_link.sh 8001` (keeps `adb reverse tcp:8000 tcp:8001` alive, reconnects via mDNS every 5 s) | prints `linked: phone localhost:8000 -> Mac :8001` |
| Phone | S24: **Bluetooth ON**, Wireless debugging ON (Developer options), same Wi-Fi as the Mac (or Mac on the S24 hotspot) | — |
| Glasses | Ray-Ban Meta, paired **only through the Meta AI app**, on your head (they sleep when taken off) | Meta AI shows them connected |
| App | "CameraAccess" (our build, `src/android-bridge/CameraAccess`) open on the phone | app shows the glasses connected |

### 1.2 The flow (verified 08:56 today)

1. In the chat (http://localhost:8001), press **📷 glasses photo** in the message bar.
2. The phone app receives the command within ~1 s, starts the glasses camera session + preview itself if needed, takes a
   full photo through the Meta Wearables toolkit and posts it to the server.
3. The photo pops up in the chat with the label text boxes, and the product is confirmed against the registry
   (e.g. "BS-6,1×300 · 2156413"). The left column shows the live view ("● glasses live").
4. Ask about it: **hold space** on the Mac, speak, release (or type). "It / this / das" means the photographed product.
5. The answer appears in the chat; the phone app also plays it through the glasses speakers.

First photo ~10 s (camera start), afterwards only the capture itself (not yet timed).

### 1.3 What the glasses can and cannot do (Meta Wearables toolkit 1.1.0, checked in the SDK binaries)

| Wanted | Possible? | What we do instead |
|---|---|---|
| Glasses capture button -> our app | **No.** Button and touchpad events are internal to the toolkit; the button photo goes to Meta AI | 📷 in the chat, the app's capture button, or a touchpad tap (below) |
| Hold the touchpad and speak to our app | **No.** Tap-and-hold always opens Meta AI | hold space on the Mac, or the app's hold-to-ask button |
| Single touchpad tap -> our app | Probably: it arrives as a Bluetooth play/pause key; the app holds a media session to receive it | **untested on the glasses**: tap 1 photo, tap 2 listen, tap 3 send |
| Camera stream + full photos | Yes (verified) | live view on the dashboard, photos into the chat |
| Glasses microphone | Yes (Bluetooth headset mic) | used by hold-to-ask / tap flow |
| Answers in the glasses speakers | Yes (glasses are the phone's media output, A2DP verified) | app plays the answer audio |
| Glasses -> Mac without the phone | **No.** The toolkit only runs in a phone app | phone is the bridge |

### 1.4 Troubleshooting (all seen today)

| Symptom | Cause | Fix |
|---|---|---|
| Glasses never connect, app shows CONNECTING | Phone Bluetooth was off (`bluetooth_on=0`) | Bluetooth on |
| `Client security clearance failed` | Paired via Android Settings: bond has no LE keys | Unpair in Android Bluetooth settings, pair **only via Meta AI**, then Connect again in the app |
| App link flips CONNECTED -> CONNECTING | Glasses asleep (taken off) or out of range | Put them on; wait a few seconds |
| Chat says nothing after 📷 | Phone link lost (wireless debugging off after a Wi-Fi change) | Turn Wireless debugging on; the watcher reconnects |
| Camera permission screen on the phone | First camera use asks via Meta AI | Allow once |

---

## 2. Architecture

```
SFS documents (819 files: product sheets, catalogues, DoPs, FR info, ETAs)  data/raw (never committed)
   │ ingest.parse  ─────────────►  data/parsed (pages, text, tables, bboxes)
   │ registry.extract ──────────►  data/registry.sqlite  (structured product facts, each with src_doc + src_page)
   │ index.build ───────────────►  data/index  (BGE-M3 dense 7,194 chunks + BM25 FTS, 608 sections; bge-reranker-v2-m3)
   ▼
ENGINE  engine.pipeline.ask(question)            (scored; frozen at 09:30)
   router (rules) → FactBook (registry) → templates (no LLM) ─────────────┐
        └► retrieval (hybrid + rerank, 8B translation for EN/DE) → Apertus 70B/8B (JSON: answer + claims with quotes)
             → verifier (numbers / codes / quotes vs evidence, coverage, attribution, language) → 1 repair if needed
             → number-label fix → citations (page where each value was found) → render (text, voice line, viz)  ┘
FIELD LAYER  /api/field/*                         (not scored; demo + glasses)
   speech-to-text (ElevenLabs Scribe v3 + registry keyterms → local Whisper fallback) → language
   → photo: RapidOCR → registry confirmation ("Meinten Sie …?")      → references ("it / this / das" → photographed product)
   → roof-zone context (only for which / fits / here, never over a surface the user names)
   → TEAM MEMORY lookup (same verified question asked before?) → engine.ask → memory store → voice line → TTS (background)
   → broadcast to dashboards (WebSocket) + /api/field/recent for the phone app
CLIENTS
   dashboard (React, bundled, no CDN)   phone app (Android, Meta Wearables toolkit)   phone page field.html
```

### 2.1 Data and knowledge

- **Registry** (`data/registry.sqlite`, built by `registry/extract.py`): 54 products, 391 variants, 760 material
  numbers, 136 sleeve+fastener combinations (clamping ranges), 124 installation parameters (rpm per substrate, tool,
  battery), 168 pre-drilling rows, 119 pull-through values, 69 substrate-support rows, 235 system-matrix rows,
  729 aliases, 615 "combine with" rows, 674 document records. Every row keeps `src_doc` + `src_page`.
- **Index**: BGE-M3 dense vectors (7,194 chunks) + SQLite FTS BM25, fused by reciprocal rank, reranked by
  bge-reranker-v2-m3. Open-weights models only, run locally.

### 2.2 Engine (`src/helix_ai/engine/`)

| Step | File | What it does |
|---|---|---|
| Router | `router.py` | Rule-based intent (price, EAN, design, out of scope, clarify, false premise, material-number lookup, lookup, not intended, pull-through, select, compare, install, open question …) and entities (codes, items, mm values, substrate, membrane, systems). ~2 ms. |
| Facts | `facts.py` | Builds a "FactBook" of verified registry facts for the intent, each with its source page. |
| Templates | `templates.py` | Deterministic answers in DE/EN/FR/IT for intents fully decided by the registry (lookups, ranges, false premises, not-intended substrates, selections, policy refusals, ask-backs). ~0.02 s, no LLM. |
| Retrieval | `index/search.py` | Hybrid search + rerank; 8B translates the question to EN+DE for cross-language recall. |
| Answer | `answer.py` | Apertus (70B main, 8B for registry-fixed intents) with a JSON contract: outcome, answer, claims with evidence id + exact quote, follow-up, confidence. Temperature 0, cached. |
| Verifier | `verify.py` | Every number, code and quote must be in the evidence; registry facts must be covered; material numbers attributed to the right item; answer language. One repair round, then offending sentences are stripped. |
| Fallback chain | `pipeline.py` | 70B → 8B → fallback endpoint → evidence-only answer / deferred queue. Offline mode = templates + registry only. |
| Citations / render | `cite.py`, `render.py` | Cite the page where each value was found; voice line; visualisation data (product table, comparison, compatibility matrix, selection, range chart, checklist, pre-drill table). |

### 2.3 Field layer (`src/helix_ai/field/`, `src/helix_ai/api/field.py`, `src/helix_ai/voice/`)

- `/api/field/turn`: one pipeline for chat, phone page and glasses (text, audio, photo).
- **Speech-to-text**: ElevenLabs Scribe v3 (`voice/stt_elevenlabs.py`) with up to 100 registry keyterms (product codes,
  system names), 1.1–1.5 s; no speech → immediate "didn't catch that"; Scribe failure → local faster-whisper.
  Languages: English and (Swiss) German first; a voice turn not detected as EN/DE is re-transcribed as German.
  Answers in Swiss Standard German ("ss"). Swiss German speech **not yet tested by a native speaker**.
- **Photo**: RapidOCR boxes → registry match → confirmed product, or "Meinten Sie …?" on a near-miss number.
- **References** (`refs.py`): "this screw / the previous one / it / das" → the confirmed product.
- **Zone context**: fictional "Basel Roof A" (zone A steel/PVC/150 mm, zone B concrete/TPO/250 mm), only for
  which/fits/here questions; skipped when the question names its own surface ("glass roof").
- **Team memory** (`answer_memory.py`): a verified LLM answer is stored once (who asked, tokens, time). The next
  person asking the same thing (BGE-M3 cosine ≥ 0.90, same language, **identical** products / numbers / substrate /
  membrane / route) gets it in ~0.05 s with no LLM call. Feedback: helpful / unclear (next person gets a fresh
  answer + the follow-up the first needed) / wrong (retired). Retired automatically when registry or index change.
  Warm-up (`python -m helix_ai.field.answer_memory --warm [--dbq]`): 13 verified answers from the demo list, the
  SFS practice set and DBQ. Graph view: ◎ memory graph.
- **Voice out**: ElevenLabs TTS, numbers spoken in the answer's language; silent by default in the chat (switch in the
  message bar), always on for the glasses.

### 2.4 Dashboard (`src/web/`)

Chat (default): glass UI; composer with read-aloud switch, 📷 glasses photo, + photo, mic; hold space to talk (orb +
waveform + screen glow; stops any playback first). Answers show path (registry template / Apertus 70B / 8B / team
memory), confidence, sources (page viewer), feedback. Interactive visuals, values only from the registry with source
pages: build-up explorer (substrate + slider -> combination table, cross-section, clamping bar), install card (rpm per
substrate, tool, battery, no impact tool; "hole positions are not specified in the documents"), photo with OCR boxes,
HyperFrames explainer clip for zone B (pre-rendered, 14 s). Conversation survives tab switches and reloads.
Other tabs in the same shell: Field, Ask (classic), Evaluation (incl. final benchmark), Auditor, Glasses. Language:
Auto (EN / Schweizerdeutsch), English, Deutsch.

### 2.5 Phone app (`src/android-bridge/CameraAccess`)

Meta's CameraAccess sample (Wearables toolkit 1.1.0) + Helix: live preview frames -> `/api/glasses/frame` (~3/s),
photos -> `/api/field/capture`, questions -> `/api/field/turn`, dashboard commands via `/api/glasses/command`
(photo / listen / send), dashboard answers spoken via `/api/field/recent` + `/api/field/speak`, touchpad tap via a
media session (untested). Connects to `http://localhost:8000` on the phone = the Mac's 8001 through `adb reverse`.

### 2.6 Rules the system keeps

Only Apertus writes answer text; temperature 0; every number/code from the registry or the cited page; other models only
open-weights for perception/retrieval (BGE-M3, bge-reranker, RapidOCR, Whisper) plus ElevenLabs for voice (optional,
audio leaves the device); no CDN or web fonts; SFS data, registry, index, answers never committed.

---

## 3. Results

### 3.1 Final benchmark (`outputs/benchmark_final.md`, commit e86d636, judge v3, cache off, concurrency 1, interleaved)

**dev (SFS practice set, n = 20)**

| System | Hallucination | Right outcome | Fully correct | Right page | p50 | No LLM |
|---|---|---|---|---|---|---|
| Apertus 70B alone | 8/20 | 6/20 | 3/20 | 0/7 | 3.1 s | 0 % |
| Standard RAG (LlamaIndex defaults, BGE-M3, top-5) | 2/20 | 15/20 | 12/20 | 5/7 | 4.0 s | 0 % |
| **helix (full pipeline)** | **1/20** | **19/20** | **16/20** | **7/7** | 7.4 s | 45 % |

**DBQ (151 registry-generated questions, DE/EN/FR/IT)**

| System | Hallucination | Right outcome | Fully correct | Right page | p50 | No LLM |
|---|---|---|---|---|---|---|
| Apertus 70B alone | 69/151 | 73/151 | 25/151 | 0/125 | 2.0 s | 0 % |
| Standard RAG | 33/151 | 94/151 | 89/151 | 97/125 | 2.5 s | 0 % |
| **helix** | **8/151** | **149/151** | **132/151** | **117/125** | **0.02 s** | **83 %** |

helix over the night (dev, re-judged with v3): earliest 14/20 (4 hallucinations) -> mid-night 15/20 (0) -> 05:07 16/20 (0).

### 3.2 Capability ladder (`outputs/ladder_levels.md`): hallucination (code-only) / right outcome / fully correct / right doc+page

| Level | dev | DBQ |
|---|---|---|
| L0 70B alone | 45 % (5 %) / 35 % / 15 % / 0 % | 46 % (20 %) / 46 % / 17 % / 0 % |
| L1 + BM25 top-5 | 30 % (15 %) / 60 % / 55 % / 14 % | 17 % (11 %) / 82 % / 59 % / 19 % |
| L2 + hybrid + rerank | 30 % (25 %) / 75 % / 55 % / 43 % | 30 % (23 %) / 81 % / 62 % / 50 % |
| L3 + registry, router, templates | 20 % (20 %) / 90 % / 75 % / 100 % | 9 % (7 %) / 96 % / 84 % / 96 % |
| L4 + verifier (full) | **0 % (0 %) / 95 % / 80 % / 100 %** | **3 % (1 %) / 99 % / 87 % / 94 %** |

### 3.3 Dev eval on the current engine (`docs/prompt_changelog.json`)

17/20 fully correct, 18/20 right outcome, 0 must-not-say (unchanged through every change today: speed fixes, template
dedupe, router "screwdriver" fix).

### 3.4 Judge

Apertus-70B at temperature 0, v3 = v2 (correct, verified extra facts do not lower the score; web shop / SAP pointer
allowed) + a code-side language rule (an answer in another language gets at most 1/2). Agreement with 10 hand checks:
v1 2/10, v2 5/10, **v3 6/10**: differences of 1–2 questions are noise; hallucination and right outcome are mostly
counted by code and are the robust metrics.

### 3.5 Speed work today (`outputs/benchmark_speed_fix.md`, `outputs/concise_ab.md`)

| Change | Effect |
|---|---|
| Ask-backs from a 4-language template | 8 clarify questions: 46 s of LLM time -> 0 |
| Lookup routing (range questions, membrane-named items) | DBQ lookups via LLM 8 -> 0; 152 s -> 1.2 s |
| Together (DBQ, L4 alone) | LLM calls 26 -> 11; total 401 s -> 258 s |
| Concise-answer prompt | **rejected**: fully correct 14 -> 10 / 20, must-not 3 -> 5, no token saving |
| Team memory | repeat questions 0.04–0.05 s vs 2–16 s; test: 3 repeats saved 19.5 s, 6 LLM calls, ~11,800 tokens |
| Memory store off the reply path | 0.1 s -> 4 ms |

Where an open question's time goes now (cache off): routing + registry < 0.03 s, retrieval 2.4–4.3 s, **Apertus 70B
13–14 s (~400 tokens at ~30 tok/s, gateway speed)**, verifier 0.02 s. The 70B is the floor; no further engine change
before the freeze.

### 3.6 UI smoke test (headless Chrome, fake microphone, last run 08:45): 24/24 checks

Dictation feedback (orb, glow, waveform), no-speech handling, memory answer, zone B clip + explorer slider, install
card, glasses photo + "it" question (simulated), recent turns, listen, memory graph, all six tabs; chat persistence
across tabs and reload checked separately.

---

## 4. Plan of action (deadline: submit 14:30, target 14:00; pitch 15:00)

| When | What | Who |
|---|---|---|
| now – 09:30 | Glasses test on hardware: 📷 with a real SFS label, ask by space, answer in the glasses; try one touchpad tap (I read the phone log) | Adarsh + Claude |
| **09:30** | Engine freeze. **Final test run only when Adarsh says "run test"**: `uv run python -m helix_ai.eval.run_eval --split test` (2nd and last allowed) | Claude |
| after the run | Add the test column: `uv run --with llama-index-core --with matplotlib python -m helix_ai.eval.benchmark_final --report` | Claude |
| when the secret file arrives | `uv run python -m helix_ai.eval.batch --in X.xlsx --out outputs/answers_tiktik.xlsx --concurrency 3` (~1.5–3 min / 50 questions; gateway down: `HELIX_OFFLINE=1`) | Claude |
| 09:30 – 11:30 | Field polish only (no engine changes): supervisor offer for "not documented" answers (spec item, not built yet); verify touchpad tap; Swiss German check by a native speaker | team |
| **11:30** | Field freeze. Record the demo + backup video (glasses POV + screen): photo -> confirmed product -> question -> answer in the glasses -> source page -> memory repeat -> memory graph | Adarsh |
| ~13:00 | Report final pass: test numbers, today's speed results and the team memory, demo video link; PDF ≤ 6 pages (`uv run --with markdown python docs/make_report_pdf.py`) | Claude |
| 13:30 – 14:00 | Submit | Adarsh |

### Demo script (≈ 90 s)

1. Chat open, name set. Press **📷 glasses photo** while looking at a BS-6,1×300 label -> photo + "BS-6,1×300 · 2156413".
2. Hold space: "Can I use it on concrete?" -> "No, not intended… documented alternatives", spoken in the glasses.
3. Zone B: "Which TIA and sleeve do I need here?" -> selection, HyperFrames clip, drag the build-up slider.
4. "What screwdriver speed do I use in timber?" (second person) -> **from team memory, 0.05 s**; open ◎ memory graph.
5. Click a source chip -> original page. Close: "every number is checked against the SFS documents".

### Known limits to say honestly

dev n = 20 (wide intervals); judge agrees with hand checks 6/10; RAG baseline's right outcome is judge-decided; L5 Reflex
not wired; benchmark table predates today's speed fixes; touchpad tap untested; Swiss German speech untested by a native
speaker; ElevenLabs sends audio off the device (sovereign profile = local Whisper + no TTS).
