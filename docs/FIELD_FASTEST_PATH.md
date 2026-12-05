# Helix Field: fastest path to the demo (final plan, Sat 5 Dec, 07:30)

The full wish list is `docs/FIELD_SPEC.md`. This is the **build plan**: the shortest route from what already runs to the
§14 demo by the **11:30 field freeze**. Rule of thumb: extend `/api/field/turn` and `field.html`, which work today;
build nothing that duplicates them.

## What already runs (no work)

`POST /api/field/turn` (`api/field.py` → `field/copilot.py`) already does, in one call:
photo → RapidOCR → registry match / "Meinten Sie …?" → speech-to-text (faster-whisper, Apertus audio fallback) →
EN/DE language → "this / the previous screw" references → zone context for which/fits/here → `engine.ask()` →
spoken line from the verified answer → TTS in the background (ElevenLabs when `TTS_PROVIDER=elevenlabs`) →
per-step `timings` → broadcast to the dashboard. `field.html` (phone, HTTPS :8443) has photo, hold-to-talk,
greeting, zone picker and replay. The dashboard `#field` view shows the turn live.

## Decision: two tracks, decided by one 10-minute test

| | Track A (default, safe) | Track B (stretch) |
|---|---|---|
| Camera | phone camera in `field.html` | glasses camera via the Android app (DAT SDK) |
| Mic / speaker | glasses as the phone's Bluetooth headset | same |
| Work | none beyond §Build | Android app to main + end-to-end test (not tested yet) |

**Adarsh, first (10 min):** start `uv run python -m helix_ai.field.serve`, open `https://<Mac-IP>:8443/field.html`
on the S24, glasses paired via the Meta AI app and selected as audio output. Hold-to-talk and check two things:
(1) is the answer heard in the glasses? (2) does the phone record from the glasses mic? If the browser
uses the phone mic instead, that is acceptable for the demo; say "phone mic" honestly.
Track B starts only if Track A is done and passes the test, and it must be dropped at 10:30 if it isn't working end to end.

## Build (in this order; stop at 11:30 whatever is done)

| # | What | Who | Where | Size |
|---|---|---|---|---|
| 1 | **ElevenLabs STT (batch)** as the first STT provider when `STT_PROVIDER=elevenlabs`: one function `transcribe(audio, lang_hint, keyterms)`; model ID from `ELEVENLABS_STT_MODEL` (look up the current Scribe batch ID in the ElevenLabs docs); keyterms from the registry at runtime (system names + product codes, capped); language from `language_code` / probability (< 0.6 → existing text detection); existing code normaliser after STT; timeout 4 s → existing faster-whisper path. Log provider + ms in `timings`. | glasses session | `voice/stt.py` or `field/stt_local.py`, `copilot.turn` | small |
| 2 | **Per-language voices**: `ELEVENLABS_VOICE_EN` / `_DE`, falling back to `ELEVENLABS_VOICE_ID`. Add all new vars to `.env.example` (empty). | glasses session | `voice/tts.py`, `.env.example` | tiny |
| 3 | **Supervisor offer**: in `copilot.turn`, when `result.outcome == "no_answer"` and `route.intent` does not start with `policy:` (price / EAN answers are documented), append the offer to the spoken line ("Shall I ping your supervisor?" / "Soll ich Ihre Vorgesetzte oder Ihren Vorgesetzten informieren?") and return `offer_supervisor: true`. `POST /api/field/escalations` (question, transcript, lang, capture_id, zone, outcome, top sources) → `data/escalations.jsonl`; `GET /api/field/escalations`; `POST /api/field/escalations/{id}/reply` → broadcast on the existing hub, spoken via TTS, labelled "from supervisor, not from SFS documents". | glasses session | `api/field.py`, `field/copilot.py` | medium |
| 4 | **Phone page**: a "Yes, ping supervisor" button when `offer_supervisor`; play supervisor replies when they arrive; show the STT provider + language. | UI session | `src/web/field.html` | small |
| 5 | **Dashboard Field tab**: supervisor inbox (list + reply box); a timing bar per turn from the existing `timings` (STT, engine, TTS, total); source chip → existing page image `/api/page/{doc}/{page}.png` with the quote. | UI session | `src/web/src/` | medium |
| 6 | Track B only: Android app to main (copy `src/android-bridge/` from `/Users/adarshbaburaj/helix-glasses`, do **not** merge the branch; port `/api/glasses/frame`; gitignore `local.properties`, `build/`, `.gradle/`, `*.apk`, keystores); point it at `/api/field/turn`. | glasses session | `src/android-bridge/` | medium, risky |

No engine change is needed for any of this: `ask()` already returns `outcome`, `confidence`, `route.intent`,
`citations` (doc, page, quote) and `timings`. **Session 1 is not on the critical path.**

## Cut (not built today; say "planned" if asked)

Realtime STT with voice-activity detection and the hands-free state machine (push-to-talk instead) · new WS
`/api/field/session` (the REST turn + existing dashboard WS suffice) · geofence / GPS (manual zone picker exists) ·
`/api/ask_multimodal` alias refactor · original-PDF endpoint + pdf.js (page image with quote instead) · claim-level
bbox hover · separate telemetry endpoints (turn `timings` + `/api/field/latency` exist) · wake phrase, barge-in,
webhook · streaming TTS · voice benchmark (only if everything above is done by 11:00: 10 EN dev questions,
ElevenLabs STT vs faster-whisper, product-code accuracy + right outcome; pitch only what it shows).

## Test before the freeze (Adarsh)

1. Greeting plays in the glasses after Activate.
2. Photo of a BS-6,1×300 label → "I see BS-6,1×300, 2156413" (or the "Meinten Sie" check).
3. EN: "What speed do I use in timber?" → spoken answer, source chip opens the page.
4. Zone B: "Which TIA and sleeve do I need here?" → answer says it used zone B; selection view.
5. "How much does a box cost?" → price refusal with web shop / sales, **no** supervisor offer.
6. "Can I use this on a glass roof?" → not documented + offer → Yes → ticket in the inbox → reply → spoken.
7. One question in German → German answer (Swiss spelling, "ss").
8. Wi-Fi off for 10 s → error shown, next turn works.

Record the backup video (phone screen + glasses POV) of 2–6 as soon as they pass.

## Copy-paste prompts

**Glasses session (now → 11:30):**
```
Read docs/FIELD_FASTEST_PATH.md (build plan) and docs/FIELD_SPEC.md §3, §7 (details). Do build items 1, 2, 3
in that order, then item 6 only if Adarsh says Track B. Extend /api/field/turn and field/copilot.py; do not
add parallel endpoints and do not change engine/. Look up current ElevenLabs Scribe model IDs in their docs;
IDs and keys only in .env / .env.example. Every new call has a timeout and a fallback to the existing path.
Commit explicit paths, push to main after each item; never commit data/, .env, audio, photos.
```

**UI session (now → 11:30):**
```
Read docs/FIELD_FASTEST_PATH.md. Do build items 4 and 5 using the existing endpoints plus
/api/field/escalations* (being added by the glasses session; mock its JSON shape until it lands).
src/web/ only, no backend logic, no CDN. npm run build must pass. Commit explicit paths, push.
```
