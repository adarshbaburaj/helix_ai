"""FastAPI service (SPEC §7, P7).

uv run uvicorn helix_ai.api.main:app --host 0.0.0.0 --port 8000

Only documents in the indexed allow-list can be rendered; no arbitrary file paths are exposed.
"""
from __future__ import annotations

import asyncio
import io
import json
import time
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import llm
from ..config import REPO_ROOT, settings
from ..engine import pipeline
from ..index import search as S
from ..registry import tools as T

app = FastAPI(title="helix_ai — SFS Product Knowledge Assistant", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
RAW_ROOT = settings.raw_dir / "SFS_HackApertus_Basel_2026"
MEDIA_DIR = settings.data_dir / "media"


class AskIn(BaseModel):
    question: str
    lang: str | None = None
    source: str | None = "dashboard"


# ------------------------------------------------------------------ live session (glasses → dashboard)

class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def broadcast(self, msg: dict) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(json.dumps(msg, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for d in dead:
            self.clients.discard(d)


hub = Hub()


def _public(res: dict) -> dict:
    """Strip bulky internals; keep everything the dashboard renders."""
    out = dict(res)
    tr = dict(out.get("trace") or {})
    out["trace"] = {"route": tr.get("route", {}).get("intent"), "rule": tr.get("route", {}).get("rule"),
                    "facts": [{k: f.get(k) for k in ("id", "kind", "text", "doc_id", "page")} for f in tr.get("facts", [])],
                    "evidence": tr.get("evidence", []), "model": tr.get("model"), "llm_calls": tr.get("llm_calls", []),
                    "llm_error": tr.get("llm_error")}
    return out


@app.on_event("startup")
async def _warm() -> None:
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, S.warmup)


@app.get("/api/health")
def health() -> dict:
    idx = (settings.index_dir / "pages.sqlite").exists()
    return {"ok": True, "index": idx, "dense": (settings.index_dir / "dense.npy").exists(),
            "registry": settings.registry_path.exists(), "llm_configured": bool(settings.llm_base_url and settings.llm_api_key),
            "main_model": settings.llm_name, "fast_model": settings.llm_fast_name, "routing": pipeline.ROUTING,
            "tts": settings.tts_provider, "offline": llm.OFFLINE}


@app.post("/api/ask")
async def ask(body: AskIn) -> dict:
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, pipeline.ask, body.question, body.lang)
    res = _public(res)
    await hub.broadcast({"type": "answer", "source": body.source, "ts": time.time(), "result": res})
    return res


@app.post("/api/ask_multimodal")
async def ask_multimodal(text: str | None = Form(None), lang: str | None = Form(None), source: str | None = Form("upload"),
                         image: UploadFile | None = File(None), audio: UploadFile | None = File(None),
                         speak: bool = Form(True), label_text: str | None = Form(None)) -> dict:
    loop = asyncio.get_running_loop()
    t0 = time.perf_counter()
    perception: dict = {}
    question = (text or "").strip()
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    if audio is not None:
        from ..voice import stt
        data = await audio.read()
        tr = await loop.run_in_executor(None, stt.transcribe, data, audio.filename or "audio.wav", lang)
        perception["transcript"] = tr
        question = (question + " " + tr.get("text", "")).strip()
    img_path = None
    if image is not None or label_text:
        from ..vision import perceive
        data = await image.read() if image is not None else None
        if data:  # faces blurred before the photo is stored or sent to the vision model
            from ..vision import faces
            data = (await asyncio.to_thread(faces.blur_jpeg, data))[0]
            img_path = MEDIA_DIR / f"img_{int(time.time() * 1000)}.jpg"
            img_path.write_bytes(data)
        pv = await loop.run_in_executor(None, perceive.perceive, data, question, label_text)
        perception["vision"] = pv
        question = perceive.augment_question(question, pv)
    if not question:
        raise HTTPException(400, "no question (text or audio) given")
    if perception.get("vision", {}).get("decision") == "confirm":  # misread label number → confirm first
        res = _public(await loop.run_in_executor(None, pipeline.confirm_numbers, question, perception["vision"]["misread"], lang))
    else:
        res = _public(await loop.run_in_executor(None, pipeline.ask, question, lang))
    res["perception"] = perception
    if img_path:
        res["image_url"] = f"/api/media/{img_path.name}"
    if perception.get("vision") and res.get("viz", {}).get("type") in ("none", None):
        res["viz"] = {"type": "vision_candidates"}
        res["viz_data"] = perception["vision"]
    if speak and settings.tts_provider != "none":
        from ..voice import tts
        try:
            res["voice_url"] = await loop.run_in_executor(None, tts.speak, res["voice"], res["lang"])
        except Exception as e:  # noqa: BLE001
            res["voice_error"] = repr(e)[:200]
    res["timings"]["t_multimodal_total"] = round(time.perf_counter() - t0, 3)
    await hub.broadcast({"type": "answer", "source": source, "ts": time.time(), "result": res})
    return res


@app.get("/api/media/{name}")
def media(name: str):
    p = (MEDIA_DIR / name).resolve()
    if p.parent != MEDIA_DIR.resolve() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


class OfflineIn(BaseModel):
    on: bool


@app.get("/api/offline")
def offline_state() -> dict:
    return {"offline": llm.OFFLINE, "gateway_down": llm.endpoint_down(settings.llm_base_url) if settings.llm_base_url else True}


@app.post("/api/offline")
def offline_set(body: OfflineIn) -> dict:
    """Runtime offline toggle: no remote LLM calls. Templates, registry lookups, photo label check (local OCR or
    client label text) and the safety checks keep working; questions that need the model are deferred."""
    llm.OFFLINE = body.on
    return offline_state()


@app.get("/api/fr_image/{name}")
def fr_image(name: str):
    """Official SFS system renders, served only by exact name from the indexed FR Images folder."""
    from ..engine import fr_images
    p = fr_images.index().get(name)
    if p is None:
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "max-age=3600"})


# ------------------------------------------------------------------ sources

@lru_cache(maxsize=2048)
def _doc(doc_id: str) -> dict:
    d = T.doc_meta(doc_id)
    if not d:
        raise HTTPException(404, "unknown document")
    return d


@app.get("/api/source/{doc_id}/{page}")
def source(doc_id: str, page: int) -> dict:
    d = _doc(doc_id)
    rec = S.get_page(doc_id, page)
    if not rec:
        raise HTTPException(404, "page not indexed")
    cit = S.make_citation(rec)
    return {"doc": d, "citation": cit, "page": page, "n_pages": rec["n_pages"], "text": rec["layout"] or rec["text"],
            "renderable": d["rel_path"].lower().endswith(".pdf")}


@lru_cache(maxsize=64)
def _render(rel_path: str, page: int, scale: float) -> tuple[bytes, float, float]:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(RAW_ROOT / rel_path))
    pg = pdf[page - 1]
    w, h = pg.get_size()
    img = pg.render(scale=scale).to_pil()
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pdf.close()
    return buf.getvalue(), w, h


def _quote_boxes(rel_path: str, page: int, quote: str) -> list[tuple[float, float, float, float]]:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(RAW_ROOT / rel_path))
    tp = pdf[page - 1].get_textpage()

    def find(q: str, limit: int = 3) -> list[list[tuple]]:
        s = tp.search(q, match_case=False)
        hits, hit = [], s.get_next()
        while hit and len(hits) < limit:
            start, count = hit
            bx = [tp.get_charbox(i) for i in range(start, start + count)]
            hits.append([b for b in bx if b[3] - b[1] > 0])
            hit = s.get_next()
        return hits

    def union(bx):
        hs = sorted(b[3] - b[1] for b in bx)
        med = hs[len(hs) // 2] if hs else 0
        bx = [b for b in bx if b[3] - b[1] >= 0.5 * med] or bx  # ignore comma/period glyph boxes
        return (min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx))

    rects = []
    whole = find(quote)
    if whole:
        rects = [union(h) for h in whole if h]
    else:
        toks = [t for t in quote.split() if len(t) >= 2]
        first = find(toks[0]) if toks else []
        for h in first[:2]:
            if not h:
                continue
            r0 = union(h)
            yc = (r0[1] + r0[3]) / 2
            row = [r0]
            for t in toks[1:]:  # extend across the table row: same baseline band
                for h2 in find(t, 12):
                    if h2:
                        r2 = union(h2)
                        if abs((r2[1] + r2[3]) / 2 - yc) < 3 and r2[0] >= r0[0]:
                            row.append(r2)
                            break
            rects.append((min(r[0] for r in row), min(r[1] for r in row), max(r[2] for r in row), max(r[3] for r in row)))
    pdf.close()
    return rects


@app.get("/api/page/{doc_id}/{page}.png")
def page_png(doc_id: str, page: int, q: str | None = Query(None, max_length=400), scale: float = 2.0):
    d = _doc(doc_id)
    if not d["rel_path"].lower().endswith(".pdf"):
        raise HTTPException(415, "not a PDF page")
    if page < 1 or page > (d["n_pages"] or 1):
        raise HTTPException(404)
    scale = max(0.5, min(scale, 3.0))
    png, w, h = _render(d["rel_path"], page, scale)
    if not q:
        return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})
    from PIL import Image, ImageDraw
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dr = ImageDraw.Draw(over)
    for l, b, r, t in _quote_boxes(d["rel_path"], page, q):
        pad = 2
        dr.rectangle([(l - pad) * scale, (h - t - pad) * scale, (r + pad) * scale, (h - b + pad) * scale],
                     fill=(255, 196, 0, 90), outline=(230, 120, 0, 255), width=3)
    out = Image.alpha_composite(img, over).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


# ------------------------------------------------------------------ registry

@app.get("/api/registry/products")
def products() -> list[dict]:
    return T.q("SELECT code, family, private_label, material, coating FROM product ORDER BY family, code")


@app.get("/api/registry/product/{code}")
def product(code: str) -> dict:
    return T.lookup_code(code)


@app.get("/api/registry/select")
def select(substrate: str, buildup_mm: float, sleeve: str | None = None) -> dict:
    from ..engine import render as R
    res = T.select_for_buildup(substrate, buildup_mm, sleeve=sleeve)
    return {"result": res, "viz_data": R.viz_data({"type": "selection"}, {"selection": res["data"]}, None)}


@app.get("/api/registry/install/{code}")
def install(code: str) -> dict:
    """Installation parameters of a product (rpm per substrate, tool, battery, no impact tool, pre-drilling), each row
    with its src_doc + src_page, for the interactive install card. Values only from the registry."""
    rows = T.q("SELECT code, substrate, param, value, unit, src_doc, src_page FROM install_param WHERE code=?", code)
    prod = T.lookup_code(code).get("data") or {}
    return {"code": code, "params": rows, "substrates": prod.get("substrates") or [],
            "length_range_mm": prod.get("length_range_mm"), "product": prod.get("product")}


@app.get("/api/auditor")
def auditor() -> dict:
    """Knowledge auditor: source disagreements with provenance, labelled for review, never auto-resolved."""
    from ..engine import auditor as AU
    return AU.findings()


@app.get("/api/registry/matrix")
def matrix(substrate: str | None = None) -> dict:
    rows = T.q("SELECT * FROM system_matrix" + (" WHERE substrate=?" if substrate else ""), *([substrate] if substrate else []))
    return {"rows": rows}


# ------------------------------------------------------------------ eval + feedback

@app.get("/api/eval/latest")
def eval_latest() -> dict:
    out = {}
    for p in sorted(settings.outputs_dir.glob("eval_latest_*.json")):
        out[p.stem.replace("eval_latest_", "")] = json.loads(p.read_text())
    cl = REPO_ROOT / "docs" / "prompt_changelog.json"
    out["history"] = json.loads(cl.read_text()) if cl.exists() else []
    ld = settings.outputs_dir / "ladder.json"
    out["ladder"] = json.loads(ld.read_text()) if ld.exists() else None
    ll = settings.outputs_dir / "ladder_levels.json"  # capability levels L0..L4 (+ L5 Reflex), eval/levels.py
    out["ladder_levels"] = json.loads(ll.read_text()) if ll.exists() else None
    bf = settings.outputs_dir / "benchmark_final.json"  # L0 vs standard RAG vs helix, eval/benchmark_final.py
    out["benchmark_final"] = json.loads(bf.read_text()) if bf.exists() else None
    vl = settings.outputs_dir / "verifier_log.jsonl"
    out["verifier_events"] = sum(1 for _ in vl.open()) if vl.exists() else 0
    return out


class FeedbackIn(BaseModel):
    question: str
    answer: str
    verdict: str  # 'wrong' | 'ok'
    note: str | None = None


@app.post("/api/feedback")
def feedback(body: FeedbackIn) -> dict:
    with (settings.outputs_dir / "feedback.jsonl").open("a") as f:
        f.write(json.dumps({**body.model_dump(), "ts": time.time()}, ensure_ascii=False) + "\n")
    return {"ok": True}


# Live view from the glasses: the phone posts small JPEG frames (~3/s); only the latest is kept, in
# memory, never written to disk. Dashboards are told a new frame exists and fetch it.
_FRAME: dict = {"jpeg": None, "ts": 0.0, "n": 0}


@app.post("/api/glasses/frame")
async def glasses_frame(image: UploadFile = File(...)) -> dict:
    data = await image.read()
    if not data or len(data) > 2_000_000:
        raise HTTPException(400, "empty or oversized frame")
    from ..vision import faces
    data = (await asyncio.to_thread(faces.blur_jpeg, data))[0]  # faces blurred before anyone sees the frame
    _FRAME.update(jpeg=data, ts=time.time(), n=_FRAME["n"] + 1)
    await hub.broadcast({"type": "frame", "ts": _FRAME["ts"], "n": _FRAME["n"]})
    return {"ok": True, "n": _FRAME["n"]}


@app.get("/api/glasses/frame.jpg")
def glasses_frame_jpg():
    if not _FRAME["jpeg"]:
        raise HTTPException(404, "no frame from the glasses yet")
    return Response(_FRAME["jpeg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# Live label view: boxes + registry card for each SFS label in the frame (field/live.py). Laptop camera frames are
# posted; glasses frames are scanned from the latest one the phone sent. Nothing is stored.
@app.post("/api/live/scan")
async def live_scan(image: UploadFile = File(...)) -> dict:
    from ..field import live
    data = await image.read()
    if not data or len(data) > 4_000_000:
        raise HTTPException(400, "empty or oversized frame")
    return await asyncio.to_thread(live.scan, data)


@app.get("/api/live/glasses")
async def live_glasses() -> dict:
    from ..field import live
    if not _FRAME["jpeg"]:
        return {"labels": [], "frame_n": None, "waiting": True}
    return await asyncio.to_thread(live.scan_glasses, dict(_FRAME))


@app.get("/api/live/glasses.jpg")
def live_glasses_jpg():
    from ..field import live
    j = live.glasses_jpeg()
    if not j:
        raise HTTPException(404, "no glasses frame scanned yet")
    return Response(j, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# Commands from the dashboard to the glasses app (photo / listen / send). The app polls; the newest command wins.
_CMD: dict = {"n": 0, "kind": None, "ts": 0.0}


class GlassesCmdIn(BaseModel):
    kind: str  # photo | listen | send


@app.post("/api/glasses/command")
async def glasses_command(body: GlassesCmdIn) -> dict:
    if body.kind not in ("photo", "listen", "send"):
        raise HTTPException(400, "kind must be photo | listen | send")
    _CMD.update(n=_CMD["n"] + 1, kind=body.kind, ts=time.time())
    await hub.broadcast({"type": "glasses_command", **_CMD})
    return dict(_CMD)


@app.get("/api/glasses/command")
def glasses_command_poll(after: int = 0) -> dict:
    """The newest command if it is newer than `after` and less than 15 s old (a stale tap is not replayed)."""
    fresh = _CMD["n"] > after and time.time() - _CMD["ts"] < 15
    return {**_CMD, "fresh": fresh}


@app.websocket("/ws/session")
async def ws_session(ws: WebSocket) -> None:
    await ws.accept()
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        hub.clients.discard(ws)


# ------------------------------------------------------------------ field copilot (isolated demo layer, /api/field/*)

from .field import router as field_router  # noqa: E402

app.include_router(field_router)

# ------------------------------------------------------------------ dashboard (bundled, no CDN)

DIST = REPO_ROOT / "src" / "web" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
