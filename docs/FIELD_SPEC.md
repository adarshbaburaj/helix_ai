# Helix Field Mode — Build Spec (Ray-Ban Meta Gen 2 + ElevenLabs voice + dashboard)

**Final version:** Sat 5 Dec 2026, 07:15 CET (checked against main at 78d30ff) · **Team:** tiktik · **Repo:** `/Users/adarshbaburaj/boltit` (main)
**Goal:** one working, demo-proof field setup: glasses on, app on, tap for a photo anytime, ask by voice (English first, then German / Swiss German), hear a cited answer, and see the full answer with visualisation and clickable sources on the dashboard.

> This file is `docs/FIELD_SPEC.md` on main. Section 12 has the copy-paste prompts per session. Section 11 is the test checklist for Adarsh.
> Facts in §1 were checked against the code at 07:15; anything marked **(new)** does not exist yet.
> **Build plan for today: `docs/FIELD_FASTEST_PATH.md`** (the shortest route to the demo; it says what from this spec is cut).

---

## 0. Ground rules (read first)

1. **Nothing hard-coded.** Every fact in every answer, spoken or shown, comes from the existing Helix engine: registry → templates → retrieval → Apertus → verifier. The field layer only *carries* questions in and answers out. Allowed configuration (not answers): the demo project file (§5), language labels, policy wording for refusals and escalation, voice IDs.
2. **The scored engine is frozen at 09:30.** This spec is interface work: voice, glasses, UI, telemetry, escalation inbox. If any item needs an engine change (§8 claim spans), it goes through Session 1 **before 09:30** with the dev eval gate (fully correct ≥ 16/20, right outcome ≥ 19/20, must-not-say 0; revert if not). After 09:30: no engine changes, interface only. The §7 outcome needs no engine change (see §7).
3. **Field feature freeze: 11:30.** Then record the demo and the backup video. Submit by 14:00.
4. **Ownership** (to avoid file collisions):
   - **Session 1 (engine):** `engine/`, `registry/`, `index/`, claim→quote spans, `/api/doc`.
   - **Session 2 (eval + report):** `eval/` (incl. `voice_bench.py` scoring if the glasses session asks), `outputs/benchmark*`, `technical_report.md`, the 09:30 test run.
   - **Glasses session ("Field backend + Android"):** `src/android-bridge/`, `src/helix_ai/field/`, `src/helix_ai/voice/`, `src/helix_ai/api/field.py` (the `/api/field/*` endpoints) and the `/api/ask_multimodal` alias in `api/main.py` (only that function).
   - **UI session (session 3, after the deck):** `src/web/` (dashboard + phone page), with no backend logic.
   - Everyone: explicit `git add <paths>`, push after every commit, never commit `data/`, `.env`, `local.properties`, audio or photos.
5. **Honesty in the demo:** say "phone" if the glasses path fails; never claim Swiss German unless a native speaker checked it; the demo project is labelled fictional.

---

## 1. What exists today (don't rebuild)

| Piece | Where | State |
|---|---|---|
| Engine `ask()` with templates, 70B/8B, verifier, fallback chain, viz_spec, evidence record. Returns `outcome` (answer / no_answer / clarify), `confidence` (high / medium / low), `verify.deferred`, `citations` [{doc_id, doc_title, page, quote}], `claims` [{text, evidence_id, quote}] | `src/helix_ai/engine/` | ✅ scored, frozen at 09:30. This morning: clarify ask-backs and range / membrane-named lookups now answered by templates (1a31b7f, a27ed02) |
| Field Copilot backend: `/api/field/project`, `/zone`, `/greeting`, `/capture`, `/turn` (photo + audio → answer + voice), `/voice/{tid}`, `/latency`, `/assembly`, `/media/{name}`, `/reset`. RapidOCR + registry confirmation ("Meinten Sie …?"), roof-zone context, references ("this / the previous screw"), project memory, fictional project "Basel Roof A" | routes `src/helix_ai/api/field.py`; logic `src/helix_ai/field/` (`copilot.py`, `ocr.py`, `refs.py`, `memory.py`, `stt_local.py`, `serve.py`) | ✅ works via the phone page |
| `/api/ask_multimodal`, live session WS `/ws/session` (glasses → dashboard) | `src/helix_ai/api/main.py` | ✅; `/api/ask_multimodal` still has its own logic (→ §2) |
| Source page image + text: `/api/page/{doc_id}/{page}.png`, `/api/source/{doc_id}/{page}` | `src/helix_ai/api/main.py` | ✅; original PDF endpoint **(new)** (§8) |
| Phone page `field.html` (HTTPS on :8443 via `python -m helix_ai.field.serve`) | `src/web/` | ✅ |
| Android glasses app (Meta DAT sample + Helix additions): hold-to-ask, photo button, live preview frames → `/api/glasses/frame`, answer card, replay | **not on main.** Uncommitted in the worktree `/Users/adarshbaburaj/helix-glasses` (branch `glasses`, at 2dfbd9e, far behind main), together with uncommitted edits to `api/main.py` (the `/api/glasses/frame` endpoint) and `web/src/App.tsx` | ⚠️ camera works; end-to-end with glasses **not yet tested**; must reach main first (§12.1 step 0) |
| Dashboard tabs: Ask, Field (`#field`), Glasses session (live frame), Evaluation (now incl. the final benchmark), Knowledge Auditor, evidence record, offline toggle | `src/web/src/App.tsx`, `components/Panels.tsx` | ✅ |
| Voice: STT = Apertus audio input, then faster-whisper "small" (`voice/stt.py`, `field/stt_local.py`); TTS = `TTS_PROVIDER` none / say / kokoro / elevenlabs with one `ELEVENLABS_VOICE_ID` (`voice/tts.py`) | `src/helix_ai/voice/`, `src/helix_ai/field/` | ✅; ElevenLabs STT and per-language voices **(new)** (§3) |

**Gap list this spec closes:** two endpoints doing the same job (`/api/ask_multimodal` vs `/api/field/turn`) → one pipeline; Whisper → ElevenLabs STT; a hands-free loop; site/building context; out-of-documentation → supervisor escalation; per-turn inference telemetry; click-to-source down to the original PDF page; UI/UX polish; a voice benchmark.

---

## 2. Target architecture (one pipeline)

```
 Ray-Ban Meta Gen 2 ── camera (DAT SDK) ──┐
   mic / speakers (Bluetooth audio)       │
                                          ▼
 Android app "Helix Field" (S24) ── HTTPS/WSS over the S24 hotspot ──► Mac backend (FastAPI)
   • conversation state machine (§4)                                     /api/field/session (WS)
   • capture photo anytime                                               /api/field/turn   (REST fallback)
   • stream mic audio → backend                                           │
   • play answer audio                                                    ▼
                                                     Field orchestrator (src/helix_ai/field/)
                                                       1 perceive photo: RapidOCR → registry match → confirm
                                                       2 speech-to-text: ElevenLabs Scribe (+ keyterms) ─► fallback Whisper
                                                       3 add site/zone context only for "which/fits/here" (§5)
                                                       4 engine.ask(question, lang, context)   ◄── unchanged, scored engine
                                                       5 voice line from the VERIFIED answer (§3.4)
                                                       6 text-to-speech: ElevenLabs ─► fallback Kokoro
                                                       7 telemetry for every step (§9)
                                                       8 broadcast the turn → dashboard (WS)
                                                                          │
 Dashboard (Mac) ◄────────────────────────────────────────────────────────┘
   Field tab: photo, transcript, answer, visualisation, sources → page viewer → original PDF page,
   timing waterfall, supervisor inbox
```

**Decision:** `/api/field/turn` (and the new WS session `/api/field/session`, **new**; not the existing dashboard WS `/ws/session`) is **the** field entry point. `/api/ask_multimodal` becomes a thin alias that calls the same orchestrator (no duplicated logic), so the Android app works whichever it calls.

---

## 3. Voice: ElevenLabs in, ElevenLabs out

### 3.1 Speech-to-text: ElevenLabs Scribe
- **Hands-free mode → realtime model** (`scribe_v2_realtime`, or the newer realtime model if listed): WebSocket streaming, ~150 ms latency, built-in voice-activity detection (VAD) to detect the end of the question, partial transcripts for the live caption.
- **Push-to-talk / fallback → batch model** (latest Scribe batch model): send the whole clip after release.
- **Claude Code must check the current model IDs in the ElevenLabs docs** (Scribe v2 / v3 / v3 Live naming has changed recently) and put them in `.env` (`ELEVENLABS_STT_MODEL`, `ELEVENLABS_STT_REALTIME_MODEL`), not in code.
- **Keyterm prompting (product codes):** build the keyterm list **from the registry at runtime**: product codes, system names (isofast, isotak, isoweld), and the products of the current project zone. Realtime allows ~50 keyterms; batch up to ~1,000. Pick the 50 most relevant (current zone's products + top codes + systems). Keyterms cost a bit more per minute; fine for the demo.
- **Language:** use Scribe's returned `language_code` + `language_probability`.
  - `en` → EN. `de` (and `gsw` if ever returned) → DE.
  - Below 0.6 probability → fall back to the engine's text language detection.
  - Optional UI toggle "EN / DE / Auto" that sends a language hint.
  - **Swiss German:** speech is transcribed as German text (expected behaviour); the answer is Swiss Standard German (spelling `ss`, never `ß`). Only call it "Swiss German support" after a native speaker has tested it.
- **Normalisation after STT:** run the existing product-code normaliser (BS 6 1 → BS-6,1; "mal dreihundert" → ×300) before the engine sees the text.

### 3.2 Text-to-speech: ElevenLabs
- Voice IDs per language from env: `ELEVENLABS_VOICE_EN`, `ELEVENLABS_VOICE_DE` (**new**; fall back to the existing `ELEVENLABS_VOICE_ID` when unset, so today's `.env` keeps working).
- Use the multilingual model listed as current in the docs (`ELEVENLABS_TTS_MODEL` in env).
- **Streaming TTS** so playback starts before the whole clip is generated.
- Numbers spoken as words in the answer's language ("zweitausendeinhundertsechsundfünfzig …"; for material numbers read digit groups: "2-1-5-6-4-1-3").

### 3.3 Fallbacks (keep the existing code)
- STT: ElevenLabs fails or times out (> 4 s) → local Whisper "small" with the same code hints.
- TTS: ElevenLabs fails → Kokoro (local) → text only.
- Offline toggle (`HELIX_OFFLINE=1`) → Whisper + Kokoro automatically.
- **Sovereignty note for the report:** with ElevenLabs, audio leaves the device to ElevenLabs. The sovereign profile uses Whisper + Kokoro locally. The answers themselves are always Apertus on CSCS.

### 3.4 The voice line (what the glasses say)
- Built **from the verified answer**, never generated freshly:
  1. take the engine's answer text;
  2. keep the first 1–2 sentences that contain the key fact(s) (the claims already checked by the verifier);
  3. if the answer is long, `apertus-v1-5-8b` may shorten it, **but** the shortened text must pass the same number/code check against the verified answer (no new numbers). If the check fails → use step 2's sentences;
  4. end with "Details and sources are on the screen" / "Details und Quellen auf dem Bildschirm".
- Ask-backs and refusals are spoken in full (they're short).

---

## 4. Hands-free conversation loop (the state machine)

```
            ┌──────────────── tap (glasses capture / app button / BT remote) ─────────────┐
            ▼                                                                               │
   IDLE ──► CAPTURE photo ──► PERCEIVE (OCR + registry) ──► SPEAK confirmation ──► LISTEN ──┤
   ▲            (anytime)        "I see BS-6,1×300 (2156413)."                     (VAD)    │
   │                             or "Is this 2156413?"  or nothing found                     │
   │                                                                                        ▼
   └─── follow-up window ends (10 s silence) ◄── SPEAK answer ◄── THINK (engine.ask) ◄── question
                                   │                                                 ▲
                                   └── user speaks again within 10 s ─────────────────┘ (follow-up)
```

- **Start:** user puts on the glasses, opens the app, taps **Start hands-free**. The app opens the camera session (DAT) and the WS session to the Mac, and says the cached greeting ("Helix ready. Tap to show me a part, or just ask.").
- **Photo anytime:** a tap triggers CAPTURE. Trigger sources, in order of preference:
  1. the glasses' own capture gesture, **if** the DAT SDK exposes it to third-party apps (check the SDK docs/sample; don't assume);
  2. the app's big button (works with the phone in the hand or on a lanyard);
  3. a Bluetooth media remote / volume key mapped in the app.
- **Listening:** after the confirmation, the app streams mic audio (glasses mic over Bluetooth) to the backend, which streams it to Scribe realtime; VAD ends the turn. Live partial transcript shows on the phone and dashboard.
- **Voice-only question:** the user can also just speak without a photo (no tap needed while in the follow-up window; outside it, a tap or the wake phrase "Helix" if you implement keyword spotting; the wake phrase is optional).
- **Follow-ups:** "this screw / the previous one / here" resolve only to **confirmed** products (existing logic). Unconfirmed → the engine asks back.
- **Barge-in (optional):** if the user speaks while the answer is playing, stop playback and listen.
- **Audio routing:** answers play as media audio; the glasses must be the phone's Bluetooth output (Android media output picker). The app shows the current output device.
- **Timeouts:** STT 6 s, engine follows its own fallback chain, TTS 4 s. Any failure → speak/print a short error and return to IDLE, never hang.

---

## 5. Site / building context ("a limit around the building")

**Purpose:** answers like "which fastener here?" need substrate, membrane and build-up. On site, Helix knows them from the project, so the worker doesn't have to say them every time.

- **Project file (configuration, not answers):** `data/projects/basel_roof_a.json` (gitignored; a sanitised example `docs/examples/project_example.json` may be committed). Labelled **fictional**.
  ```json
  {
    "id": "basel-roof-a", "name": "Basel Roof A (fictional demo)",
    "geofence": {"type": "Polygon", "coordinates": [[[lon,lat], ...]]},
    "zones": [
      {"id": "A", "substrate": "steel_deck", "membrane": "PVC 1.5 mm", "buildup_mm": 150, "insulation": "PIR"},
      {"id": "B", "substrate": "concrete",   "membrane": "TPO 1.8 mm", "buildup_mm": 250, "insulation": "mineral wool"},
      {"id": "C", "substrate": "timber",     "membrane": "EPDM",       "buildup_mm": 120, "insulation": "EPS"}
    ],
    "supervisor": {"name": "Site supervisor (demo)", "channel": "dashboard"}
  }
  ```
- **Choosing the project:** the phone's GPS position inside the geofence → that project is selected automatically; outside any geofence → "Which project are you on?" (pick list). For the indoor demo: a "Simulate on site" switch.
- **Choosing the zone:** tap on the roof schematic, or say "I'm in zone B" / "Ich bin in Zone B" (parsed by the router as a context command, not a question).
- **Use of context (existing rule, keep it):** zone data fills **missing** slots only for "which / does it fit / here" questions. Plain lookups are not changed. Every answer that used zone context says so ("for zone B: concrete, 250 mm build-up") and shows it in the evidence record.
- **Outside the geofence:** context is off; questions are answered generally, with ask-backs for missing details.

---

## 6. Answers with visualisation (any question)

- The engine already returns `viz_spec` + `viz_data` chosen **by code from the intent and registry results**: product_table, comparison, compat_matrix, selection (with the official SFS render, "schematic, not to scale"), range_chart, checklist, not_documented, predrill_table. **No model draws or invents values**; React renders them with bundled open-source libraries (Recharts / SVG). That's what "works with the open-source models" means here: the visuals need no generative model at all.
- **Open (LLM) answers** get the **evidence view**: claims list, each claim linked to its quote on the source page (§8), plus any registry table that matches products named in the answer.
- **Phone:** a compact card (answer, 1 key visual, sources as chips). **Dashboard:** the full panel.
- **Sample questions drawer:** the dashboard lists the SFS practice questions and DBQ items **read from the files at runtime** (`practice_set/*.jsonl`, `dbq`), never hard-coded. Click → asks. A "Speak it" button plays the question through ElevenLabs TTS for the demo.
- **Acceptance:** every practice question renders a sensible panel or the evidence view; none shows an empty panel.

---

## 7. Out-of-documentation → "Shall I ping your supervisor?"

- **Trigger:** the engine's outcome is `no_answer` (not documented / out of scope / not tested), or confidence is low after the fallback chain.
- **Response** (policy wording per language, facts still from the engine): first the engine's own explanation ("This isn't covered in the SFS documentation. What is documented: …"), then the offer: EN "Shall I ping your supervisor?" / DE "Soll ich Ihre Vorgesetzte oder Ihren Vorgesetzten informieren?" (or the supervisor's name from the project file).
- **Yes** (voice "yes/ja", or tap) → create an **escalation** (`POST /api/escalations`):
  `{question, transcript, language, photo_id, project, zone, engine_outcome, what was searched (top documents checked), timestamp}` → stored in `data/escalations.jsonl` (gitignored).
- **Supervisor inbox** (dashboard tab): open escalations; the supervisor types an answer → `POST /api/escalations/{id}/reply` → pushed to the phone/glasses and spoken. Label replies "from supervisor, not from SFS documents".
- **Optional channel:** a webhook URL in env (`ESCALATION_WEBHOOK_URL`, e.g. Slack/Teams/email relay). Off by default; the demo uses the dashboard inbox.
- **No:** "Okay. Ask me something else." → IDLE.
- **Engine part: none needed.** `ask()` already returns `outcome` (`no_answer` for not documented / out of scope / not tested) and `confidence` (`low` after the fallback chain or a failed verification); a deferred answer has `verify.deferred = true`. The field layer reads these fields. Policy answers that *are* documented (price → web shop / sales, EAN → web shop / SAP) also come back as `no_answer`: do **not** offer the supervisor for routes starting with `policy:` (`route.intent`), see test 6.

---

## 8. "Where is this answer from?" — click-to-source

1. Every answer has **citation chips**. Click → the **page viewer** shows the rendered page with the supporting text **highlighted** (bbox from the parser; existing).
2. **Claim-level mapping:** each sentence of the answer is linked to the exact quote/value it rests on (the verifier already finds these: it checks numbers/codes/quotes against evidence). Today `claims` carry `{text, evidence_id, quote}` and the doc/page sit on `citations` and in `trace.facts` / `trace.evidence` (by evidence id). Add `doc_id, page, bbox` to each kept claim by resolving its `evidence_id` there; hovering a sentence highlights its quote. (Session 1, before 09:30; it only adds fields to the output, but it touches `engine/`, so gate it with the dev eval.)
3. **Open the original (new):** `GET /api/doc/{doc_id}.pdf` (Session 1) serves the local PDF from `data/raw` (never committed; doc_id must be in the document inventory, no paths from the client); a button "Open original PDF at page N" opens it in a bundled pdf.js viewer at `#page=N` with the search term pre-filled. Until it exists, the viewer shows `/api/page/{doc_id}/{page}.png`.
4. **Evidence record** (exists): document, version, page, supporting text, checks passed/failed/not assessed, model, path, latency. Add "zone context used: yes/no".
5. Spoken answers end with "Sources are on the screen", and the dashboard auto-opens the first source.

This is "better than plain RAG" because the source isn't just "a chunk we retrieved". It's the exact quote each claim was **verified** against, plus registry rows with their own page provenance.

---

## 9. Inference telemetry: a benchmark on every turn

- **Per turn, record:** capture → upload, OCR, registry match, STT (provider, model, ms, language, probability), router decision + path (template / 70B / 8B / fallback / deferred), retrieval ms, each LLM call (model, tokens in/out, ms), verifier ms + result, TTS (provider, ms to first audio), total "speech end → first audio" time.
- **Store:** `data/telemetry/turns.jsonl` (gitignored). Expose `GET /api/telemetry/session` and `/api/telemetry/summary`.
- **Dashboard:** a timing **waterfall** under each answer; a session panel with p50/p95 per stage, % answered without an LLM, STT language accuracy, number of fallbacks. Export CSV.
- **Voice benchmark (offline script, `src/helix_ai/eval/voice_bench.py`):** take the dev questions (EN; DE where available), synthesise them with ElevenLabs TTS (two voices), run them through **the full field pipeline** (STT → engine → TTS), and report:
  product-code accuracy after STT (exact match of the codes/numbers in the question), language detection accuracy, right outcome vs the text-only run, and latency per stage. Compare ElevenLabs STT vs Whisper on the same audio. This is the honest answer to "is ElevenLabs better than Whisper?". Pitch only what it shows.

---

## 10. UI/UX polish (dashboard + phone)

**Principles:** one primary action per screen; status always visible; nothing silent; large touch targets on the phone (≥ 56 px); works in bright light (high contrast); Helix branding, no SFS logo.

**Phone app / page (field):**
- Top status bar: glasses ● connected, mic ●, language (EN/DE/Auto), project + zone, online/offline, audio output device.
- One big button: **Tap = photo + listen**. Hold = push-to-talk (fallback).
- Live caption while listening; "thinking…" with the stage name (Reading label → Listening → Checking documents → Speaking).
- Answer card: answer (max ~5 lines), 1 key visual, source chips, confidence, "Ask supervisor" when offered, replay voice.
- Error states with one clear action ("Glasses disconnected: Reconnect").

**Dashboard:**
- Left: session timeline (each turn as a card: photo thumbnail, transcript, answer, path badge Template/70B/8B/Deferred, total time).
- Centre: the selected turn: answer with claim hover, visualisation panel, evidence record.
- Right: source viewer (page with highlight, "Open original PDF").
- Top tabs: Field · Ask · Sample questions · Evaluation · Knowledge Auditor · Supervisor inbox · Telemetry.
- Header: project/zone switcher, offline toggle, connection status of glasses and gateway.
- Loading skeletons, empty states with guidance ("Tap on the glasses or ask a sample question"), keyboard shortcuts for the demo (1–9 = sample questions).
- Accessibility: readable font sizes, colour + icon (not colour alone), dark mode.

---

## 11. Test checklist for Adarsh (in this order)

**Setup (once):**
1. S24 hotspot on; Mac joined; note the Mac's IP; allow Python through the macOS firewall.
2. Glasses paired **through the Meta AI app only** (not Android Bluetooth settings), developer mode on; glasses selected as the phone's media output.
3. `.env`: `ELEVENLABS_API_KEY`, `ELEVENLABS_*` models/voices, `TTS_PROVIDER=elevenlabs`, `STT_PROVIDER=elevenlabs` (**new** variable; the glasses session adds it to `.env.example`). Never commit `.env`.
4. Backend running; dashboard open on the Mac; app settings → server = Mac IP → "Test connection" ✓.

**Tests:**
| # | Do | Expect |
|---|---|---|
| 1 | Start hands-free | greeting through the glasses within ~1 s |
| 2 | Tap while looking at a label for BS-6,1×300 | "I see BS-6,1×300, 2156413", photo on the dashboard |
| 3 | Ask (EN) "What speed do I use in timber?" | spoken answer + range chart + source chip; dashboard waterfall |
| 4 | Ask (EN) "Can I use it on concrete?" | "not intended for concrete" + alternatives, cited |
| 5 | Zone B selected; "Which TIA and sleeve do I need here?" | answer says "for zone B…", selection visual with SFS render |
| 6 | "How much does a box cost?" | price refusal + where to look (web shop / sales). No supervisor offer: SFS's documents tell us where prices live, so this is a documented answer |
| 7 | "Can I use this on a glass roof?" (not documented) | "not covered … shall I ping your supervisor?" → "yes" → ticket in Supervisor inbox → type a reply → spoken on the glasses |
| 8 | Same questions in German (then Swiss German) | language detected DE, answer in Swiss Standard German |
| 9 | Click a source chip → "Open original PDF" | the PDF opens at the right page with the highlight |
| 10 | Offline toggle on, ask a lookup | still answered (template); open question → "deferred" |
| 11 | Pull the network for 10 s mid-session | app shows the error, recovers, no hang |
| 12 | Telemetry tab | p50/p95 per stage, path counts |

Record a **backup video** of tests 2–7 from the glasses POV + screen recording as soon as they pass.

---

## 12. Copy-paste prompts

### 12.1 Glasses session ("Field backend + Android"), now → 11:30
```
Read docs/FIELD_SPEC.md on main — sections 0–5, 7, 9, 11.
You own src/android-bridge/, src/helix_ai/field/, src/helix_ai/voice/, src/helix_ai/api/field.py
(/api/field/*) and the /api/ask_multimodal function in api/main.py. Do not change engine answer logic.
Commit explicit paths, push to main after each step.

0. Bring the Android app to main. It is uncommitted in /Users/adarshbaburaj/helix-glasses (branch
   glasses at 2dfbd9e, far behind main). Do NOT merge that branch into main. Copy src/android-bridge/
   into the main checkout and port the uncommitted /api/glasses/frame endpoint (helix-glasses
   src/helix_ai/api/main.py) and its App.tsx change by hand. Before committing, make sure
   local.properties, build/, .gradle/, *.apk, keystores and any keys are gitignored, and keep the
   Meta DAT sample's LICENSE / NOTICE. Then work only in the main checkout.

1. One pipeline: make /api/ask_multimodal a thin alias of the field orchestrator; the Android app
   calls /api/field/turn (REST) and a new WS /api/field/session for the hands-free loop.
2. ElevenLabs STT: realtime (VAD, partial transcripts) for hands-free, batch for push-to-talk.
   Look up the current Scribe model IDs in the ElevenLabs docs and put them in .env/.env.example.
   Keyterms built at runtime from the registry (current zone's products + top codes + system
   names; ≤50 realtime, more for batch). Language from language_code/probability (en→EN, de/gsw→DE,
   <0.6 → engine text detection). Normalise codes after STT. Fallback Whisper on error/timeout.
3. ElevenLabs TTS: streaming, voice per language from env, numbers spoken as words / digit groups.
   Voice line built from the VERIFIED answer as in spec §3.4 (8B shortening only if it passes the
   number/code check). Fallback Kokoro.
4. Android: hands-free state machine (§4): Start hands-free → greeting; tap (DAT capture gesture if the
   SDK exposes it — check, don't assume; else app button or BT/volume key) = photo + listen; stream mic
   audio over the WS; VAD end; play streamed answer; 10 s follow-up window; barge-in optional.
   Show glasses/mic/language/project/zone/output-device status. Timeouts never hang.
5. Site context (§5): load data/projects/*.json; geofence by phone GPS with a "Simulate on site" switch;
   zone pick by tap or voice ("I'm in zone B"); context only fills missing slots for which/fits/here;
   answers say when zone context was used.
6. Escalation (§7): when the engine outcome is no_answer or low confidence after fallbacks, add the
   supervisor offer; yes → POST /api/escalations (data/escalations.jsonl), reply endpoint, push reply
   to phone/glasses as voice, labelled "from supervisor". Optional ESCALATION_WEBHOOK_URL (off).
7. Telemetry (§9): per-turn stage timings + LLM calls/tokens + STT/TTS provider and ms into
   data/telemetry/turns.jsonl; GET /api/telemetry/session and /summary.
8. voice_bench.py (§9): dev questions synthesised with ElevenLabs TTS (2 voices, EN; DE where
   available) → full field pipeline; compare ElevenLabs STT vs Whisper on the same audio: code
   accuracy, language accuracy, right outcome vs text-only, latency per stage → outputs/voice_bench.md.
Run the §11 checklist items you can run without me; tell me exactly what to test on the glasses.
```

### 12.2 Session 1 (engine), before 09:30, gated
```
Two small interface changes for the field layer. Gate the engine one with the dev eval (fully correct
>= 16/20, right outcome >= 19/20, must-not-say 0; revert if not). ask() already returns outcome and
confidence: no change needed for that.
1. Claim-level sources: add doc_id, page, bbox to each kept claim by resolving its evidence_id in
   trace.facts / trace.evidence (templates included, from registry provenance). Add fields only;
   answer text must not change (check: dev answers identical before/after).
2. Serve original PDFs locally for the viewer: GET /api/doc/{doc_id}.pdf from data/raw (never commit),
   doc_id must exist in the document inventory; no client-supplied paths.
Push. Then stop engine changes at 09:30 (freeze + final test run).
```

### 12.3 UI session (session 3, after the deck draft), now → 11:30
```
Read docs/FIELD_SPEC.md sections 6, 8, 10. You own src/web/ only (dashboard + phone field page); use
existing endpoints (/api/ask, /api/field/*, /api/telemetry/*, /api/escalations, /api/page, /api/doc).
1. Layout per §10: session timeline | selected turn (answer with claim hover, viz panel, evidence record)
   | source viewer with highlight + "Open original PDF at page N" (bundled pdf.js, no CDN).
2. Tabs: Field, Ask, Sample questions (read practice_set + dbq at runtime, click to ask, "Speak it"),
   Evaluation, Knowledge Auditor, Supervisor inbox (list + reply), Telemetry (waterfall per turn,
   p50/p95 per stage, path counts, CSV export).
3. Phone field page per §10: status bar, one big button (tap = photo + listen, hold = push-to-talk),
   live caption, stage indicator, compact answer card, supervisor offer, replay.
4. Polish: loading skeletons, empty states, error states with one action, ≥56 px touch targets,
   high contrast + dark mode, keyboard shortcuts 1–9 for sample questions, Helix branding (no SFS logo).
5. Check: every practice question shows a panel or the evidence view; npm run build passes with no CDN.
Commit explicit paths, push.
```

---

## 13. Timeline

| Time | Glasses session | Session 1 | UI session | Adarsh |
|---|---|---|---|---|
| 07:15–08:30 | step 0 (Android app to main), steps 1–3 (one pipeline, ElevenLabs STT/TTS) | §12.2 items 1–2 | layout + tabs | test 1–4 on glasses as soon as step 3 lands |
| 08:30–09:30 | steps 4–5 (hands-free loop, site context) | **09:30 engine freeze, tag v1.0**; final test run by Session 2 when Adarsh says "run test" | phone page | tests 5, 8 |
| 09:30–11:00 | steps 6–8 (escalation, telemetry, voice bench) | merges only | inbox, telemetry, polish | tests 6–7, 9–12 |
| 11:00–11:30 | bug fixes only | | bug fixes only | full run-through |
| **11:30** | **field freeze** | | | record demo + backup video |
| 12:00–13:30 | | report/deck numbers (incl. voice bench) | | deck, video edit |
| **13:30–14:00** | | | | **submit** |

**Cut order if late:** wake phrase → barge-in → webhook → voice benchmark's DE part → geofence (keep manual project/zone) → hands-free loop (keep push-to-talk). **Never cut:** one pipeline, ElevenLabs STT with Whisper fallback, click-to-source, "not documented → supervisor" offer, telemetry waterfall.

---

## 14. Demo script (field part, ~90 s of the 7-min pitch)
1. Glasses on, "Start hands-free" → greeting in the ear.
2. Look at a BS-6,1 label, tap → "I see BS-6,1×300, 2156413." (Show the dashboard photo + match.)
3. "What speed do I use in timber?" → spoken answer; dashboard: range chart, click the source → original PDF page highlighted; waterfall shows where the time went.
4. Zone B: "Which TIA and sleeve do I need here?" → selection visual with the official SFS render.
5. "Can I use this on a glass roof?" → "not in the documentation — shall I ping your supervisor?" → "yes" → the ticket appears in the inbox; type a reply → spoken in the ear.
6. Switch to German for one question.
Close: "Everything it said is checked against the SFS documents, and you can click to the exact page."
