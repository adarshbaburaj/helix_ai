"""Reflex v2: distil template / gold labels into a small, calibrated, pre-retrieval decision model.

One command, end to end (rerun after new labels arrive; overwrites model, splits and report):
    uv run python -m helix_ai.reflex.train [--no-bench] [--no-teachers]

1. label pool (data_v2): template seeds, inherited 8B variants, page questions labelled by Apertus-70B-thinking (new
   prompt) or by hand (gold40.jsonl). Counts per decision / language / label source are printed.
2. drop questions with BGE-M3 cosine >= 0.85 to practice_set/*.jsonl or data/synthetic.jsonl (and variants of them)
3. stable group split (template x product family) → data/models/reflex/splits.json
   scored sets: gold_eval = eval-split template seeds + gold40; heldout = eval-split variants (spoken / paraphrase /
   multilingual, label inherited from a gold seed). Eval-split page questions without a hand label are not used.
4. frozen encoder + one LogisticRegression head per decision (C picked on cal) + one temperature per decision (cal).
   Pre-declared comparison: Laya-multilingual vs BGE-M3; the encoder is chosen by mean macro-F1 on cal, never eval.
5. comparison rows on the scored sets: 70B old prompt, 70B-thinking new prompt, rule router, zero-shot Laya
6. eval_reflex → outputs/reflex_report.md
Weights, embeddings, splits and SFS-derived text stay in data/models/reflex/ (gitignored).
"""
from __future__ import annotations

import argparse
import gc
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .common import (DECISIONS, HEADS_FILE, LABELS, MODEL_DIR, PRED_FILE, REFLEX_DATA, ROWS_FILE, SPLITS_FILE,
                     Encoder, head_logits, head_proba, pick_device, rule_decisions, teacher_decisions, teacher_valid)
from .data import SIM_EXCLUDE, embed_cached, max_sim_to_benchmark

C_GRID = [0.25, 1.0, 4.0, 16.0]
ENCODERS = ["laya", "bge-m3"]
OLD_TEACHER_FILE = REFLEX_DATA / "v2_teacher_oldprompt.jsonl"
FRESH_FILE = REFLEX_DATA / "fresh20.jsonl"  # v2.1: 20 hand-written test questions (needs_clarification, missing_slot)
CTR_SIM = 0.92  # v2.1 contrastive rows this close (BGE-M3 cosine) to any scored eval item are dropped


def _unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def fresh_rows() -> list[dict]:
    out = []
    for k, d in enumerate(_jsonl(FRESH_FILE)):
        if not (d.get("question") or "").strip():
            continue
        assert d["needs_clarification"] in LABELS["needs_clarification"], d
        assert d["missing_slot"] in LABELS["missing_slot"], d
        out.append({"id": f"fresh{k + 1:02d}", "question": d["question"].strip(), "lang": d.get("lang") or "?",
                    "set": "fresh20", "split": "fresh20", "label_src": "fresh20", "source": "fresh20",
                    "gold": {"needs_clarification": d["needs_clarification"], "missing_slot": d["missing_slot"]}})
    return out
_ENC: dict = {}


def get_encoder(name: str) -> Encoder:
    if name not in _ENC:
        _ENC.clear()  # one big encoder in RAM at a time (16 GB Mac)
        gc.collect()
        _ENC[name] = Encoder(name, device=pick_device("auto"))
    return _ENC[name]


def fit_temperature(z: np.ndarray, y: np.ndarray) -> float:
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


def train_heads(X, rows, tr, ca) -> tuple[dict, float]:
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score, log_loss
    heads, f1s = {}, []
    for d in DECISIONS:
        y = np.array([r["gold"][d] for r in rows])
        classes = sorted(set(y[tr]), key=LABELS[d].index)
        if len(classes) == 1:
            heads[d] = {"classes": classes, "const": True, "T": 1.0, "C": None}
            continue
        best = None
        for C in C_GRID:
            clf = LogisticRegression(C=C, max_iter=5000, class_weight="balanced").fit(X[tr], y[tr])
            f1 = f1_score(y[ca], clf.predict(X[ca]), average="macro", zero_division=0)
            known = np.isin(y[ca], clf.classes_)
            ll = log_loss(y[ca][known], clf.predict_proba(X[ca][known]), labels=clf.classes_) if known.any() else 0
            if best is None or (round(f1, 4), -ll) > best[0]:
                best = ((round(f1, 4), -ll), C, clf)
        (f1, _), C, clf = best
        f1s.append(f1)
        head = {"classes": [str(c) for c in clf.classes_], "const": False, "C": C, "T": 1.0,
                "coef": clf.coef_.astype(np.float32), "intercept": clf.intercept_.astype(np.float32)}
        known = np.isin(y[ca], clf.classes_)
        idx = {c: k for k, c in enumerate(head["classes"])}
        head["T"] = fit_temperature(head_logits(head, X[ca][known]), np.array([idx[c] for c in y[ca][known]]))
        heads[d] = head
    return heads, float(np.mean(f1s))


def apply_heads(heads, X, calibrated=True) -> list[dict]:
    out = [{} for _ in range(len(X))]
    for d in DECISIONS:
        p = head_proba(heads[d], X, calibrated)
        for i, k in enumerate(p.argmax(axis=1)):
            out[i][d] = {"label": heads[d]["classes"][k], "prob": float(p[i, k])}
    return out


# ------------------------------------------------------------------ comparison rows

def _jsonl(path):
    return [json.loads(l) for l in path.open()] if path.exists() else []


def rule_labels(items) -> dict:
    """Stored rule label where the v1 job stored one, else the current rule router."""
    from ..engine.router import route
    from .build import LFILE
    stored = {d["id"]: d["rule"] for d in _jsonl(LFILE)}
    out = {}
    for r in items:
        if r["id"] in stored:
            out[r["id"]] = rule_decisions(stored[r["id"]])
        else:
            ro = route(r["question"])
            out[r["id"]] = rule_decisions({"intent": ro.intent, "codes": ro.ent["codes"], "matnos": ro.ent["matnos"],
                                           "items": ro.ent.get("items") or [], "substrate": ro.ent["substrate"],
                                           "missing": ro.missing})
    return out


def old_teacher_labels(items, concurrency=3) -> dict:
    """Apertus-70B with the OLD prompt (build.TEACHER), mapped to v2. Reuses labels.jsonl; new ids → own file."""
    from .build import LFILE, teacher_label
    have = {d["id"]: d["teacher"] for d in _jsonl(LFILE)}
    have.update({d["id"]: d["teacher"] for d in _jsonl(OLD_TEACHER_FILE)})
    todo = [r for r in items if r["id"] not in have]
    if todo:
        print(f"old-prompt teacher: labelling {len(todo)}", flush=True)

        def work(r):
            try:
                return {"id": r["id"], "question": r["question"], "teacher": teacher_label(r["question"])[0]}
            except Exception as e:  # noqa: BLE001
                print("old teacher error:", repr(e)[:120], flush=True)
                return None
        with ThreadPoolExecutor(max_workers=concurrency) as ex, OLD_TEACHER_FILE.open("a") as f:
            for rec in ex.map(work, todo):
                if rec:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    have[rec["id"]] = rec["teacher"]
    out = {}
    for r in items:
        t, _ = teacher_valid(have.get(r["id"]))
        out[r["id"]] = teacher_decisions(t) if t else None
    return out


def new_teacher_labels(items, concurrency=4) -> dict:
    from . import teacher_v2
    got = teacher_v2.run([{"id": r["id"], "question": r["question"]} for r in items], concurrency)
    return {r["id"]: (got.get(r["id"]) or {}).get("label") for r in items}


def zero_shot_labels(items) -> dict:
    from .zeroshot import zero_shot
    enc = get_encoder("laya")
    z = zero_shot(enc.agent, [r["question"] for r in items], [r["lang"] for r in items])
    return {r["id"]: p for r, p in zip(items, z)}


# ------------------------------------------------------------------ main

def main(argv=None) -> None:
    from . import data_v2
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-bench", action="store_true")
    ap.add_argument("--no-teachers", action="store_true", help="skip 70B comparison rows (no gateway calls)")
    ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args(argv)
    t0 = time.time()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    rows = data_v2.pool()
    rows = list({r["id"]: r for r in rows}.values())
    print(f"pool: {len(rows)} labelled; label sources {dict(Counter(r['label_src'] for r in rows))}")
    for d in DECISIONS:
        print(f"  {d}: {dict(Counter(r['gold'][d] for r in rows).most_common())}")
    print(f"  languages: {dict(Counter(r['lang'] for r in rows).most_common())}")

    sims = max_sim_to_benchmark([r["question"] for r in rows], get_encoder)
    for r, s in zip(rows, sims):
        r["max_sim_benchmark"] = round(float(s), 4)
    bad = {r["id"] for r in rows if r["max_sim_benchmark"] >= SIM_EXCLUDE}
    excluded = [r for r in rows if r["id"] in bad or r.get("parent") in bad]
    rows = [r for r in rows if r["id"] not in bad and r.get("parent") not in bad]
    print(f"excluded {len(excluded)} (cosine >= {SIM_EXCLUDE} to benchmark questions, or a variant of one); "
          f"{len(rows)} left")

    for r in rows:
        if r["split"] == "eval":
            r["set"] = ("gold_eval" if r["label_src"] in ("template", "gold40") else
                        "heldout" if r["label_src"] == "inherited" else "unused")
        else:
            r["set"] = r["split"]
    rows = [r for r in rows if r["set"] != "unused"]
    # v2.1 leakage guard: contrastive training rows must not copy or paraphrase a scored eval item
    v21 = [r for r in rows if r.get("source") in ("template_v21", "variant_v21")]
    ev = [r for r in rows if r["set"] in ("gold_eval", "heldout")]
    ctr_dropped = []
    if v21 and ev:
        a_ = _unit(embed_cached("bge-m3", [r["question"] for r in v21], get_encoder))
        b_ = _unit(embed_cached("bge-m3", [r["question"] for r in ev], get_encoder))
        sim = (a_ @ b_.T).max(1)
        bad21 = {r["id"] for r, x in zip(v21, sim) if x >= CTR_SIM}
        ctr_dropped = sorted((r["id"], round(float(x), 4)) for r, x in zip(v21, sim)
                             if r["id"] in bad21 or r.get("parent") in bad21)
        rows = [r for r in rows if r["id"] not in bad21 and r.get("parent") not in bad21]
        print(f"v2.1 contrastive rows: {len(v21)}, dropped {len(ctr_dropped)} (cosine >= {CTR_SIM} to an eval item); "
              f"max cosine to eval {float(sim.max()):.3f}")
    print("sets:", dict(Counter(r["set"] for r in rows)))
    SPLITS_FILE.write_text(json.dumps({
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "sim_exclude": SIM_EXCLUDE,
        "grouping": "template x product family; stable sha1(group) % 100: <20 eval, <40 cal, else train",
        **{s: sorted(r["id"] for r in rows if r["set"] == s) for s in ("train", "cal", "gold_eval", "heldout")},
        "excluded_near_benchmark": sorted((r["id"], r["max_sim_benchmark"]) for r in excluded),
        "v21_ctr_dropped_near_eval": ctr_dropped, "v21_ctr_sim": CTR_SIM,
        "v21_ctr_rows": sum(r.get("source") in ("template_v21", "variant_v21") for r in rows),
        "groups": {s: sorted({r["group"] for r in rows if r["split"] == s}) for s in ("train", "cal", "eval")},
    }, indent=1))

    tr = [i for i, r in enumerate(rows) if r["set"] == "train"]
    ca = [i for i, r in enumerate(rows) if r["set"] == "cal"]
    qs = [r["question"] for r in rows]
    fitted = {}
    for enc in ENCODERS:
        t1 = time.time()
        X = embed_cached(enc, qs, get_encoder)
        heads, f1 = train_heads(X, rows, tr, ca)
        fitted[enc] = {"heads": heads, "X": X, "cal_f1": f1}
        print(f"encoder {enc}: cal mean macro-F1 {f1:.3f} ({time.time() - t1:.0f} s); "
              + ", ".join(f"{d} C={heads[d].get('C')} T={heads[d]['T']:.2f}" for d in DECISIONS))
    best = max(ENCODERS, key=lambda e: (round(fitted[e]["cal_f1"], 3), e == "laya"))
    alt = [e for e in ENCODERS if e != best][0]
    print(f"chosen on cal: {best}")
    import joblib
    meta = {"labels": LABELS, "decisions": DECISIONS, "trained": time.strftime("%Y-%m-%d %H:%M:%S"),
            "n_train": len(tr), "cal_f1": {e: fitted[e]["cal_f1"] for e in ENCODERS}}
    joblib.dump({"encoder": best, "heads": fitted[best]["heads"], **meta}, HEADS_FILE)
    joblib.dump({"encoder": alt, "heads": fitted[alt]["heads"], **meta}, MODEL_DIR / f"reflex_heads_{alt}.joblib")

    fresh = fresh_rows()
    if fresh:
        Xf = {e: embed_cached(e, [r["question"] for r in fresh], get_encoder) for e in ENCODERS}
        print(f"fresh20: {len(fresh)} hand-written test questions")
    scored = [r for r in rows if r["set"] in ("gold_eval", "heldout")]
    cmp = {"rule": rule_labels(scored), "zero_shot": zero_shot_labels(scored)}
    _ENC.clear()
    gc.collect()
    if not a.no_teachers:
        cmp["teacher_old"] = old_teacher_labels(scored, a.concurrency)
        cmp["teacher_new"] = new_teacher_labels(scored, a.concurrency)

    with ROWS_FILE.open("w") as f:
        for r in rows:
            f.write(json.dumps({k: v for k, v in r.items()}, ensure_ascii=False) + "\n")
    idx = {r["id"]: i for i, r in enumerate(rows)}
    keep = [r for r in rows if r["set"] != "train"]
    ids = [idx[r["id"]] for r in keep]
    P = {e: (apply_heads(fitted[e]["heads"], fitted[e]["X"][ids]),
             apply_heads(fitted[e]["heads"], fitted[e]["X"][ids], calibrated=False)) for e in ENCODERS}
    with PRED_FILE.open("w") as f:
        for k, r in enumerate(keep):
            rec = {"id": r["id"], "set": r["set"], "split": r["split"], "lang": r["lang"], "question": r["question"],
                   "style": r.get("style"), "source": r.get("source"), "template": r.get("template"),
                   "label_src": r["label_src"], "gold": r["gold"],
                   "reflex": P[best][0][k], "reflex_uncal": P[best][1][k], f"heads_{alt}": P[alt][0][k]}
            for name, m in cmp.items():
                rec[name] = m.get(r["id"])
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if fresh:
            rule_f = rule_labels(fresh)
            Pf = {e: (apply_heads(fitted[e]["heads"], Xf[e]), apply_heads(fitted[e]["heads"], Xf[e], calibrated=False))
                  for e in ENCODERS}
            for k, r in enumerate(fresh):
                f.write(json.dumps({"id": r["id"], "set": "fresh20", "split": "fresh20", "lang": r["lang"],
                                    "question": r["question"], "style": None, "source": "fresh20",
                                    "template": None, "label_src": "fresh20", "gold": r["gold"],
                                    "reflex": Pf[best][0][k], "reflex_uncal": Pf[best][1][k],
                                    f"heads_{alt}": Pf[alt][0][k], "rule": rule_f[r["id"]]},
                                   ensure_ascii=False) + "\n")
    print(f"saved {HEADS_FILE} ({best}) and predictions in {time.time() - t0:.0f} s")

    from . import eval_reflex
    eval_reflex.main(["--no-bench"] if a.no_bench else [])
    print(f"done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
