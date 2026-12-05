"""Reflex v3 one-shot evaluation on the hand-labelled fresh60 hold-out + gold, judged against the v3 gate (4674b08).

    uv run python -m helix_ai.reflex.eval_v3

Reads data/reflex/fresh60.jsonl (never committed). Systems: v2 (deterministic refit, train_v3.refit_v2), v2.1
(reflex_heads.joblib), v3 frozen (reflex_v3.joblib, fb34486), rule router. Only needs_clarification and missing_slot.
Nothing is chosen or tuned here. Writes outputs/reflex_v3_fresh60.json (numbers, item numbers and labels; no question
text) and appends the result section to outputs/reflex_gate.md.

Gate application (written before the run): needs_clarification ECE is judged on fresh60 (the untouched set), gold ECE
shown for information; "beats the rule router" = strictly higher needs_clarification accuracy on fresh60.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter

import numpy as np

from .common import HEADS_FILE, MODEL_DIR, REFLEX_DATA, ROWS_FILE, ece
from .data import embed_cached
from .eval_reflex import GATE_MD, OUT
from .slots import extract
from .train import get_encoder, rule_labels
from .train_v3 import V3_FILE, ReflexV3, refit_v2, scores, v21_preds

FRESH = REFLEX_DATA / "fresh60.jsonl"
RESULT = OUT / "reflex_v3_fresh60.json"
FROZEN = {"reflex_v3.joblib": "c3cca775630296512f162df9e129d19247d834f02e2dae5b3e89e05624160df4",
          "reflex_heads.joblib": "bc21ee543aaf04da1934bf7c1e2a80349b3fc6f606cfee442352467eb17600fd"}
GROUPS = {"PVC given (22, 23, 33)": [22, 23, 33], "item 56": [56], "Swiss German (4, 19, 52)": [4, 19, 52]}
SIM = 0.92
SYSTEMS = ["v2", "v2.1", "v3", "rule router"]


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def main() -> None:
    import joblib
    for name, h in FROZEN.items():
        assert _sha(MODEL_DIR / name) == h, f"{name} changed since the v3 freeze"
    fresh = [json.loads(l) for l in FRESH.open() if l.strip()]
    assert len(fresh) == 60
    for k, r in enumerate(fresh, 1):
        r["n"], r["id"] = k, f"fresh60-{k:02d}"
        r["gold"] = {"needs_clarification": r["needs_clarification"], "missing_slot": r["missing_slot"]}
    rows = [json.loads(l) for l in ROWS_FILE.open()]
    gold_rows = [r for r in rows if r["set"] == "gold_eval"]

    # contamination: fresh60 vs v3's training rows (train; train + cal also reported)
    Xrows = embed_cached("bge-m3", [r["question"] for r in rows], get_encoder)
    Xf = embed_cached("bge-m3", [r["question"] for r in fresh], get_encoder)
    tr = [i for i, r in enumerate(rows) if r["set"] == "train"]
    trc = [i for i, r in enumerate(rows) if r["set"] in ("train", "cal")]
    sim_tr = (_unit(Xf) @ _unit(Xrows[tr]).T).max(1)
    sim_trc = (_unit(Xf) @ _unit(Xrows[trc]).T).max(1)
    contam = {"threshold": SIM, "n_ge_train": int((sim_tr >= SIM).sum()), "n_ge_train_cal": int((sim_trc >= SIM).sum()),
              "items_ge_train": [int(k + 1) for k in np.where(sim_tr >= SIM)[0]],
              "max_cos_train": float(sim_tr.max()), "median_max_cos_train": float(np.median(sim_tr))}

    # predictions
    v21 = joblib.load(HEADS_FILE)
    v2 = refit_v2(Xrows, rows, tr, [i for i, r in enumerate(rows) if r["set"] == "cal"])
    v3 = ReflexV3()
    Xg = Xrows[[i for i, r in enumerate(rows) if r["set"] == "gold_eval"]]
    P = {}
    for name, items, X in (("fresh60", fresh, Xf), ("gold", gold_rows, Xg)):
        rl = rule_labels(items)
        P[name] = {"v2": v21_preds(v2, X, None), "v2.1": v21_preds(v21, X, None),
                   "v3": v3.predict_many([r["question"] for r in items]),
                   "rule router": [{**rl[r["id"]], "conf": np.nan} for r in items]}
    S = {name: {s: scores(P[name][s], [r["gold"] for r in items]) for s in SYSTEMS}
         for name, items in (("fresh60", fresh), ("gold", gold_rows))}

    def sub(ix, s):
        g = [fresh[i]["gold"] for i in ix]
        return scores([P["fresh60"][s][i] for i in ix], g)

    by_lang = {lg: {s: sub([i for i, r in enumerate(fresh) if r["lang"] == lg], s) for s in SYSTEMS}
               for lg in sorted({r["lang"] for r in fresh})}
    items = {}
    for gname, nums in GROUPS.items():
        items[gname] = [{"n": n, "gold": fresh[n - 1]["gold"],
                         **{s: {"needs_clarification": P["fresh60"][s][n - 1]["needs_clarification"],
                                "missing_slot": P["fresh60"][s][n - 1]["missing_slot"]} for s in SYSTEMS},
                         "v3_why": P["fresh60"]["v3"][n - 1]["why"]} for n in nums]
    # v3 errors on fresh60 (item numbers and labels only)
    errs = [{"n": r["n"], "lang": r["lang"], "gold": r["gold"]["needs_clarification"] + "/" + r["gold"]["missing_slot"],
             "v3": p["needs_clarification"] + "/" + p["missing_slot"], "why": p["why"],
             "slots_found": [k for k, v in extract(r["question"]).as_dict().items() if v]}
            for r, p in zip(fresh, P["fresh60"]["v3"]) if p["needs_clarification"] != r["gold"]["needs_clarification"]]

    F3, G3, FR = S["fresh60"]["v3"], S["gold"]["v3"], S["fresh60"]["rule router"]
    gate = {"nc_fresh60_ge_0.95": F3["nc_acc"] >= 0.95,
            "nc_gold_ge_0.949": G3["nc_acc"] >= 0.949,
            "beats_rule_on_fresh60": F3["nc_acc"] > FR["nc_acc"],
            "nc_ece_fresh60_le_0.05": F3["nc_ece"] is not None and F3["nc_ece"] <= 0.05}
    passed = all(gate.values())
    res = {"frozen_sha256": FROZEN, "contamination": contam, "scores": S, "by_lang": by_lang, "items": items,
           "v3_nc_errors_fresh60": errs, "gate": gate, "passed": passed,
           "label_counts_fresh60": dict(Counter(r["missing_slot"] for r in fresh))}
    RESULT.write_text(json.dumps(res, indent=1, default=float))
    write_md(res)
    print(json.dumps({"gate": gate, "passed": passed, "contamination": contam,
                      "fresh60": {s: (round(x["nc_acc"], 3), round(x["missing_slot_acc"], 3)) for s, x in S["fresh60"].items()},
                      "gold": {s: (round(x["nc_acc"], 3), round(x["missing_slot_acc"], 3)) for s, x in S["gold"].items()}},
                     indent=1, default=float))


def write_md(res) -> None:
    f3 = lambda v: "–" if v is None else f"{v:.3f}"  # noqa: E731
    S, g = res["scores"], res["gate"]
    L = ["\n## v3: result on fresh60 (evaluated once)\n",
         "fresh60 questions generated with ChatGPT (dev only, no SFS documents shared), labels checked by hand. "
         "The file stays in data/ (never committed); this section quotes item numbers and labels only. Evaluated once "
         "with the frozen models (sha256 checked against the freeze in fb34486); nothing was tuned after seeing it. "
         "Gate as declared in 4674b08. ECE is judged on fresh60; 'beats the rule router' = strictly higher "
         "needs_clarification accuracy on fresh60. v2 = deterministic refit (`train_v3.refit_v2`).\n",
         f"Contamination: {res['contamination']['n_ge_train']} of 60 fresh60 items have BGE-M3 cosine ≥ "
         f"{res['contamination']['threshold']} to a v3 training row ({res['contamination']['n_ge_train_cal']} against "
         f"train + cal); max {res['contamination']['max_cos_train']:.3f}, median of per-item max "
         f"{res['contamination']['median_max_cos_train']:.3f}. Nothing dropped.\n"]
    for name, title in (("fresh60", "fresh60 (n = 60, needs_clarification = yes: 29)"),
                        ("gold", "gold (template seeds + gold40, n = 79)")):
        L += [f"**{title}**\n", "| system | needs_clarification acc | missing_slot acc | nc ECE | nc recall / precision (yes) |",
              "|---|---|---|---|---|"]
        for s in SYSTEMS:
            x = S[name][s]
            b = "**" if s == "v3" else ""
            L.append(f"| {b}{s}{b} | {b}{x['nc_acc']:.3f}{b} | {x['missing_slot_acc']:.3f} | {f3(x['nc_ece'])} | "
                     f"{x['nc_recall_yes']:.2f} / {x['nc_precision_yes']:.2f} |")
        L.append("")
    L += ["**fresh60 per language** (needs_clarification acc / missing_slot acc; Swiss German items are tagged de)\n",
          "| lang | n | " + " | ".join(SYSTEMS) + " |", "|---|---|" + "---|" * len(SYSTEMS)]
    for lg, d in res["by_lang"].items():
        L.append(f"| {lg} | {d['v3']['n']} | " + " | ".join(f"{d[s]['nc_acc']:.2f} / {d[s]['missing_slot_acc']:.2f}"
                                                         for s in SYSTEMS) + " |")
    L.append("")
    L += ["**Named items** (gold → prediction, needs_clarification/missing_slot)\n",
          "| group | item | gold | " + " | ".join(SYSTEMS) + " | v3 decided by |", "|---|---|---|" + "---|" * (len(SYSTEMS) + 1)]
    ab = lambda d: f"{d['needs_clarification']}/{d['missing_slot']}"  # noqa: E731
    for gname, its in res["items"].items():
        for it in its:
            L.append(f"| {gname} | {it['n']} | {ab(it['gold'])} | "
                     + " | ".join(("✓ " if it[s] == it["gold"] else "✗ ") + ab(it[s]) for s in SYSTEMS)
                     + f" | {it['v3_why']} |")
    L.append("")
    e = res["v3_nc_errors_fresh60"]
    L.append(f"v3 needs_clarification errors on fresh60: {len(e)} (items "
             + ", ".join(f"{x['n']} [{x['gold']} → {x['v3']}, {x['why']}]" for x in e) + ").\n")
    L += ["**Gate (4674b08)**\n", "| criterion | value | pass |", "|---|---|---|",
          f"| needs_clarification acc on fresh60 ≥ 0.95 | {S['fresh60']['v3']['nc_acc']:.3f} | {'yes' if g['nc_fresh60_ge_0.95'] else 'no'} |",
          f"| needs_clarification acc on gold ≥ 0.949 | {S['gold']['v3']['nc_acc']:.3f} | {'yes' if g['nc_gold_ge_0.949'] else 'no'} |",
          f"| beats the rule router on fresh60 | {S['fresh60']['v3']['nc_acc']:.3f} vs {S['fresh60']['rule router']['nc_acc']:.3f} | "
          f"{'yes' if g['beats_rule_on_fresh60'] else 'no'} |",
          f"| needs_clarification ECE ≤ 0.05 (fresh60) | {f3(S['fresh60']['v3']['nc_ece'])} (gold {f3(S['gold']['v3']['nc_ece'])}) | "
          f"{'yes' if g['nc_ece_fresh60_le_0.05'] else 'no'} |", ""]
    verdict = ("PASS: v3 needs_clarification may be wired behind a flag (default off); missing_slot reported only"
               if res["passed"] else
               "FAIL: Reflex stays an experiment, no wiring. " + "Failed: "
               + ", ".join(k for k, v in g.items() if not v))
    L.append(f"**Result: {verdict}.** Numbers: `reflex_v3_fresh60.json`.")
    GATE_MD.write_text(GATE_MD.read_text().rstrip("\n") + "\n" + "\n".join(L) + "\n")


if __name__ == "__main__":
    main()
