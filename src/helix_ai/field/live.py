"""Live label view ("AR on the laptop screen"): one camera frame -> boxes around each printed SFS label + a product card.

Each frame:
1. RapidOCR, about 0.1-0.3 s for 960 px on CPU.
2. Every text line is matched against the registry: item codes ("BS-6,1x300"), product codes and 7-digit material
   numbers. A number one digit off a registry number gets "did you mean".
3. Lines of one product are merged into one label box.
4. The card text comes from the registry, with src_doc and src_page: what the product is, which substrates it is
   documented for, which it is not, installation values and packing unit. No LLM is involved, so the card can refresh
   with every frame.

Same pattern as the threaded webcam-OCR projects: the video plays at full rate in the browser, OCR runs in the
background, and the overlay shows the last result. Identity comes from printed text only, never from how the part looks.
"""
from __future__ import annotations

import re
import threading
import time
from functools import lru_cache

from ..registry import tools as T
from . import ocr

NUM7 = re.compile(r"(?<!\d)(\d{7})(?!\d)")
CODE_LIKE = re.compile(r"\b[A-Z]{1,6}(?:-[A-Z0-9]{1,6})*-?\d+(?:[,.]\d+)?\s*[xX×]\s*\d{2,4}\b")
SUBSTRATES = ("steel", "timber", "concrete")
PARAM_LABEL = {"rpm_range": "Screwdriver speed", "tool_min_W": "Tool power", "battery_min_V": "Battery",
               "battery_min_Ah": "Battery capacity", "no_impact_tool": "Impact tool", "predrill_tool": "Pre-drill"}


def _first_sentence(s: str | None) -> str:
    s = (s or "").strip()
    m = re.match(r"(.+?[.!?])(\s|$)", s)
    return (m.group(1) if m else s)[:220]


@lru_cache(maxsize=512)
def card(code: str) -> dict:
    """Registry facts for one product code (cached: the registry does not change while the server runs)."""
    lc = T.lookup_code(code)["data"]
    p = lc.get("product") or {}
    documented = lc.get("substrates") or []
    params = []
    for r in T.install_params(code)["data"]:
        if r["param"] in PARAM_LABEL and not any((x["param"], x["substrate"]) == (r["param"], r["substrate"]) for x in params):
            params.append({"param": r["param"], "label": PARAM_LABEL[r["param"]], "value": r["raw"] or f"{r['value']} {r['unit'] or ''}",
                           "substrate": r["substrate"], "src_doc": r["src_doc"], "src_page": r["src_page"]})
    return {"code": code, "family": p.get("family"), "summary": _first_sentence(p.get("description")),
            "description": (p.get("description") or "")[:600],
            "coating": p.get("coating"), "material": p.get("material"),
            "use_on": [s for s in documented if s != "critical"],
            "not_documented_on": [s for s in SUBSTRATES if s not in documented],
            "params": params[:6], "n_variants": lc.get("n_variants", 0),
            "src_doc": p.get("src_doc"), "src_page": 1 if p.get("src_doc") else None}


def _union(boxes: list[list[float]]) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _near(a: list[float], b: list[float]) -> bool:
    """Two text boxes of one label: overlapping horizontally and at most ~1.5 line heights apart vertically."""
    gap = 1.5 * max(a[3] - a[1], b[3] - b[1], 0.04)
    return not (a[2] < b[0] - 0.05 or b[2] < a[0] - 0.05) and (b[1] - a[3] < gap and a[1] - b[3] < gap)


def _line_hits(text: str) -> dict:
    """Registry matches in ONE OCR line: {'items': [variant], 'codes': [code], 'numbers': [...], 'unknown': str|None}"""
    ent = T.resolve(text)
    items, codes, numbers = [], list(ent.get("codes", [])), []
    for it in ent.get("items", []):
        v = T.exists(it)["data"].get("variant")
        if v:
            items.append(v)
    for n in dict.fromkeys(NUM7.findall(text)):
        hits = T.lookup_matno(n)["data"] if T.known_number(n) else []
        if hits:
            numbers.append({"number": n, "status": "known", "items": [{"item": h["item"], "code": h["code"]} for h in hits]})
        else:
            near = T.near_numbers(n, 1)
            numbers.append({"number": n, "status": "near" if near else "unknown",
                            "candidates": [{"number": c["number"], "item": c["item"], "code": c["code"]} for c in near[:3]]})
    unknown = None
    if not items and not codes and not numbers:
        m = CODE_LIKE.search(text.upper())
        if m:  # report it as printed, not upper-cased
            m = re.search(re.escape(m.group(0)), text, re.I) or m
        unknown = m.group(0) if m else None
    return {"items": items, "codes": codes, "numbers": numbers, "unknown": unknown}


def scan(jpeg: bytes, max_side: int = 960) -> dict:
    t0 = time.perf_counter()
    rd = ocr.read(jpeg, max_side=max_side)
    t_ocr = time.perf_counter() - t0
    out = labels_from_ocr(rd)
    try:  # laptop camera: the video plays in the browser, which blurs these boxes (glasses frames arrive blurred)
        import cv2
        import numpy as np
        from ..vision import faces
        arr = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        face_boxes = [[round(v, 4) for v in faces._pad(b)] for b in faces.detect(arr)] if arr is not None else []
    except Exception:  # noqa: BLE001
        face_boxes = []
    return {"labels": out, "faces": face_boxes, "n_text": len(rd.get("lines", [])), "ocr_ok": rd.get("ok", False),
            "t_ocr_s": round(t_ocr, 3), "t_total_s": round(time.perf_counter() - t0, 3)}


def labels_from_ocr(rd: dict) -> list[dict]:
    """Label boxes + registry cards from an OCR result that has line boxes (ocr.read). Also used for clicked photos."""
    lines = []
    for ln in rd.get("lines", []):
        h = _line_hits(ln["text"])
        if h["items"] or h["codes"] or h["numbers"] or h["unknown"]:
            lines.append({**ln, **h})
    # group lines into labels: item/code lines anchor a label; number lines join the nearest anchor (same product first)
    labels: list[dict] = []
    for ln in sorted(lines, key=lambda x: (not (x["items"] or x["codes"]), x["box"][1])):
        codes = {v["code"] for v in ln["items"]} | set(ln["codes"]) | \
                {i["code"] for n in ln["numbers"] for i in n.get("items", []) + n.get("candidates", [])}
        home = next((L for L in labels if _near(L["box"], ln["box"]) and (not codes or not L["codes"] or codes & L["codes"])), None)
        if home is None:
            home = {"box": ln["box"], "lines": [], "codes": set(), "items": [], "numbers": [], "unknown": []}
            labels.append(home)
        home["lines"].append(ln["text"])
        home["box"] = _union([home["box"], ln["box"]])
        home["codes"] |= {v["code"] for v in ln["items"]} | set(ln["codes"]) | \
            {i["code"] for n in ln["numbers"] if n["status"] == "known" for i in n["items"]}
        home["items"] += [v for v in ln["items"] if v["item"] not in {x["item"] for x in home["items"]}]
        home["numbers"] += ln["numbers"]
        if ln["unknown"]:
            home["unknown"].append(ln["unknown"])
    out = []
    for L in labels:
        known = [n for n in L["numbers"] if n["status"] == "known"]
        near = [n for n in L["numbers"] if n["status"] == "near"]
        item = L["items"][0] if L["items"] else None
        L["unknown"] += [n["number"] for n in L["numbers"] if n["status"] == "unknown"]
        if not item and known:  # material number alone identifies the exact item
            v = T.exists(known[0]["items"][0]["item"])["data"].get("variant")
            item = v or None
        # status: confirmed = item and number agree (or one of them alone, unambiguous); check = near-miss or conflict
        conflict = bool(item and known and not any(i["item"] == item["item"] for n in known for i in n["items"]))
        if near or conflict:
            status = "check"
        elif item:
            status = "confirmed"
        elif L["codes"]:
            status = "family"  # product code read, length not
        else:
            status = "unknown"
        code = (item or {}).get("code") or (sorted(L["codes"])[0] if L["codes"] else None)
        if item:  # "did you mean": only the number of the item printed on the same label, when it is a candidate
            for n in near:
                own = [c for c in n["candidates"] if c["number"] == item.get("mat_no")]
                n["candidates"] = own or n["candidates"]
        out.append({"box": [round(x, 4) for x in L["box"]], "status": status, "lines": L["lines"],
                    "item": (item or {}).get("item"), "code": code, "mat_no": (item or {}).get("mat_no"),
                    "packing_unit": (item or {}).get("packing_unit"), "length_mm": (item or {}).get("length_mm"),
                    "item_src": {"doc": item["src_doc"], "page": item["src_page"]} if item else None,
                    "near": [{"read": n["number"], "candidates": n["candidates"]} for n in near],
                    "unknown": L["unknown"], "card": card(code) if code else None})
    return out


# latest glasses frame scanned once, whoever asks (several dashboards share one result)
_glock = threading.Lock()
_gcache: dict = {"n": -1, "res": None, "jpeg": None}


def scan_glasses(frame: dict) -> dict:
    with _glock:
        if frame.get("n") != _gcache["n"] and frame.get("jpeg"):
            _gcache.update(n=frame["n"], res=scan(frame["jpeg"]), jpeg=frame["jpeg"])
        res = dict(_gcache["res"] or {"labels": []})
    res.update(frame_n=frame.get("n"), frame_age_s=round(time.time() - frame.get("ts", 0), 1) if frame.get("ts") else None)
    return res


def glasses_jpeg() -> bytes | None:
    """The frame the last glasses result belongs to, so the boxes sit exactly on it."""
    return _gcache["jpeg"]
