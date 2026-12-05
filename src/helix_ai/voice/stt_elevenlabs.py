"""Speech → text with ElevenLabs Scribe (batch), biased towards SFS product codes.

Used first by the field turn when STT_PROVIDER=elevenlabs and ELEVENLABS_API_KEY are set; on any error or after
ELEVENLABS_STT_TIMEOUT_S the caller falls back to local faster-whisper, then Apertus audio input.
Note: with this provider the audio leaves the device to ElevenLabs; the sovereign profile is faster-whisper (local).

Model ID from ELEVENLABS_STT_MODEL (default scribe_v3, ElevenLabs' current batch model). Keyterms come from the
registry at runtime (system names + product codes), capped at 100 (above 100 ElevenLabs bills at least 20 s per request).
"""
from __future__ import annotations

import os
import time

import httpx

from ..config import settings

URL = "https://api.elevenlabs.io/v1/speech-to-text"
_KEYTERMS: list[str] | None = None


def enabled() -> bool:
    return os.environ.get("STT_PROVIDER", "").lower() == "elevenlabs" and bool(settings.elevenlabs_api_key)


def keyterms(extra: list[str] | None = None, cap: int = 100) -> list[str]:
    """System names + product codes from the registry (never hard-coded product data); extra (e.g. the products of
    the current photo / zone) first."""
    global _KEYTERMS
    if _KEYTERMS is None:
        from ..registry import tools as T
        codes = [r["code"] for r in T.q("SELECT code FROM product ORDER BY family, code") if r.get("code")]
        _KEYTERMS = ["isofast", "isotak", "isoweld", "Sarnafast"] + codes
    out = list(dict.fromkeys([*(extra or []), *_KEYTERMS]))
    return [k for k in out if 0 < len(k) <= 50 and len(k.split()) <= 5][:cap]


def transcribe(audio: bytes, filename: str = "audio.webm", lang: str | None = None, extra_terms: list[str] | None = None,
               timeout_s: float | None = None) -> dict:
    t0 = time.perf_counter()
    model = os.environ.get("ELEVENLABS_STT_MODEL", "scribe_v3")
    timeout_s = timeout_s or float(os.environ.get("ELEVENLABS_STT_TIMEOUT_S", "6"))
    data: dict = {"model_id": model, "no_verbatim": "true", "tag_audio_events": "false",
                  "keyterms": keyterms(extra_terms)}  # a list → one multipart field per keyterm
    if lang in ("de", "en", "fr", "it"):
        data["language_code"] = lang
    try:
        r = httpx.post(URL, headers={"xi-api-key": settings.elevenlabs_api_key}, data=data,
                       files={"file": (filename, audio)}, timeout=timeout_s)
        if r.status_code != 200:
            return {"text": "", "engine": f"elevenlabs:{model}", "error": f"HTTP {r.status_code}: {r.text[:200]}",
                    "latency_s": round(time.perf_counter() - t0, 3)}
        j = r.json()
    except Exception as e:  # noqa: BLE001
        return {"text": "", "engine": f"elevenlabs:{model}", "error": repr(e)[:200], "latency_s": round(time.perf_counter() - t0, 3)}
    code = (j.get("language_code") or "")[:3].lower()
    lang_out = {"en": "en", "eng": "en", "de": "de", "deu": "de", "ger": "de", "gsw": "de", "fr": "fr", "fra": "fr",
                "it": "it", "ita": "it"}.get(code)
    return {"text": (j.get("text") or "").strip(), "engine": f"elevenlabs:{model}", "language": lang_out,
            "language_probability": j.get("language_probability"), "latency_s": round(time.perf_counter() - t0, 3)}
