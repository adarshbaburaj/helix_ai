"""Open-weights OCR for field photos: RapidOCR (PaddleOCR detection + recognition models on ONNX Runtime, Apache-2.0).

Runs on CPU in ~0.5 s per photo, no network. Returns the printed text only; product identity is decided by the registry
(vision.perceive with label_text), never by how the part looks.
"""
from __future__ import annotations

import io
import threading
import time

_engine = None
_lock = threading.Lock()


def _get():
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _engine = RapidOCR()
    return _engine


def available() -> bool:
    try:
        _get()
        return True
    except Exception:  # noqa: BLE001
        return False


def read(data: bytes, max_side: int = 1600) -> dict:
    """{'ok', 'text' (one line per detected text box, top to bottom), 'lines': [{'text','score'}], 'latency_s'}"""
    t0 = time.perf_counter()
    try:
        from PIL import Image, ImageOps
        import numpy as np
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        img.thumbnail((max_side, max_side))
        res, _ = _get()(np.asarray(img))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": repr(e)[:200], "text": "", "lines": [], "latency_s": round(time.perf_counter() - t0, 3)}
    boxes = sorted(res or [], key=lambda r: (min(p[1] for p in r[0]), min(p[0] for p in r[0])))
    W, H = img.size  # box in 0..1 of the (EXIF-rotated) photo, for the label highlight in the UI
    lines = [{"text": r[1], "score": round(float(r[2]), 3),
              "box": [round(min(p[0] for p in r[0]) / W, 4), round(min(p[1] for p in r[0]) / H, 4),
                      round(max(p[0] for p in r[0]) / W, 4), round(max(p[1] for p in r[0]) / H, 4)]}
             for r in boxes if float(r[2]) >= 0.5]
    return {"ok": True, "text": "\n".join(x["text"] for x in lines), "lines": lines, "engine": "rapidocr-onnxruntime",
            "latency_s": round(time.perf_counter() - t0, 3)}
