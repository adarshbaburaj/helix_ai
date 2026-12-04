"""Speech → text (SPEC §6, P10). Apertus audio input first; faster-whisper (open weights, MIT) as optional fallback."""
from __future__ import annotations

import base64
import io
import subprocess
import tempfile
from pathlib import Path

from .. import llm
from ..config import settings


def _to_wav16k(data: bytes, filename: str) -> bytes:
    """Convert any browser/phone recording to 16 kHz mono WAV (ffmpeg if present, else macOS afconvert)."""
    suffix = Path(filename).suffix or ".bin"
    with tempfile.TemporaryDirectory() as td:
        src, dst = Path(td) / f"in{suffix}", Path(td) / "out.wav"
        src.write_bytes(data)
        for cmd in (["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
                    ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(dst)]):
            try:
                subprocess.run(cmd, check=True, capture_output=True, timeout=60)
                return dst.read_bytes()
            except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                continue
    return data


def transcribe(data: bytes, filename: str = "audio.wav", lang: str | None = None) -> dict:
    wav = _to_wav16k(data, filename)
    # 1) Apertus audio input
    try:
        msg = [{"role": "user", "content": [
            {"type": "text", "text": "Transcribe this audio exactly. If it is Swiss German, write it in Standard German. "
                                     "Keep product codes like BS-6,1 or TIA-T25-6,3 exactly. Output only the transcript."},
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}}]}]
        r = llm.chat(msg, settings.llm_name, max_tokens=200)
        if r.text.strip():
            return {"text": r.text.strip(), "engine": f"apertus:{settings.llm_name}", "latency_s": round(r.latency_s, 2)}
    except Exception as e:  # noqa: BLE001
        err = repr(e)[:200]
    else:
        err = "empty transcript"
    # 2) faster-whisper (optional dependency)
    try:
        from faster_whisper import WhisperModel  # type: ignore
        model = _whisper()
        segs, info = model.transcribe(io.BytesIO(wav), language=lang if lang in ("de", "en", "fr", "it") else None)
        text = " ".join(s.text.strip() for s in segs)
        return {"text": text, "engine": "faster-whisper large-v3", "language": info.language}
    except Exception as e2:  # noqa: BLE001
        return {"text": "", "engine": "none", "error": f"apertus: {err}; whisper: {e2!r}"[:400]}


_W = None


def _whisper():
    global _W
    if _W is None:
        from faster_whisper import WhisperModel  # type: ignore
        _W = WhisperModel("large-v3", device="auto", compute_type="int8")
    return _W
