"""Local speech-to-text for the Field Copilot: faster-whisper 'small' (OpenAI Whisper weights, MIT), CPU int8, ~1 s.

Why not voice.stt's Apertus audio path here: in the field test it translated English questions into German and misheard
product codes ("TIA" → "CE an", "Tülle" → "Zölle"). Whisper with the language hint and an initial prompt listing the SFS
product vocabulary transcribed the same recordings exactly. voice.stt stays the fallback.
"""
from __future__ import annotations

import io
import threading
import time

import numpy as np

VOCAB = ("SFS flat roof fasteners: BS-6,1, BS-4,8, BS-S-6,1, TIA-T25-6,3, TI-T25-6,3, DT-4,8, DT-S-4,8, TS-6,0, RP50n, RP75n, "
         "RP48n, TPA50n, ASTL50, FI-R-20n, FI-P-16,0, IF/IG-C-82×40, Tülle, Befestiger, Lastverteilteller, Mat.-Nr., "
         "isotak, isofast, isoweld, Beton, Stahl, Holz, PVC, TPO.")
_model = None
_lock = threading.Lock()


def _get():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel("small", device="cpu", compute_type="int8")
    return _model


def decode(data: bytes) -> np.ndarray:
    """Any browser / phone recording (webm-opus, m4a, wav …) → 16 kHz mono float32."""
    import av
    out = []
    with av.open(io.BytesIO(data)) as c:
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in c.decode(audio=0):
            for f in rs.resample(frame):
                out.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None):
            out.append(f.to_ndarray().reshape(-1))
    return (np.concatenate(out).astype(np.float32) / 32768.0) if out else np.zeros(0, np.float32)


def transcribe(data: bytes, lang: str | None = None) -> dict:
    t0 = time.perf_counter()
    try:
        audio = decode(data)
        segs, info = _get().transcribe(audio, language=lang if lang in ("de", "en") else None, initial_prompt=VOCAB,
                                       beam_size=1)
        text = " ".join(s.text.strip() for s in segs).strip()
        return {"text": text, "engine": "faster-whisper small (local)", "language": info.language,
                "latency_s": round(time.perf_counter() - t0, 3)}
    except Exception as e:  # noqa: BLE001
        return {"text": "", "engine": "faster-whisper small (local)", "error": repr(e)[:200],
                "latency_s": round(time.perf_counter() - t0, 3)}


def warm() -> bool:
    try:
        _get()
        return True
    except Exception:  # noqa: BLE001
        return False
