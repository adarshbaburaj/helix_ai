"""Text → speech adapter (SPEC §1, P10): TTS_PROVIDER = none | say | kokoro | elevenlabs.

The sovereign / air-gapped profile uses none, say (local OS voice) or kokoro (Apache-2.0, local).
ElevenLabs is an optional demo adapter, off by default; only the short voice line is sent.
"""
from __future__ import annotations

import hashlib
import re
import subprocess

import httpx

from ..config import assert_host_allowed, settings

MEDIA = settings.data_dir / "media"
NUM_WORDS_DE = {"rpm": "Umdrehungen pro Minute", "U/min": "Umdrehungen pro Minute", "mm": "Millimeter", "Ah": "Amperestunden"}
NUM_WORDS_EN = {"rpm": "revolutions per minute", "mm": "millimetres", "Ah": "amp hours"}


def speakable(text: str, lang: str) -> str:
    t = text.replace("×", " mal " if lang == "de" else " by ")
    t = re.sub(r"(\d)\s*[–-]\s*(\d)", r"\1 bis \2" if lang == "de" else r"\1 to \2", t)
    t = re.sub(r"(?<=\d),(?=\d)", " Komma " if lang == "de" else " point ", t)
    for k, v in (NUM_WORDS_DE if lang == "de" else NUM_WORDS_EN).items():
        t = re.sub(rf"(?<=\d)\s*{re.escape(k)}\b", f" {v}", t)
    return t.replace("ß", "ss")


DEFAULT_ELEVEN_VOICE = "21m00Tcm4TlvDq8ikWAM"  # ElevenLabs premade voice; multilingual_v2 speaks DE/EN/FR/IT with it


def speak(text: str, lang: str = "de") -> str:
    MEDIA.mkdir(parents=True, exist_ok=True)
    provider = settings.tts_provider
    line = speakable(text, lang)
    key = hashlib.sha1(f"{provider}|{lang}|{line}".encode()).hexdigest()[:16]
    if provider == "elevenlabs":
        out = MEDIA / f"tts_{key}.mp3"
        if not out.exists():
            voice = settings.elevenlabs_voice_id or DEFAULT_ELEVEN_VOICE
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}"
            assert_host_allowed(url)
            r = httpx.post(url, headers={"xi-api-key": settings.elevenlabs_api_key, "accept": "audio/mpeg"},
                           json={"text": line, "model_id": "eleven_multilingual_v2"}, timeout=30)
            r.raise_for_status()
            out.write_bytes(r.content)
        return f"/api/media/{out.name}"
    if provider == "kokoro":
        out = MEDIA / f"tts_{key}.wav"
        if not out.exists():
            from kokoro import KPipeline  # type: ignore
            import numpy as np
            import soundfile as sf  # type: ignore
            pipe = KPipeline(lang_code={"en": "a", "fr": "f", "it": "i"}.get(lang, "a"))
            audio = np.concatenate([a for _, _, a in pipe(line)])
            sf.write(out, audio, 24000)
        return f"/api/media/{out.name}"
    if provider == "say":  # macOS local voice, no network
        out = MEDIA / f"tts_{key}.aiff"
        if not out.exists():
            voice = {"de": "Anna", "en": "Samantha", "fr": "Thomas", "it": "Alice"}.get(lang, "Samantha")
            subprocess.run(["say", "-v", voice, "-o", str(out), line], check=True, capture_output=True, timeout=30)
            wav = out.with_suffix(".wav")
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@22050", str(out), str(wav)], check=True, capture_output=True)
            out = wav
        else:
            out = out.with_suffix(".wav")
        return f"/api/media/{out.name}"
    raise RuntimeError("TTS disabled (TTS_PROVIDER=none)")
