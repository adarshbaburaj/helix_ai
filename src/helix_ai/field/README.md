# HELIX Field Copilot (demonstration layer)

Built on top of the verified HELIX engine (`engine.pipeline.ask`), which it calls without any change. Retrieval, the verifier,
the Reflex and the eval sets are untouched. **Basel Roof A is a fictional demo project**: zone A is steel / PVC / 150 mm,
zone B is concrete / TPO / 250 mm.

## Run it

```bash
uv sync --extra ml --extra field          # RapidOCR + faster-whisper (open weights, local)
uv run python -m helix_ai.field.serve     # HTTPS on :8443 for the LAN (self-signed cert in data/field/tls)
```

- **Phone** (on the same hotspot as the Mac): `https://<LAN-IP>:8443/field.html`. Accept the certificate once, then:
  Activate (plays the greeting), take a photo of the label, hold to talk.
- **Dashboard**: `https://<LAN-IP>:8443/#field`. It shows the roof schematic, the previous and current photo,
  compatibility, the assembly with the official SFS render, the full cited answer, latency and the project memory, all
  updated live over `/ws/session`.

## Pipeline

| step | how | where |
|---|---|---|
| greeting | "Hello, how can I help you?" / "Hallo, wie kann ich helfen?" are synthesised once at server start. The phone keeps them in memory and plays them on Activate, with no network call | `copilot.greeting`, `field.html` |
| photo → text | RapidOCR (PaddleOCR models on ONNX Runtime, Apache-2.0), CPU, about 0.3–0.5 s | `ocr.py` |
| identity | Only text read from the label and matched in the registry (`vision.perceive` with `label_text`). Appearance is never used. A number close to a known one triggers the engine's "Meinten Sie …?" check | `copilot.capture` |
| speech → text | faster-whisper small with a language hint and an SFS vocabulary prompt, about 1 s. The Apertus audio path is the fallback | `stt_local.py` |
| references | "this screw" / "diese Schraube" means the product on the current photo; "the previous screw" / "die vorherige Schraube" means the one before. A reference that can't be resolved stays as spoken, so the engine asks back | `refs.py` |
| project context | The active zone's substrate, membrane and build-up are added only to "which / does it fit / may I use here" questions | `copilot.zone_context` |
| answer | `engine.pipeline.ask`, unchanged: refusals, uncertainty, verifier and citations all apply | |
| voice | The answer's first sentence or two without the parenthetical details, then TTS in a background thread (`/api/field/voice/{id}`). The full answer goes to the dashboard | `copilot.spoken_line` |
| memory | SQLite in `data/field/project.sqlite` holds photos (files stay in `data/field/media`), timestamps, confirmed products, zone, question, answer, evidence and latency | `memory.py` |
| video | HyperFrames templates filled only from registry data (`python -m helix_ai.field.video`). Rendering is a separate CLI step, outside the answer path | `video.py`, `video_templates/` |

Captured photos, project memory, certificates, the generated video project and SFS renders all live under `data/`,
which is gitignored and must never be committed.

## Measured (Mac M1 Pro, 2026-12-05 ~04:48)

The measurements come from a scripted run: synthetic label photos, real spoken audio recorded with macOS `say`, and the
same HTTP calls the phone makes.

| interaction | path | speech end → answer | speech end → audio ready |
|---|---|---|---|
| EN "What is the material number of this screw?" (photo BS-6,1×300) → 2156413 | template | 0.98 s | 1.70 s |
| DE zone B "Welche TIA und welche Tülle brauche ich hier?" → TIA-T25-6,3×90 + RP50n/RP75n 210 mm | template | 0.97 s | 2.67 s |
| EN "Can I use the previous screw in this zone?" → BS-6,1 not intended on concrete | Apertus 8B | 6.1 s | 6.8 s |

Capture → greeting: the greeting is already in the phone's memory, so the delay is audio start-up only. The phone page
reports the real value to `/api/field/latency` (metric `capture_to_greeting`), and the dashboard shows it.

## Glasses (Ray-Ban Meta Gen 2, Android DAT SDK): not done yet

This needs steps on the phone that only the owner can do. Until then the demo uses the phone camera and microphone as
the fallback, and the demo must say so.

1. Update the Ray-Ban firmware and the Meta AI app on the S24, then pair the glasses.
2. Meta AI app → Settings → App Info → tap the version 5 times → Developer Mode on.
3. Install `adb` (Android platform tools) and create a GitHub token with `read:packages` for the SDK packages.
4. Build the sample app from `facebook/meta-wearables-dat-android`. For a glasses photo plus a recording, it POSTs
   multipart `image`, `audio`, `lang`, `source=glasses` to `https://<LAN-IP>:8443/api/field/turn`, then plays
   `/api/field/voice/{turn_id}`. The server side is the same endpoint the phone page uses.
