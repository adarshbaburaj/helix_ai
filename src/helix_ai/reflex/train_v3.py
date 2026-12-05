"""Reflex v3: v2.1 heads + deterministic slot flags, combined with a slot rule (needs_clarification / missing_slot only).

    uv run python -m helix_ai.reflex.train_v3            # train on train, choose on cal, report cal + gold, save
    uv run python -m helix_ai.reflex.train_v3 --predict in.jsonl out.jsonl   # frozen model on a new file (no scoring)

Same rows / splits / BGE-M3 embeddings as v2.1 (data/models/reflex/rows.jsonl). Only train / cal / gold_eval are read;
held-out and any other set are not scored here.

Model A: features = [BGE-M3 embedding, w · slots.flags()] (8 flags from slots.extract), one LogisticRegression head for
needs_clarification and one for missing_slot; C and w chosen on cal (macro-F1), temperature fitted on cal.
(Model B, a SetFit fine-tune, was not run.)

Combination rule (final v3 output):
    needs_clarification = yes  iff  intent requires a slot (v2.1 intent head ∈ SLOT_INTENTS)
                                AND the slot the question needs (v3 missing_slot head, best non-'none' class)
                                    is NOT found by slots.extract
                                AND the v3 needs_clarification head says yes
    missing_slot = that slot if yes, else none.
intent, risk_structural (incl. policy_refusal) and has_product_code stay the v2.1 heads, untouched.
The nc head's temperature is refitted on the cal items the rule leaves to the model. Confidence of a rule override ('no' because the intent needs no slot / the extractor found it) is the smoothed
accuracy of such overrides on cal, so ECE stays honest.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter

import numpy as np

from .common import HEADS_FILE, LABELS, MODEL_DIR, ROWS_FILE, SLOTS_V2, ece, head_proba
from .data import embed_cached
from .slots import FLAG_NAMES, extract
from .train import C_GRID, fit_temperature, get_encoder, rule_labels

V3_FILE = MODEL_DIR / "reflex_v3.joblib"
V3_METRICS = MODEL_DIR / "reflex_v3_metrics.json"
W_GRID = [0.0, 0.25, 0.5, 1.0, 2.0]
SLOT_INTENTS = {"ask_back_needed", "lookup", "select", "install"}
REAL_SLOTS = [s for s in SLOTS_V2 if s != "none"]
V21_SOURCES = {"template_v21", "variant_v21"}


def feats(X: np.ndarray, flags: np.ndarray, w: float) -> np.ndarray:
    return np.hstack([X, w * flags]).astype(np.float32)


def fit_head(Xtr, ytr, Xca, yca, classes_order):
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score, log_loss
    best = None
    for C in C_GRID:
        clf = LogisticRegression(C=C, max_iter=5000, class_weight="balanced").fit(Xtr, ytr)
        f1 = f1_score(yca, clf.predict(Xca), average="macro", zero_division=0)
        known = np.isin(yca, clf.classes_)
        ll = log_loss(yca[known], clf.predict_proba(Xca[known]), labels=clf.classes_)
        if best is None or (round(f1, 4), -ll) > best[0]:
            best = ((round(f1, 4), -ll), C, clf)
    (f1, _), C, clf = best
    head = {"classes": [str(c) for c in clf.classes_], "const": False, "C": C, "T": 1.0,
            "coef": clf.coef_.astype(np.float32), "intercept": clf.intercept_.astype(np.float32)}
    known = np.isin(yca, clf.classes_)
    idx = {c: k for k, c in enumerate(head["classes"])}
    from .common import head_logits
    head["T"] = fit_temperature(head_logits(head, Xca[known]), np.array([idx[c] for c in yca[known]]))
    return head, f1


def combine(p_nc: np.ndarray, p_slot: np.ndarray, slot_classes: list[str], intents: list[str], slots: list,
            override_conf: float, use_rule: bool = True) -> list[dict]:
    """p_nc: (n, 2) calibrated over ['no', 'yes'] order of the nc head classes (already reordered)."""
    out = []
    real = [k for k, c in enumerate(slot_classes) if c != "none"]
    for i in range(len(p_nc)):
        py = float(p_nc[i, 1])
        need = slot_classes[max(real, key=lambda k: p_slot[i, k])]
        model_yes = py >= 0.5
        if not use_rule:
            yes, conf, why = model_yes, max(py, 1 - py), "model"
            ms = slot_classes[int(np.argmax(p_slot[i]))] if yes else "none"
            ms = ms if ms != "none" else need if yes else "none"
        else:
            intent_ok = intents[i] in SLOT_INTENTS
            found = slots[i].has(need)
            yes = model_yes and intent_ok and not found
            if model_yes and not yes:
                conf, why = override_conf, ("slot_found" if intent_ok else "intent_needs_no_slot")
            else:
                conf, why = max(py, 1 - py), "model"
            ms = need if yes else "none"
        out.append({"needs_clarification": "yes" if yes else "no", "missing_slot": ms, "conf": conf, "why": why,
                    "need": need})
    return out


def scores(pred: list[dict], gold: list[dict]) -> dict:
    nc = np.array([p["needs_clarification"] == g["needs_clarification"] for p, g in zip(pred, gold)], float)
    ms = np.array([p["missing_slot"] == g["missing_slot"] for p, g in zip(pred, gold)], float)
    conf = np.array([p.get("conf", np.nan) for p in pred], float)
    yes_g = np.array([g["needs_clarification"] == "yes" for g in gold])
    yes_p = np.array([p["needs_clarification"] == "yes" for p in pred])
    return {"n": len(gold), "nc_acc": float(nc.mean()), "missing_slot_acc": float(ms.mean()),
            "nc_ece": None if np.isnan(conf).any() else ece(conf, nc),
            "nc_recall_yes": float((yes_p & yes_g).sum() / max(1, yes_g.sum())),
            "nc_precision_yes": float((yes_p & yes_g).sum() / max(1, yes_p.sum())), "n_yes_gold": int(yes_g.sum())}


def v21_preds(bundle, X, ids_rows) -> list[dict]:
    out = []
    pn = head_proba(bundle["heads"]["needs_clarification"], X)
    ps = head_proba(bundle["heads"]["missing_slot"], X)
    cn, cs = bundle["heads"]["needs_clarification"]["classes"], bundle["heads"]["missing_slot"]["classes"]
    for i in range(len(X)):
        k = int(np.argmax(pn[i]))
        out.append({"needs_clarification": cn[k], "missing_slot": cs[int(np.argmax(ps[i]))], "conf": float(pn[i, k])})
    return out


def refit_v2(X, rows, tr, ca) -> dict:
    """v2 reproduced: same encoder / split, train rows WITHOUT the v2.1 contrastive rows (C, T on cal)."""
    tr2 = [i for i in tr if rows[i].get("source") not in V21_SOURCES]
    ca2 = [i for i in ca if rows[i].get("source") not in V21_SOURCES]
    heads = {}
    for d in ("needs_clarification", "missing_slot"):
        y = np.array([r["gold"][d] for r in rows])
        heads[d], _ = fit_head(X[tr2], y[tr2], X[ca2], y[ca2], LABELS[d])
    return {"heads": heads}


def _nc_order(head, p):
    return p[:, [head["classes"].index("no"), head["classes"].index("yes")]]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predict", nargs=2, metavar=("IN", "OUT"))
    a = ap.parse_args(argv)
    if a.predict:
        return predict_file(*a.predict)
    import joblib
    t0 = time.time()
    rows = [json.loads(l) for l in ROWS_FILE.open()]
    qs = [r["question"] for r in rows]
    X = embed_cached("bge-m3", qs, get_encoder)
    S = [extract(q) for q in qs]
    F = np.array([s.flags() for s in S], np.float32)
    tr = [i for i, r in enumerate(rows) if r["set"] == "train"]
    ca = [i for i, r in enumerate(rows) if r["set"] == "cal"]
    go = [i for i, r in enumerate(rows) if r["set"] == "gold_eval"]
    print(f"rows: train {len(tr)}, cal {len(ca)}, gold {len(go)} (held-out not used); flags {FLAG_NAMES}")
    print("flag rate train:", dict(zip(FLAG_NAMES, F[tr].mean(0).round(2))))
    v21 = joblib.load(HEADS_FILE)
    assert v21["encoder"] == "bge-m3"
    intents = [v21["heads"]["intent"]["classes"][k] for k in head_proba(v21["heads"]["intent"], X).argmax(1)]

    # ---- model A: choose w (and C per head) on cal
    y_nc = np.array([r["gold"]["needs_clarification"] for r in rows])
    y_ms = np.array([r["gold"]["missing_slot"] for r in rows])
    # missing_slot head is trained on the 'yes' rows only: it answers "which slot would this question need"
    tr_y = [i for i in tr if y_nc[i] == "yes"]
    ca_y = [i for i in ca if y_nc[i] == "yes"]
    trials = []
    for w in W_GRID:
        Z = feats(X, F, w)
        h_nc, f1_nc = fit_head(Z[tr], y_nc[tr], Z[ca], y_nc[ca], LABELS["needs_clarification"])
        h_ms, f1_ms = fit_head(Z[tr_y], y_ms[tr_y], Z[ca_y], y_ms[ca_y], REAL_SLOTS)
        p_nc = _nc_order(h_nc, head_proba(h_nc, Z))
        p_ms = head_proba(h_ms, Z)
        # override confidence from cal: how often a rule override to 'no' is right
        pre = combine(p_nc[ca], p_ms[ca], h_ms["classes"], [intents[i] for i in ca], [S[i] for i in ca], 1.0)
        ov = [p["needs_clarification"] == rows[i]["gold"]["needs_clarification"]
              for p, i in zip(pre, ca) if p["why"] != "model"]
        oc = (sum(ov) + 1) / (len(ov) + 2)
        # temperature of the nc head refitted on the cal items the rule leaves to the model (cal only)
        keep = [i for p, i in zip(pre, ca) if p["why"] == "model"]
        from .common import head_logits
        zl = head_logits(h_nc, Z[keep])
        h_nc["T_pre_rule"] = h_nc["T"]
        h_nc["T"] = fit_temperature(zl, np.array([h_nc["classes"].index(c) for c in y_nc[keep]]))
        p_nc = _nc_order(h_nc, head_proba(h_nc, Z))
        comb_ca = combine(p_nc[ca], p_ms[ca], h_ms["classes"], [intents[i] for i in ca], [S[i] for i in ca], oc)
        sc = scores(comb_ca, [rows[i]["gold"] for i in ca])
        trials.append({"w": w, "nc_head_cal_f1": f1_nc, "ms_head_cal_f1": f1_ms, "override_conf": oc,
                       "n_overrides_cal": len(ov), "cal": sc, "h_nc": h_nc, "h_ms": h_ms})
        print(f"w={w}: nc C={h_nc['C']} T={h_nc['T']:.2f} cal-F1 {f1_nc:.3f}; ms C={h_ms['C']} cal-F1 {f1_ms:.3f}; "
              f"combined cal nc acc {sc['nc_acc']:.3f} ms acc {sc['missing_slot_acc']:.3f} "
              f"(overrides {len(ov)}, conf {oc:.2f})")
    best = max(trials, key=lambda t: (round(t["cal"]["nc_acc"], 4), round(t["cal"]["missing_slot_acc"], 4),
                                      -t["w"]))
    w = best["w"]
    print(f"chosen on cal: w = {w}")
    Z = feats(X, F, w)
    h_nc, h_ms, oc = best["h_nc"], best["h_ms"], best["override_conf"]
    p_nc, p_ms = _nc_order(h_nc, head_proba(h_nc, Z)), head_proba(h_ms, Z)

    def v3_on(ix, use_rule=True):
        return combine(p_nc[ix], p_ms[ix], h_ms["classes"], [intents[i] for i in ix], [S[i] for i in ix], oc,
                       use_rule)

    v2 = refit_v2(X, rows, tr, ca)
    res = {}
    for name, ix in (("cal", ca), ("gold", go)):
        g = [rows[i]["gold"] for i in ix]
        rl = rule_labels([rows[i] for i in ix])
        res[name] = {
            "v2 (refit)": scores(v21_preds(v2, X[ix], None), g),
            "v2.1": scores(v21_preds(v21, X[ix], None), g),
            "v3 model A heads only (no rule)": scores(v3_on(ix, False), g),
            "v3 (model A + slot rule)": scores(v3_on(ix), g),
            "rule router": scores([{**rl[rows[i]["id"]], "conf": np.nan} for i in ix], g),
        }
    # what changed on gold, v2.1 → v3 (ids only: text stays in data/)
    v21g, v3g = v21_preds(v21, X[go], None), v3_on(go)
    flips = [{"id": rows[i]["id"], "gold": rows[i]["gold"]["needs_clarification"],
              "v21": a_["needs_clarification"], "v3": b_["needs_clarification"], "why": b_["why"], "need": b_["need"],
              "slots": {k: v for k, v in S[i].as_dict().items() if v}}
             for i, a_, b_ in zip(go, v21g, v3g) if a_["needs_clarification"] != b_["needs_clarification"]]
    joblib.dump({"version": "v3", "encoder": "bge-m3", "w": w, "flag_names": FLAG_NAMES, "h_nc": h_nc, "h_ms": h_ms,
                 "override_conf": oc, "slot_intents": sorted(SLOT_INTENTS), "v21_heads_file": str(HEADS_FILE.name),
                 "trained": time.strftime("%Y-%m-%d %H:%M:%S"), "n_train": len(tr)}, V3_FILE)
    trials_out = [{k: v for k, v in t.items() if k not in ("h_nc", "h_ms")} for t in trials]
    V3_METRICS.write_text(json.dumps({"w": w, "trials": trials_out, "results": res, "gold_flips_v21_to_v3": flips,
                                      "nc_C": h_nc["C"], "nc_T": h_nc["T"], "ms_C": h_ms["C"], "ms_T": h_ms["T"],
                                      "override_conf": oc}, indent=1, default=float))
    for name in res:
        print(f"\n{name}:")
        for sysn, s in res[name].items():
            e = "–" if s["nc_ece"] is None else f"{s['nc_ece']:.3f}"
            print(f"  {sysn:34s} nc {s['nc_acc']:.3f}  ms {s['missing_slot_acc']:.3f}  ECE {e}  "
                  f"recall(yes) {s['nc_recall_yes']:.2f} prec(yes) {s['nc_precision_yes']:.2f}  n {s['n']}")
    print(f"\ngold flips v2.1 → v3: {len(flips)}; reasons {dict(Counter(f['why'] for f in flips))}")
    print(f"saved {V3_FILE} in {time.time() - t0:.0f} s")


class ReflexV3:
    """Frozen v3: BGE-M3 + v2.1 heads (intent etc.) + v3 heads + slot rule."""

    def __init__(self, device: str | None = None):
        import joblib

        from .common import Encoder, pick_device
        self.b = joblib.load(V3_FILE)
        self.v21 = joblib.load(MODEL_DIR / self.b["v21_heads_file"])
        self.enc = Encoder("bge-m3", device=pick_device(device or "cpu"))

    def predict_many(self, questions: list[str]) -> list[dict]:
        X = self.enc.embed(questions)
        S = [extract(q) for q in questions]
        Z = feats(X, np.array([s.flags() for s in S], np.float32), self.b["w"])
        hi = self.v21["heads"]["intent"]
        intents = [hi["classes"][k] for k in head_proba(hi, X).argmax(1)]
        p_nc = _nc_order(self.b["h_nc"], head_proba(self.b["h_nc"], Z))
        out = combine(p_nc, head_proba(self.b["h_ms"], Z), self.b["h_ms"]["classes"], intents, S,
                      self.b["override_conf"])
        for o, it, s in zip(out, intents, S):
            o["intent_v21"] = it
            o["slots"] = s.as_dict()
        return out


def predict_file(inp: str, outp: str) -> None:
    """Predictions only (no labels read, no scores): jsonl with 'question' in, jsonl with v3 output out."""
    qs = [json.loads(l)["question"] for l in open(inp) if l.strip()]
    res = ReflexV3().predict_many(qs)
    with open(outp, "w") as f:
        for q, r in zip(qs, res):
            f.write(json.dumps({"question": q, **r}, ensure_ascii=False) + "\n")
    print(f"wrote {len(res)} predictions to {outp}")


if __name__ == "__main__":
    main()
