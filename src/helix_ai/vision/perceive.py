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


NUM7 = re.compile(r"(?<![\d.,])(\d{7})(?![\d.,]?\d)")

CONFIRM = {"de": ("Meinten Sie {opts}?", " oder "), "en": ("Did you mean {opts}?", " or "),
           "fr": ("Vouliez-vous dire {opts} ?", " ou "), "it": ("Intendeva {opts}?", " oppure ")}
CONFIRM_LEAD = {"de": "Auf dem Etikett habe ich die Nummer {n} gelesen; diese Nummer ist in den Unterlagen nicht dokumentiert.",
                "en": "I read the number {n} on the label; this number is not documented.",
                "fr": "J'ai lu le numéro {n} sur l'étiquette ; ce numéro n'est pas documenté.",
                "it": "Sull'etichetta ho letto il numero {n}; questo numero non è documentato."}


def misread_numbers(label_text: str, codes_on_label: list[str]) -> list[dict]:
    """7-digit numbers on the label that are NOT in the registry but within edit distance 1 of a registry number.
    Vision models misread digits (2156413 read as 2158413): never answer on such a number, ask to confirm."""
    out = []
    for n in dict.fromkeys(NUM7.findall(label_text or "")):
        if T.known_number(n):
            hits = T.lookup_matno(n)["data"]
            if not codes_on_label or any(h["code"] in codes_on_label for h in hits):
                continue
            # a valid number of another product than the code printed next to it: likely a misread digit
            near = [c for c in T.near_numbers(n, 1) if c["code"] in codes_on_label]
            if near:
                out.append({"read": n, "candidates": near[:3], "conflict": [h["item"] for h in hits]})
            continue
        near = T.near_numbers(n, 1)
        if near:  # candidates whose product code is also printed on the label first
            near.sort(key=lambda c: (c["code"] not in codes_on_label, c["kind"] != "sheet_matno", c["number"]))
            out.append({"read": n, "candidates": near[:3]})
    return out


def confirm_question(misread: list[dict], lang: str) -> str:
    lang = lang if lang in CONFIRM else "en"
    q, sep = CONFIRM[lang]
    parts = []
    for m in misread:
        opts = sep.join(f"{c['number']} ({c['item']})" for c in m["candidates"])
        parts.append(CONFIRM_LEAD[lang].format(n=m["read"]) + " " + q.format(opts=opts))
    return " ".join(parts)


def perceive(data: bytes | None, question: str = "", label_text: str | None = None) -> dict:
    """label_text: text the client already read (glasses / phone OCR, or typed from the box); skips the vision model,
    so the label check (registry match, near-number confirmation) also works offline."""
    if label_text and label_text.strip():
        rd = {"ok": True, "text": label_text.strip(), "object": "", "model": "client"}
    elif data:
        rd = read_label(data)
    else:
        rd = {"ok": False, "error": "no image and no label text", "text": "", "object": ""}
    ent = T.resolve(rd.get("text", "")) if rd.get("text") else {"codes": [], "items": [], "matnos": []}
    exact = []
    for m in ent.get("matnos", []):
        exact += [{"item": v["item"], "code": v["code"], "mat_no": v["mat_no"] or v["number"], "via": "material number on label"}
                  for v in T.lookup_matno(m)["data"]]
    for it in ent.get("items", []):
        v = T.exists(it)["data"].get("variant")
        if v:
            exact.append({"item": v["item"], "code": v["code"], "mat_no": v["mat_no"], "via": "item code on label"})
    codes = [c for c in ent.get("codes", []) if not any(e["code"] == c for e in exact)]
    candidates = []
    try:
        from . import gallery
        candidates = gallery.search(data, k=3) if data else []
    except Exception:  # noqa: BLE001  (gallery is optional)
        candidates = []
    misread = misread_numbers(rd.get("text", ""), ent.get("codes", []))
    if misread:
        decision = "confirm"  # a near-miss number on the label: ask before answering on it
    elif exact:
        decision = "exact"
    elif codes:
        decision = "code_only"  # family known, length unknown → ask for length
    elif candidates and candidates[0].get("similarity", 0) >= 0.35:
        decision = "candidates"
    else:
        decision = "unknown"
    return {"label": rd, "exact": exact, "codes": codes, "candidates": candidates, "decision": decision, "misread": misread,
            "label_unread": not rd.get("ok")}


def augment_question(question: str, pv: dict) -> str:
    """Append what was READ on the label (never what was guessed from appearance)."""
    q = question or ""
    if pv.get("exact"):
        # "BS-6,1×300, Mat.-Nr. 2156413": "×300 2156413" without the label was read as one length (3002156413 mm)
        q += " (Label on photo: " + "; ".join(f"{e['item']}, Mat.-Nr. {e['mat_no']}" for e in pv["exact"]) + ")"
    elif pv.get("codes"):
        q += " (Label on photo: " + ", ".join(pv["codes"]) + ")"
    elif not q:
        q = "What product is this?"
    return q.strip()
