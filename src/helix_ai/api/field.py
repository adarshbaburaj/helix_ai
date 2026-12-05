"""/api/field/*: HELIX Field Copilot endpoints (demonstration layer; the engine is called unchanged).

Phone page: /field.html (camera + push-to-talk; the fallback when the Ray-Ban Meta DAT bridge is not available).
Every turn is pushed to the dashboard over /ws/session as {"type": "field", ...}.
"""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..field import copilot as FC
from ..field.memory import MEDIA

router = APIRouter(prefix="/api/field")
_loop: asyncio.AbstractEventLoop | None = None


def _hub():
    from .main import hub
    return hub


def _public(res: dict) -> dict:
    from .main import _public as p
    return p(res)


def _broadcast_threadsafe(msg: dict) -> None:
    if _loop is not None:
        asyncio.run_coroutine_threadsafe(_hub().broadcast(msg), _loop)


def _on_voice(tid: int, v: dict) -> None:
    _broadcast_threadsafe({"type": "field_voice", "ts": time.time(), **v})


@router.on_event("startup")
async def _startup() -> None:
    global _loop
    _loop = asyncio.get_running_loop()
    FC.on_voice = _on_voice
    loop = asyncio.get_running_loop()
    for lang in ("en", "de"):  # synthesise and cache both greetings once, off any request path
        loop.run_in_executor(None, FC.greeting, lang)
    loop.run_in_executor(None, FC.ocr.available)  # load the OCR models
    from ..field import stt_local
    loop.run_in_executor(None, stt_local.warm)  # load Whisper small
    from ..field import answer_memory as AM
    loop.run_in_executor(None, AM.warmup)  # load BGE-M3 so the first memory lookup is not a 9 s cold start


def _clean_capture(c: dict | None) -> dict | None:
    return None if c is None else {k: v for k, v in c.items() if k != "_pv"}


@router.get("/project")
def project() -> dict:
    m = FC.mem()
    return {"project": m.project(), "captures": m.captures(12), "turns": m.turns(12), "latency": m.latency_summary(),
            "ocr": "rapidocr-onnxruntime (open weights, local)"}


class ZoneIn(BaseModel):
    zone: str


@router.post("/zone")
async def set_zone(body: ZoneIn) -> dict:
    try:
        z = FC.mem().set_zone(body.zone)
    except KeyError:
        raise HTTPException(404, "unknown zone")
    await _hub().broadcast({"type": "field_zone", "ts": time.time(), "zone": z})
    return z


@router.get("/greeting")
def greeting(lang: str = "en") -> dict:
    return FC.greeting(lang)


@router.post("/capture")
async def capture(image: UploadFile | None = File(None), label_text: str | None = Form(None),
                  source: str = Form("phone")) -> dict:
    data = await image.read() if image is not None else None
    if not data and not label_text:
        raise HTTPException(400, "no image and no label text")
    loop = asyncio.get_running_loop()
    c = await loop.run_in_executor(None, lambda: FC.capture(data, source, label_text))
    out = _clean_capture(c)
    await _hub().broadcast({"type": "field_capture", "ts": time.time(), "source": source, "capture": out})
    if source == "glasses" and (out.get("spoken") or {}).get("gsw"):
        # make the Swiss German read-out now, so the glasses app's /speak call for it is a cache hit
        from ..voice import tts
        loop.run_in_executor(None, lambda: _try(tts.speak, out["spoken"]["gsw"], "de"))
    return out


def _try(f, *a):
    try:
        return f(*a)
    except Exception:  # noqa: BLE001  (voice is optional)
        return None


_RECENT: list[dict] = []  # last turns (any source) so the glasses app can speak answers asked on the dashboard


@router.get("/recent")
def recent(after: int = 0) -> dict:
    """Turns newer than `after` (turn id): id, source, spoken line, language. Polled by the glasses app."""
    return {"turns": [t for t in _RECENT if t["turn_id"] > after], "last": _RECENT[-1]["turn_id"] if _RECENT else 0}


@router.post("/turn")
async def turn(text: str | None = Form(None), lang: str | None = Form(None), audio: UploadFile | None = File(None),
               image: UploadFile | None = File(None), label_text: str | None = Form(None), source: str = Form("phone"),
               capture_id: int | None = Form(None), speak: bool = Form(True), user: str = Form("anonymous")) -> dict:
    loop = asyncio.get_running_loop()
    t0 = time.perf_counter()
    cap = None
    img = await image.read() if image is not None else None
    if img or label_text:
        cap = await loop.run_in_executor(None, lambda: FC.capture(img, source, label_text))
    au = await audio.read() if audio is not None else None
    try:
        out = await loop.run_in_executor(None, lambda: FC.turn(text or "", lang, au, (audio.filename if audio else "a.webm"),
                                                              capture_id, cap, speak, (user or "anonymous")[:60]))
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["result"] = _public(out["result"])
    out["capture"] = _clean_capture(cap)
    out["timings"]["t_request_s"] = round(time.perf_counter() - t0, 3)
    _RECENT.append({"turn_id": out["turn_id"], "source": source, "voice": out["result"].get("voice") or out["result"].get("answer", ""),
                    "lang": out.get("lang"), "question": out.get("question"), "ts": time.time()})
    del _RECENT[:-30]
    await _hub().broadcast({"type": "field", "ts": time.time(), "source": source, **out})
    return out


class MemoryFeedbackIn(BaseModel):
    verdict: str  # helpful | unclear | wrong
    by: str | None = None
    note: str | None = None


@router.get("/memory")
def memory_summary() -> dict:
    from ..field import answer_memory as AM
    return AM.summary()


def _clip_path(zone: str):
    from ..config import settings
    d = settings.data_dir / "field" / f"video_{zone}" / "renders"
    vids = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime) if d.exists() else []
    return vids[-1] if vids else None


@router.get("/clips")
def clips() -> dict:
    """Pre-rendered HyperFrames explainer clips per zone (python -m helix_ai.field.video --zone B, then render)."""
    return {z: f"/api/field/clip/{z}" for z in ("A", "B") if _clip_path(z)}


@router.get("/clip/{zone}")
def clip(zone: str):
    if zone not in ("A", "B") or not (p := _clip_path(zone)):
        raise HTTPException(404, "no rendered clip for this zone")
    return FileResponse(p, media_type="video/mp4")


@router.get("/suggest")
def suggest(q: str = "") -> list[dict]:
    """Predictive typing: team-memory questions (answered instantly) and sample questions matching the draft."""
    from ..field import answer_memory as AM
    return AM.suggest(q)


@router.get("/docs")
def docs() -> list[dict]:
    from ..field import answer_memory as AM
    return AM.doc_titles()


@router.get("/samples")
def samples() -> list[dict]:
    """Sample questions for the chat: demo list + SFS practice set, read from the files at runtime."""
    from ..field import answer_memory as AM
    return AM.samples()


@router.get("/memory/graph")
def memory_graph() -> dict:
    from ..field import answer_memory as AM
    return AM.graph()


@router.post("/memory/{qa_id}/feedback")
def memory_feedback(qa_id: int, body: MemoryFeedbackIn) -> dict:
    from ..field import answer_memory as AM
    try:
        return AM.feedback(qa_id, body.verdict, body.by or "", body.note or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


class SpeakIn(BaseModel):
    text: str
    lang: str = "en"


@router.post("/speak")
async def speak_now(body: SpeakIn) -> dict:
    """Read a (verified) answer line aloud on demand, when automatic voice is switched off in the UI."""
    from ..voice import tts
    loop = asyncio.get_running_loop()
    lang = body.lang if body.lang in ("de", "en", "fr", "it") else "en"
    try:
        url = await loop.run_in_executor(None, lambda: tts.speak(body.text[:600], lang))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"text-to-speech failed: {e!r}"[:200])
    return {"voice_url": url}


@router.get("/voice/{tid}")
async def voice(tid: int, timeout: float = 20.0) -> dict:
    loop = asyncio.get_running_loop()
    v = await loop.run_in_executor(None, FC.wait_voice, tid, timeout)
    if v is None:
        raise HTTPException(404, "no voice for this turn (yet)")
    return v


class LatencyIn(BaseModel):
    metric: str  # capture_to_greeting | speech_end_to_answer | speech_end_to_audio
    ms: float
    turn_id: int | None = None


@router.post("/latency")
def latency(body: LatencyIn) -> dict:
    if body.metric not in ("capture_to_greeting", "speech_end_to_answer", "speech_end_to_audio"):
        raise HTTPException(400, "unknown metric")
    FC.mem().add_latency(body.metric, body.ms, body.turn_id, source="client")
    return {"ok": True}


@router.get("/assembly")
def assembly(zone: str | None = None, fastener: str | None = None, sleeve: str | None = None) -> dict:
    """Source-grounded assembly view for a zone: the registry's selection for the zone build-up (fastener + sleeve +
    clamping range, each with src_doc/src_page) and the official SFS render that matches it by file name, if any."""
    from ..engine import fr_images
    from ..registry import tools as T
    z = FC.mem().zone(zone)
    sel = T.select_for_buildup(z["substrate"], z["buildup_mm"], sleeve=sleeve)["data"]
    b = sel.get("best")
    img = None
    if b:
        img = fr_images.match(z["substrate"], fastener or b["fastener_item"], b["sleeve_type"], z["buildup_mm"])
    return {"zone": z, "selection": sel, "image": img,
            "note": "Schematic, not to scale. Values from the registry; positions and spacing are not specified here."}


@router.get("/media/{name}")
def media(name: str):
    p = (MEDIA / name).resolve()
    if p.parent != MEDIA.resolve() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@router.post("/reset")
async def reset() -> dict:
    FC.mem().reset()
    await _hub().broadcast({"type": "field_reset", "ts": time.time()})
    return {"ok": True}
