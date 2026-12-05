"""Reflex inference: frozen Laya-multilingual encoder + calibrated heads. Load once, reuse.

    from helix_ai.reflex.predict import predict
    predict("Passt die Tülle auf unsere Schraube?")
    -> {"intent": {"label": "ask_back_needed", "prob": 0.81}, "needs_clarification": {...}, "missing_slot": {...},
        "risk_structural": {...}, "has_product_code": {...},
        "route": {"label": "system0", "derived": true}, "latency_ms": 23.4}
route is not learned: common.route_of() computes it from the four learned decisions.

CLI:   uv run python -m helix_ai.reflex.predict "Passt die Tülle auf unsere Schraube?" [--device cpu|mps]
Bench: uv run python -m helix_ai.reflex.predict --bench 200 --device cpu   (JSON: latency p50/p95, peak RAM)

`lang` is accepted for interface stability; the multilingual encoder does not need it (it is echoed back).
Product codes are never predicted here: `products` only says whether the question names one.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np

from .common import DECISIONS, HEADS_FILE, PRED_FILE, Encoder, head_proba, pick_device, route_of


class Reflex:
    def __init__(self, device: str | None = None, heads_file=HEADS_FILE):
        import joblib
        t = time.perf_counter()
        bundle = joblib.load(heads_file)
        self.heads, self.encoder_name = bundle["heads"], bundle["encoder"]
        self.device = pick_device(device or "cpu")
        self.enc = Encoder(self.encoder_name, device=self.device)
        self.load_s = time.perf_counter() - t
        self.predict("warm-up")

    def predict(self, question: str, lang: str | None = None) -> dict:
        t = time.perf_counter()
        x = self.enc.embed([question])
        out = {}
        for d in DECISIONS:
            p = head_proba(self.heads[d], x)[0]
            k = int(np.argmax(p))
            out[d] = {"label": self.heads[d]["classes"][k], "prob": round(float(p[k]), 4)}
        out["route"] = {"label": route_of({d: out[d]["label"] for d in DECISIONS}), "derived": True}
        out["latency_ms"] = round((time.perf_counter() - t) * 1000, 2)
        if lang:
            out["lang"] = lang
        return out


_R: dict[str, Reflex] = {}


def get(device: str | None = None) -> Reflex:
    key = device or "cpu"
    if key not in _R:
        _R[key] = Reflex(device)
    return _R[key]


def predict(question: str, lang: str | None = None, device: str | None = None) -> dict:
    return get(device).predict(question, lang)


def _bench(n: int, device: str) -> dict:
    import resource
    qs = []
    if PRED_FILE.exists():
        qs = [json.loads(l)["question"] for l in PRED_FILE.open()]
        qs = [q for q in qs if q]
    qs = (qs or ["Passt die Tülle auf unsere Schraube?"]) * (n // max(1, len(qs)) + 1)
    r = Reflex(device)
    for q in qs[:10]:  # warm-up (MPS kernels)
        r.predict(q)
    lat = [r.predict(q)["latency_ms"] for q in qs[:n]]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = rss / 1e6 if sys.platform == "darwin" else rss / 1e3  # bytes on macOS, KiB on Linux
    return {"device": r.device, "n": len(lat), "p50_ms": round(float(np.percentile(lat, 50)), 2),
            "p95_ms": round(float(np.percentile(lat, 95)), 2), "mean_ms": round(float(np.mean(lat)), 2),
            "load_s": round(r.load_s, 2), "peak_rss_mb": round(rss_mb, 1), "encoder": r.encoder_name}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--lang")
    ap.add_argument("--device", default="cpu", help="cpu | mps | auto")
    ap.add_argument("--bench", type=int, default=0, help="time N single queries, print JSON")
    a = ap.parse_args(argv)
    if a.bench:
        print(json.dumps(_bench(a.bench, a.device)))
        return
    if not a.question:
        ap.error("question required")
    print(json.dumps(predict(a.question, a.lang, a.device), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
