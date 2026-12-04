"""Photo → label text + product candidates (SPEC §11). Perception only: identity comes from printed codes
matched against the registry; appearance alone never confirms a product."""
from __future__ import annotations

import base64
import io
import re

from PIL import Image

from .. import llm
from ..config import settings
from ..registry import tools as T

READ_PROMPT = ("You are reading a photo taken on a construction site. 1) Transcribe EVERY printed text, product code and number "
               "exactly as printed (labels, boxes, packaging). 2) Then describe the object in one sentence: part type "
               "(screw / sleeve / stress plate / tool / box), head, tip, colour, sleeve shape. "
               "Format:\nTEXT: <all printed text>\nOBJECT: <description>")


def _jpeg_b64(data: bytes, max_side: int = 1280) -> str:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def read_label(data: bytes) -> dict:
    msg = [{"role": "user", "content": [{"type": "text", "text": READ_PROMPT},
                                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_jpeg_b64(data)}"}}]}]
    try:
        r = llm.chat(msg, settings.vision_model, base_url=settings.vision_base_url, api_key=settings.vision_api_key, max_tokens=300)
        txt = r.text
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": repr(e)[:200], "text": "", "object": ""}
    m_t = re.search(r"TEXT:\s*(.*?)(?:\nOBJECT:|$)", txt, re.S)
    m_o = re.search(r"OBJECT:\s*(.*)$", txt, re.S)
    return {"ok": True, "text": (m_t.group(1) if m_t else txt).strip(), "object": (m_o.group(1) if m_o else "").strip(),
            "model": settings.vision_model, "latency_s": round(r.latency_s, 2)}


def perceive(data: bytes, question: str = "") -> dict:
    rd = read_label(data)
    ent = T.resolve(rd.get("text", "")) if rd.get("text") else {"codes": [], "items": [], "matnos": []}
    exact = []
    for m in ent.get("matnos", []):
        exact += [{"item": v["item"], "code": v["code"], "mat_no": v["mat_no"], "via": "material number on label"}
                  for v in T.lookup_matno(m)["data"]]
    for it in ent.get("items", []):
        v = T.exists(it)["data"].get("variant")
        if v:
            exact.append({"item": v["item"], "code": v["code"], "mat_no": v["mat_no"], "via": "item code on label"})
    codes = [c for c in ent.get("codes", []) if not any(e["code"] == c for e in exact)]
    candidates = []
    try:
        from . import gallery
        candidates = gallery.search(data, k=3)
    except Exception:  # noqa: BLE001  (gallery is optional)
        candidates = []
    if exact:
        decision = "exact"
    elif codes:
        decision = "code_only"  # family known, length unknown → ask for length
    elif candidates and candidates[0].get("similarity", 0) >= 0.35:
        decision = "candidates"
    else:
        decision = "unknown"
    return {"label": rd, "exact": exact, "codes": codes, "candidates": candidates, "decision": decision}


def augment_question(question: str, pv: dict) -> str:
    """Append what was READ on the label (never what was guessed from appearance)."""
    q = question or ""
    if pv.get("exact"):
        q += " (Label on photo: " + ", ".join(f"{e['item']} {e['mat_no']}" for e in pv["exact"]) + ")"
    elif pv.get("codes"):
        q += " (Label on photo: " + ", ".join(pv["codes"]) + ")"
    elif not q:
        q = "What product is this?"
    return q.strip()
