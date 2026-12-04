"""Gateway smoke test: what does the Apertus endpoint actually support?

uv run python scripts/smoke_gateway.py

Prints a table and writes outputs/gateway_capabilities.json (no secrets).
"""
from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from helix_ai import llm  # noqa: E402
from helix_ai.config import settings  # noqa: E402

rows: list[tuple[str, str, str]] = []


def record(name: str, ok: bool | None, detail: str) -> None:
    mark = "OK " if ok else ("-- " if ok is None else "FAIL")
    rows.append((name, mark, detail))
    print(f"[{mark}] {name}: {detail}", flush=True)


def label_png() -> str:
    img = Image.new("RGB", (640, 200), "white")
    d = ImageDraw.Draw(img)
    d.text((20, 40), "SFS  BS-6,1 x 300", fill="black")
    d.text((20, 90), "Mat.-Nr. 2156413   VE 500", fill="black")
    buf = io.BytesIO()
    img.resize((1280, 400)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def speech_wav() -> str | None:
    """macOS `say` → WAV (16 kHz mono). Returns base64 or None."""
    with tempfile.TemporaryDirectory() as td:
        aiff, wav = Path(td) / "q.aiff", Path(td) / "q.wav"
        try:
            subprocess.run(["say", "-v", "Anna", "-o", str(aiff), "Welche Drehzahl brauche ich für die BS sechs Komma eins in Holz?"],
                           check=True, capture_output=True)
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)],
                           check=True, capture_output=True)
        except (FileNotFoundError, subprocess.CalledProcessError):
            return None
        return base64.b64encode(wav.read_bytes()).decode()


def main() -> None:
    if not settings.llm_base_url or not settings.llm_api_key:
        print("Set LLM_BASE_URL and LLM_API_KEY in .env first (see .env.example).")
        sys.exit(1)
    print(f"Endpoint host: {settings.llm_base_url.split('/')[2]}  main={settings.llm_name}  fast={settings.llm_fast_name}\n")
    caps: dict = {"main_model": settings.llm_name, "fast_model": settings.llm_fast_name}

    # 1. models
    try:
        models = llm.list_models()
        caps["models"] = models
        record("list models", True, ", ".join(models[:12]) + (" …" if len(models) > 12 else ""))
        for m in (settings.llm_name, settings.llm_fast_name):
            if m not in models:
                record(f"model id {m}", False, "not in /models; fix LLM_NAME / LLM_FAST_NAME")
    except Exception as e:  # noqa: BLE001
        record("list models", False, repr(e)[:200])

    q = [{"role": "user", "content": "Answer in one short sentence: what is a roofing fastener used for?"}]

    # 2. latency per model (no cache)
    for label, model in (("8B", settings.llm_fast_name), ("70B", settings.llm_name)):
        try:
            t0 = time.perf_counter()
            r = llm.chat(q, model, max_tokens=60, use_cache=False)
            dt = time.perf_counter() - t0
            caps[f"latency_{label}_s"] = round(dt, 2)
            record(f"chat {label}", True, f"{dt:.2f}s, finish={r.finish_reason}, tokens={r.usage}, text={r.text[:80]!r}")
        except Exception as e:  # noqa: BLE001
            record(f"chat {label}", False, repr(e)[:300])

    # 3. structured output modes
    schema = {"type": "object", "additionalProperties": False, "required": ["intent", "products"],
              "properties": {"intent": {"type": "string", "enum": ["lookup", "compare", "policy_refusal", "clarify"]},
                             "products": {"type": "array", "items": {"type": "string"}}}}
    jq = [{"role": "system", "content": "Classify the user question."},
          {"role": "user", "content": "Welche Materialnummer hat die BS-6,1×300?"}]
    for mode, rf in (("json_schema", {"type": "json_schema", "json_schema": {"name": "route", "schema": schema, "strict": True}}),
                     ("json_object", {"type": "json_object"})):
        try:
            msgs = jq if mode == "json_schema" else [{"role": "system", "content": jq[0]["content"] + "\n" + llm._schema_instruction(schema)}, jq[1]]
            r = llm.chat(msgs, settings.llm_fast_name, response_format=rf, max_tokens=100, use_cache=False)
            parsed = llm.extract_json(r.text)
            ok = isinstance(parsed, dict) and parsed.get("intent") in schema["properties"]["intent"]["enum"]
            caps[f"supports_{mode}"] = bool(ok)
            record(f"response_format {mode}", ok, json.dumps(parsed, ensure_ascii=False)[:150])
        except Exception as e:  # noqa: BLE001
            caps[f"supports_{mode}"] = False
            record(f"response_format {mode}", False, repr(e)[:300])
    caps["recommended_json_mode"] = ("json_schema" if caps.get("supports_json_schema")
                                     else "json_object" if caps.get("supports_json_object") else "prompt")

    # 4. logprobs
    try:
        r = llm.chat(jq, settings.llm_fast_name, max_tokens=5, logprobs=True, top_logprobs=5, use_cache=False)
        has = bool(r.logprobs and (r.logprobs.get("content") if isinstance(r.logprobs, dict) else r.logprobs))
        caps["supports_logprobs"] = has
        record("logprobs", has, "returned" if has else "not returned")
    except Exception as e:  # noqa: BLE001
        caps["supports_logprobs"] = False
        record("logprobs", False, repr(e)[:200])

    # 5. thinking toggle (vLLM chat_template_kwargs)
    try:
        r = llm.chat(q, settings.llm_name, max_tokens=60, use_cache=False,
                     extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        caps["accepts_chat_template_kwargs"] = True
        record("chat_template_kwargs enable_thinking=False", True, f"{r.latency_s:.2f}s")
    except Exception as e:  # noqa: BLE001
        caps["accepts_chat_template_kwargs"] = False
        record("chat_template_kwargs enable_thinking=False", False, repr(e)[:200])

    # 6. image input
    img_msg = [{"role": "user", "content": [
        {"type": "text", "text": "Transcribe every printed code and number in this image exactly."},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{label_png()}"}}]}]
    for label, model in (("70B", settings.vision_model), ("8B", settings.llm_fast_name)):
        try:
            r = llm.chat(img_msg, model, max_tokens=80, use_cache=False, base_url=settings.vision_base_url,
                         api_key=settings.vision_api_key)
            ok = "2156413" in r.text
            caps[f"image_input_{label}"] = ok
            record(f"image input {label}", ok, r.text[:120])
        except Exception as e:  # noqa: BLE001
            caps[f"image_input_{label}"] = False
            record(f"image input {label}", False, repr(e)[:200])

    # 7. audio input
    wav = speech_wav()
    if wav is None:
        record("audio input", None, "skipped (no macOS say/afconvert)")
    else:
        audio_msg = [{"role": "user", "content": [
            {"type": "text", "text": "Transcribe this audio exactly."},
            {"type": "input_audio", "input_audio": {"data": wav, "format": "wav"}}]}]
        for label, model in (("70B", settings.llm_name), ("8B", settings.llm_fast_name)):
            try:
                r = llm.chat(audio_msg, model, max_tokens=80, use_cache=False)
                ok = "holz" in r.text.lower() or "drehzahl" in r.text.lower()
                caps[f"audio_input_{label}"] = ok
                record(f"audio input {label}", ok, r.text[:120])
            except Exception as e:  # noqa: BLE001
                caps[f"audio_input_{label}"] = False
                record(f"audio input {label}", False, repr(e)[:200])

    out = settings.outputs_dir / "gateway_capabilities.json"
    out.write_text(json.dumps(caps, indent=2, ensure_ascii=False))
    print("\n" + "=" * 100)
    for name, mark, detail in rows:
        print(f"{mark:5} {name:45} {detail[:48]}")
    print(f"\nWrote {out.relative_to(settings.outputs_dir.parent)}. Recommended LLM_JSON_MODE={caps['recommended_json_mode']}")


if __name__ == "__main__":
    main()
