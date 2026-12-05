"""HELIX Field Copilot: a demonstration layer over the verified HELIX engine (engine.pipeline.ask is used unchanged).

capture → OCR (open weights) → registry check (vision.perceive with the OCR text: identity only from a label that
matches the registry, never from appearance) → project memory.
turn → speech-to-text (voice.stt) → resolve "this / the previous component" to confirmed products → add the active
roof zone's context when the question asks what to use / whether it fits → engine answer (uncertainty, refusals and
verifier untouched) → short spoken line (engine's voice line → voice.tts, off the critical path) + full cited answer.
"""
from __future__ import annotations

import re
import threading
import time

from ..engine import pipeline
from ..registry import tools as T
from ..vision import perceive as PV
from . import ocr
from . import refs as R
from .memory import MEDIA, Memory

GREETING = {"en": "Hello, how can I help you?", "de": "Hallo, wie kann ich helfen?",
            "fr": "Bonjour, comment puis-je vous aider ?", "it": "Buongiorno, come posso aiutarla?"}
SUB_NAME = {"de": {"steel": "Stahl", "concrete": "Beton", "timber": "Holz"},
            "en": {"steel": "steel deck", "concrete": "concrete", "timber": "timber"}}
# zone context only where the zone changes the answer: what to use / does it fit / may I use it here
NEEDS_CONTEXT = re.compile(
    r"(which|what .{0,20}(use|need)|suitable|fit|compatible|can i use|may i use|should i use|right one|here\b|"
    r"welche[nrsm]?|was .{0,20}(brauche|nehmen|verwenden)|passt|passend|geeignet|darf ich|kann ich .{0,30}verwenden|"
    r"soll ich|hier\b|richtige)", re.I)

_mem: Memory | None = None


def mem() -> Memory:
    global _mem
    if _mem is None:
        _mem = Memory()
    return _mem


# ------------------------------------------------------------------ greeting

def greeting(lang: str = "en") -> dict:
    """The greeting is synthesised once and cached as a file (voice.tts caches by text); the client keeps it in memory
    and plays it locally on activation, so no network or model call sits between capture and greeting."""
    lang = lang if lang in GREETING else "en"
    from ..voice import tts
    try:
        url = tts.speak(GREETING[lang], lang)
    except Exception as e:  # noqa: BLE001
        return {"text": GREETING[lang], "lang": lang, "voice_url": None, "error": repr(e)[:160]}
    return {"text": GREETING[lang], "lang": lang, "voice_url": url}


# ------------------------------------------------------------------ capture

def compatibility(products: list[dict], zone: dict) -> list[dict]:
    """Registry substrate status of each confirmed product for the zone: documented / not documented / not assessed.
    The membrane is shown but not assessed (no registry rule ties a fastener to a membrane)."""
    out = []
    for p in products:
        code = p.get("code")
        d = T.not_intended(code, zone["substrate"])["data"] if code else {"status": "unknown"}
        st = {"documented": "documented", "not_documented": "not documented"}.get(d.get("status"), "not assessed")
        out.append({"item": p.get("item") or code, "code": code, "substrate": zone["substrate"], "status": st,
                    "documented_substrates": d.get("documented_substrates", []),
                    "alternatives": d.get("alternatives", [])[:4], "membrane": zone["membrane"],
                    "membrane_status": "not assessed"})
    return out


def capture(image: bytes | None, source: str = "phone", label_text: str | None = None, zone: str | None = None) -> dict:
    t0 = time.perf_counter()
    m = mem()
    img_name = None
    faces_n = 0
    pre_ocr = None
    if image:  # faces blurred before the photo is stored or shown; label text is read first and kept sharp
        from ..vision import faces
        pre_ocr = None if (label_text and label_text.strip()) else ocr.read(image)
        protect = [ln["box"] for ln in (pre_ocr or {}).get("lines", []) if ln.get("box")]
        image, fb, _ = faces.blur_jpeg(image, protect=protect, side=960, threshold=0.35)
        faces_n = len(fb)
        MEDIA.mkdir(parents=True, exist_ok=True)
        img_name = f"cap_{int(time.time() * 1000)}.jpg"
        (MEDIA / img_name).write_bytes(image)
    rd = {"ok": True, "text": label_text.strip(), "engine": "client", "latency_s": 0.0} if label_text and label_text.strip() \
        else (pre_ocr or (ocr.read(image) if image else {"ok": False, "text": "", "error": "no image"}))
    # identity: registry match of the READ text only (perceive with label_text skips any appearance-based guess)
    pv = PV.perceive(None, "", label_text=rd.get("text") or None) if rd.get("text") else \
        {"exact": [], "codes": [], "misread": [], "decision": "unknown", "label": rd, "label_unread": True}
    confirmed = list({e["item"]: {"item": e["item"], "code": e["code"], "mat_no": e["mat_no"], "via": e["via"]}
                      for e in pv.get("exact", [])}.values())  # code and number on one label confirm one item
    z = m.zone(zone)
    cid = m.add_capture(img_name, rd.get("text", ""), pv.get("decision", "unknown"), confirmed, pv.get("codes", []), source,
                        zone=z["id"])
    from . import live
    try:  # AR overlay for the photo: label boxes + registry card, from the same OCR result (no second read)
        ar = live.labels_from_ocr(rd) if rd.get("lines") else []
    except Exception:  # noqa: BLE001
        ar = []
    # what the glasses say about the photo (registry facts only, Swiss German + English); typed label text has no boxes
    from . import photo_speech
    spk_labels = ar or [{"status": "confirmed", "item": c["item"], "code": c["code"], "mat_no": c["mat_no"],
                         "card": live.card(c["code"])} for c in confirmed]
    spoken = {lg: photo_speech.for_photo(spk_labels, lg) for lg in ("gsw", "en")}
    return {"capture_id": cid, "image_url": f"/api/field/media/{img_name}" if img_name else None, "ocr": rd, "ar": ar,
            "faces_blurred": faces_n, "spoken": spoken,
            "decision": pv.get("decision"), "confirmed": confirmed, "codes_unconfirmed": pv.get("codes", []),
            "misread": pv.get("misread", []), "zone": z, "compatibility": compatibility(confirmed, z),
            "t_capture_s": round(time.perf_counter() - t0, 3), "_pv": pv}


# ------------------------------------------------------------------ turn

# the user names a surface of their own ("on a glass roof", "auf einem Glasdach"): never replace it with the zone's
# (seen 07:40: "Can I use this on a glass roof?" got zone B's concrete selection)
OWN_SURFACE = re.compile(
    r"\b(?:on|onto)\s+(?:a|an|the|my|our|this)?\s*(?!(?:a|an|the|my|our|this)\b)[\w-]+\s+(?:roof|deck|substrate|surface)\b|"
    r"\bauf\s+(?:einem|einer|einen|dem|der|das|ein|eine)?\s*[\wäöü-]+(?:dach|untergrund|unterkonstruktion|fläche)\b", re.I)


def zone_context(question: str, zone: dict, lang: str) -> str | None:
    ent = T.resolve(question)
    if ent.get("substrate") or ent.get("mm_values") or not NEEDS_CONTEXT.search(question) or OWN_SURFACE.search(question):
        return None
    sub = SUB_NAME.get(lang, SUB_NAME["en"]).get(zone["substrate"], zone["substrate"])
    mm = int(zone["buildup_mm"])
    if lang == "de":
        return f"(Projektkontext {zone['name']}: Untergrund {sub}, Abdichtung {zone['membrane']}, Aufbau {mm} mm)"
    return f"(Project context {zone['name']}: substrate {sub}, {zone['membrane']} membrane, build-up {mm} mm)"


_LAST: dict[str, tuple[int, float]] = {}  # per person: (answer-memory id of their last answer, time) for follow-ups


def turn(question: str = "", lang: str | None = None, audio: bytes | None = None, audio_name: str = "audio.webm",
         capture_id: int | None = None, cap: dict | None = None, speak: bool = True, user: str = "anonymous") -> dict:
    m = mem()
    T0 = time.perf_counter()
    timings: dict = {}
    transcript = None
    if audio:
        from . import stt_local
        from ..voice import stt_elevenlabs as EL
        t = time.perf_counter()
        transcript = None
        if EL.enabled():  # ElevenLabs Scribe first (codes from the registry as keyterms); local Whisper on any failure
            extra = [p.get("item") or p.get("code") for p in m.confirmed_history()[:3]]
            transcript = EL.transcribe(audio, audio_name, lang, extra_terms=[x for x in extra if x])
            if not transcript.get("text") and not transcript.get("error"):
                raise ValueError("no speech heard: hold the button (or space) and speak, then release")
            if not transcript.get("text"):  # ElevenLabs failed (network / key / timeout): local Whisper instead
                transcript = {**stt_local.transcribe(audio, lang), "elevenlabs_error": transcript.get("error")}
            elif not lang:
                # priority languages: English and (Swiss) German. Swiss German speech is often detected as another
                # language or with low probability: transcribe again with the German hint (Standard German text)
                if transcript.get("language") in ("de", "en") and (transcript.get("language_probability") or 0) >= 0.6:
                    lang = transcript["language"]
                else:
                    t2 = EL.transcribe(audio, audio_name, "de", extra_terms=[x for x in extra if x])
                    if t2.get("text"):
                        transcript = {**t2, "first_pass": {k: transcript.get(k) for k in ("text", "language", "language_probability")}}
                        lang = "de"
        else:
            transcript = stt_local.transcribe(audio, lang)
        if not transcript.get("text"):  # local Whisper unavailable → the engine's speech path (Apertus audio input)
            from ..voice import stt
            transcript = {**stt.transcribe(audio, audio_name, lang), "local_error": transcript.get("error")}
        timings["t_stt_s"] = round(time.perf_counter() - t, 3)
        question = (question + " " + transcript.get("text", "")).strip()
    if not question:
        raise ValueError("no question (text or audio)")
    from ..normalize import detect_lang
    lang = lang if lang in ("de", "en", "fr", "it") else detect_lang(question)
    z = m.zone()
    resolved, references = R.resolve(question, m.confirmed_history(), lang)
    q = resolved
    pv = (cap or {}).get("_pv")
    if pv and pv.get("exact") and not references:
        q = PV.augment_question(q, pv)  # what was READ on this turn's photo, never what it looks like
    ctx = zone_context(q, z, lang)
    if ctx:
        q = f"{q} {ctx}"
    from . import answer_memory as AM
    t = time.perf_counter()
    hit = None
    if pv and pv.get("decision") == "confirm":
        res = pipeline.confirm_numbers(q, pv["misread"], lang)
    else:
        try:  # team memory: the same verified question asked before (identical products / numbers, same language)
            hit = AM.lookup(q, lang)
        except Exception:  # noqa: BLE001  (memory must never block an answer)
            hit = None
        if hit:
            res = {**hit["result"], "memory": {k: hit[k] for k in ("id", "similarity", "asked_by", "asked_at", "original_question",
                                                                     "uses", "helpful", "unclear", "followups")},
                   "timings": {"t_memory_s": hit["t_lookup_s"]}, "trace": {"route": hit["result"].get("route"), "facts": [],
                                                                       "evidence": [], "model": "memory", "llm_calls": []}}
        else:
            with AM.track() as usage:
                res = pipeline.ask(q, lang)
            try:
                mid = AM.store(q, lang, res, user, t_s=round(time.perf_counter() - t, 3), usage=usage, defer_vec=True)
            except Exception:  # noqa: BLE001
                mid = None
            if mid:
                res["memory"] = {"stored": mid}
    timings["t_engine_s"] = round(time.perf_counter() - t, 3)
    if hit:
        try:
            AM.record_reuse(hit["id"], user, timings["t_engine_s"], hit["similarity"], question)
        except Exception:  # noqa: BLE001
            pass
    mem_id = (res.get("memory") or {}).get("id") or (res.get("memory") or {}).get("stored")
    prev = _LAST.get(user)
    if prev and prev[0] != mem_id:
        AM.attach_followup(prev[0], prev[1], question, res.get("answer") or "", user)
    if mem_id:
        _LAST[user] = (mem_id, time.time())
    timings["t_speech_end_to_answer_server_s"] = round(time.perf_counter() - T0, 3)
    confirmed = (cap or {}).get("confirmed") or []
    res["voice"] = spoken_line(res.get("answer") or "", lang)
    tid = m.add_turn(zone=z["id"], lang=lang, capture_id=capture_id or (cap or {}).get("capture_id"), question=question,
                     resolved_question=q, references_json=references, answer=res.get("answer"), voice=res.get("voice"),
                     outcome=res.get("outcome"), confidence=res.get("confidence"),
                     citations=[{k: c.get(k) for k in ("doc_title", "page", "citation", "doc_id")} for c in res.get("citations") or []],
                     evidence=(res.get("evidence_record") or {}).get("sources"), confirmed=confirmed, timings=timings)
    m.add_latency("speech_end_to_answer_server", timings["t_speech_end_to_answer_server_s"] * 1000, tid)
    out = {"turn_id": tid, "question": question, "transcript": transcript, "resolved_question": q, "references": references,
           "zone": z, "zone_context": ctx, "result": res, "timings": timings, "voice_ready": False, "lang": lang}
    if speak:
        _speak_async(tid, res.get("voice") or res.get("answer", ""), lang, T0)
    return out


SUFFIX = {"de": "Details auf dem Dashboard.", "en": "Details are on the dashboard.",
          "fr": "Les détails sont sur le tableau de bord.", "it": "I dettagli sono sulla dashboard."}


def spoken_line(answer: str, lang: str, max_chars: int = 230) -> str:
    """Short line for the glasses: the answer's first sentence(s) without parentheses (citations, Mat.-Nr. details);
    abbreviation-aware split ('Mat.-Nr.' is not a sentence end). Numbers stay as written; the TTS speaks them."""
    from ..engine.verify import sentences
    out = []
    for snt in sentences(re.sub(r"\s*\([^)]*\)", "", answer or "")):
        snt = re.sub(r"\s+([,.;:])", r"\1", snt).strip()
        if out and len(" ".join(out + [snt])) > max_chars:
            break
        out.append(snt)
        if len(out) == 2:
            break
    line = " ".join(out) or (answer or "")[:max_chars]
    return f"{line} {SUFFIX.get(lang, SUFFIX['en'])}".strip()


# ------------------------------------------------------------------ voice (off the critical path)

_voice: dict[int, dict] = {}
_voice_ev: dict[int, threading.Event] = {}
on_voice = None  # set by the API layer: callback(turn_id, voice dict) → websocket broadcast


def _speak_async(tid: int, line: str, lang: str, T0: float) -> None:
    ev = threading.Event()
    _voice_ev[tid] = ev

    def run():
        from ..voice import tts
        t = time.perf_counter()
        try:
            url, err = tts.speak(line, lang), None
        except Exception as e:  # noqa: BLE001
            url, err = None, repr(e)[:160]
        v = {"turn_id": tid, "voice_url": url, "line": line, "error": err, "t_tts_s": round(time.perf_counter() - t, 3),
             "t_speech_end_to_audio_server_s": round(time.perf_counter() - T0, 3)}
        _voice[tid] = v
        mem().update_turn(tid, voice_url=url)
        mem().add_latency("speech_end_to_audio_server", v["t_speech_end_to_audio_server_s"] * 1000, tid)
        ev.set()
        if on_voice:
            on_voice(tid, v)

    threading.Thread(target=run, daemon=True).start()


def wait_voice(tid: int, timeout: float = 20.0) -> dict | None:
    ev = _voice_ev.get(tid)
    if ev is None:
        return _voice.get(tid)
    ev.wait(timeout)
    return _voice.get(tid)
