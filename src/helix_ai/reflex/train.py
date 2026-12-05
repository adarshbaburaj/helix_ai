"""Reflex R3: distil the Apertus-70B router labels into a small, calibrated, pre-retrieval decision model.

One command, end to end (rerun after new labels arrive; overwrites model, splits and report):
    uv run python -m helix_ai.reflex.train [--encoder laya|bge-m3] [--no-heldout] [--no-bench]

1. load data/reflex/labels.jsonl (70B label valid JSON + allowed enums only), print counts per decision and language
2. drop questions with BGE-M3 cosine >= 0.85 to practice_set/*.jsonl or data/synthetic.jsonl
3. split train / cal / eval by (template, product family) groups, stratified by intent → data/models/reflex/splits.json
4. held-out set: paraphrase / spoken / multilingual variants of eval-split questions (Apertus-8B writes, Apertus-70B
   labels with the same teacher prompt, rule router labels too); also benchmark-filtered
5. frozen Laya-multilingual encoder (mean-pooled) + one LogisticRegression head per decision (C picked on cal),
   one temperature per decision fitted on cal
6. zero-shot Laya baseline + BGE-M3 heads (fallback 4b, same protocol) for the report
7. eval_reflex: metrics, calibration plot, latency / RAM, gate → outputs/reflex_report.md

Weights, embeddings, splits and SFS-derived text stay in data/models/reflex/ (gitignored).
"""
from __future__ import annotations

import argparse
import gc
import json
import time
from collections import Counter

import numpy as np

from .common import (DECISIONS, HEADS_FILE, HELDOUT_FILE, LABELS, MODEL_DIR, PRED_FILE, ROWS_FILE, SPLITS_FILE,
                     Encoder, head_proba, pick_device)
from .data import (SIM_EXCLUDE, build_heldout, embed_cached, grouped_split, label_counts, load_rows,
                   max_sim_to_benchmark)

C_GRID = [0.25, 1.0, 4.0, 16.0]
_ENCODERS: dict = {}


def get_encoder(name: str) -> Encoder:
    if name not in _ENCODERS:
        for k in list(_ENCODERS):  # one big encoder in RAM at a time (16 GB Mac)
            del _ENCODERS[k]
        gc.collect()
        _ENCODERS[name] = Encoder(name, device=pick_device("auto"))
    return _ENCODERS[name]


def fit_temperature(z: np.ndarray, y: np.ndarray) -> float:
    """Scalar T minimising the NLL of softmax(z / T) on the calibration split."""
    if len(y) == 0:
        return 1.0

    def nll(t):
        zz = z / t
        zz = zz - zz.max(axis=1, keepdims=True)
        lp = zz - np.log(np.exp(zz).sum(axis=1, keepdims=True))
        return -lp[np.arange(len(y)), y].mean()
    grid = np.exp(np.linspace(np.log(0.05), np.log(50), 300))
    best = grid[int(np.argmin([nll(t) for t in grid]))]
    fine = np.linspace(best * 0.95, best * 1.05, 41)
    return float(fine[int(np.argmin([nll(t) for t in fine]))])


def train_heads(X: np.ndarray, rows: list[dict], tr: list[int], ca: list[int]) -> dict:
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score, log_loss
    from .common import head_logits
    heads = {}
    for d in DECISIONS:
        y = np.array([r["gold"][d] for r in rows])
        classes = sorted(set(y[tr]), key=LABELS[d].index)
        if len(classes) == 1:
            heads[d] = {"classes": classes, "const": True, "T": 1.0, "C": None}
            continue
        best = None
        for C in C_GRID:
            clf = LogisticRegression(C=C, max_iter=5000, class_weight="balanced")
            clf.fit(X[tr], y[tr])
            pred = clf.predict(X[ca])
            f1 = f1_score(y[ca], pred, average="macro", zero_division=0)
            known = np.isin(y[ca], clf.classes_)
            ll = log_loss(y[ca][known], clf.predict_proba(X[ca][known]), labels=clf.classes_) if known.any() else 0
            key = (round(f1, 4), -ll)
            if best is None or key > best[0]:
                best = (key, C, clf)
        _, C, clf = best
        head = {"classes": [str(c) for c in clf.classes_], "const": False, "C": C, "T": 1.0,
                "coef": clf.coef_.astype(np.float32), "intercept": clf.intercept_.astype(np.float32)}
        known = np.isin(y[ca], clf.classes_)
        idx = {c: k for k, c in enumerate(head["classes"])}
        head["T"] = fit_temperature(head_logits(head, X[ca][known]), np.array([idx[c] for c in y[ca][known]]))
        heads[d] = head
    return heads


def apply_heads(heads: dict, X: np.ndarray, calibrated: bool = True) -> list[dict]:
    out = [{} for _ in range(len(X))]
    for d in DECISIONS:
        p = head_proba(heads[d], X, calibrated)
        for i, k in enumerate(p.argmax(axis=1)):
            out[i][d] = {"label": heads[d]["classes"][k], "prob": float(p[i, k])}
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--encoder", default="laya", choices=["laya", "bge-m3"])
    ap.add_argument("--no-heldout", action="store_true", help="skip generating new held-out variants (uses cached)")
    ap.add_argument("--no-bench", action="store_true", help="skip latency / RAM benchmark in the report")
    ap.add_argument("--concurrency", type=int, default=2)
    a = ap.parse_args(argv)
    t0 = time.time()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    # 1. data
    rows, status = load_rows()
    print(f"labels: {dict(status)}")
    print(json.dumps(label_counts(rows), ensure_ascii=False, indent=1))

    # 2. benchmark exclusion (BGE-M3)
    sims = max_sim_to_benchmark([r["question"] for r in rows], get_encoder)
    for r, s in zip(rows, sims):
        r["max_sim_benchmark"] = round(float(s), 4)
    excluded = [r for r in rows if r["max_sim_benchmark"] >= SIM_EXCLUDE]
    rows = [r for r in rows if r["max_sim_benchmark"] < SIM_EXCLUDE]
    print(f"excluded {len(excluded)} with cosine >= {SIM_EXCLUDE} to benchmark questions; {len(rows)} left")

    # 3. split
    grouped_split(rows)
    print("split:", dict(Counter(r["split"] for r in rows)), "groups:", len({r["group"] for r in rows}))

    # 4. held-out
    ev_rows = [r for r in rows if r["split"] == "eval"]
    if a.no_heldout and not HELDOUT_FILE.exists():
        held = []
    else:
        held = build_heldout(ev_rows, concurrency=a.concurrency) if not a.no_heldout else build_heldout_cached(ev_rows)
    if held:
        hs = max_sim_to_benchmark([h["question"] for h in held], get_encoder)
        n0 = len(held)
        held = [h for h, s in zip(held, hs) if s < SIM_EXCLUDE]
        print(f"held-out: {len(held)} after benchmark exclusion ({n0 - len(held)} dropped)")
    SPLITS_FILE.write_text(json.dumps({
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "sim_exclude": SIM_EXCLUDE,
        "grouping": "template x product family, StratifiedGroupKFold(5, seed 0) by teacher intent: fold0 eval, fold1 cal",
        **{s: sorted(r["id"] for r in rows if r["split"] == s) for s in ("train", "cal", "eval")},
        "heldout": sorted(h["id"] for h in held),
        "excluded_near_benchmark": sorted((r["id"], r["max_sim_benchmark"]) for r in excluded),
        "groups": {s: sorted({r["group"] for r in rows if r["split"] == s}) for s in ("train", "cal", "eval")},
    }, indent=1))

    # 5. student
    allq = [r["question"] for r in rows] + [h["question"] for h in held]
    fitted = {}
    for enc in [a.encoder] + [e for e in ("bge-m3", "laya") if e != a.encoder]:
        t1 = time.time()
        X = embed_cached(enc, allq, get_encoder)
        Xr, Xh = X[: len(rows)], X[len(rows):]
        tr = [i for i, r in enumerate(rows) if r["split"] == "train"]
        ca = [i for i, r in enumerate(rows) if r["split"] == "cal"]
        heads = train_heads(Xr, rows, tr, ca)
        fitted[enc] = {"heads": heads, "Xr": Xr, "Xh": Xh, "secs": time.time() - t1}
        print(f"encoder {enc}: heads trained in {time.time() - t1:.0f} s; "
              + ", ".join(f"{d} C={heads[d].get('C')} T={heads[d]['T']:.2f}" for d in DECISIONS))
    heads = fitted[a.encoder]["heads"]
    import joblib
    joblib.dump({"encoder": a.encoder, "heads": heads, "labels": LABELS, "decisions": DECISIONS,
                 "trained": time.strftime("%Y-%m-%d %H:%M:%S"), "n_train": sum(r["split"] == "train" for r in rows)},
                HEADS_FILE)
    alt = [e for e in fitted if e != a.encoder][0]
    joblib.dump({"encoder": alt, "heads": fitted[alt]["heads"], "labels": LABELS, "decisions": DECISIONS},
                MODEL_DIR / f"reflex_heads_{alt}.joblib")

    # 6. predictions of every system on every row (eval + heldout used in the report; cal for the ECE "before")
    zs_r, zs_h = run_zero_shot(rows, held)
    with ROWS_FILE.open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with PRED_FILE.open("w") as f:
        for part, items, key in (("rows", rows, "Xr"), ("heldout", held, "Xh")):
            preds = {e: (apply_heads(fitted[e]["heads"], fitted[e][key]),
                         apply_heads(fitted[e]["heads"], fitted[e][key], calibrated=False)) for e in fitted}
            zs = zs_r if part == "rows" else zs_h
            for i, r in enumerate(items):
                f.write(json.dumps({"id": r["id"], "split": r["split"], "lang": r["lang"], "question": r["question"],
                                    "style": r.get("style"), "source": r.get("source"),
                                    "seed_category": r.get("seed_category"), "gold": r["gold"], "rule": r["rule"],
                                    "zero_shot": zs.get(r["id"]),
                                    "reflex": preds[a.encoder][0][i], "reflex_uncal": preds[a.encoder][1][i],
                                    f"heads_{alt}": preds[alt][0][i]}, ensure_ascii=False) + "\n")
    print(f"saved {HEADS_FILE} and predictions in {time.time() - t0:.0f} s")
    _ENCODERS.clear()
    gc.collect()

    # 7. report
    from . import eval_reflex
    eval_reflex.main(["--no-bench"] if a.no_bench else [])
    print(f"done in {time.time() - t0:.0f} s")


def build_heldout_cached(ev_rows):
    """Held-out rows from the cache file only (no LLM calls)."""
    from . import data
    real = data.llm.chat_json

    def offline(*_a, **_k):
        raise RuntimeError("offline")
    data.llm.chat_json = offline
    try:
        return build_heldout(ev_rows, concurrency=1)
    finally:
        data.llm.chat_json = real


def run_zero_shot(rows, held) -> tuple[dict, dict]:
    """Zero-shot Laya on eval + held-out (the comparison rows only)."""
    from .zeroshot import zero_shot
    enc = get_encoder("laya")
    t = time.time()
    ev = [r for r in rows if r["split"] == "eval"]
    zr = zero_shot(enc.agent, [r["question"] for r in ev], [r["lang"] for r in ev])
    zh = zero_shot(enc.agent, [h["question"] for h in held], [h["lang"] for h in held])
    print(f"zero-shot Laya on {len(ev) + len(held)} questions in {time.time() - t:.0f} s")
    return {r["id"]: p for r, p in zip(ev, zr)}, {h["id"]: p for h, p in zip(held, zh)}


if __name__ == "__main__":
    main()
