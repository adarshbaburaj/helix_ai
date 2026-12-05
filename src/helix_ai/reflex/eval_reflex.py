"""Reflex v2 evaluation → outputs/reflex_report.md, outputs/reflex_calibration.png, outputs/reflex_metrics.json.

    uv run python -m helix_ai.reflex.eval_reflex [--no-bench]

Scored against GOLD labels only: template seeds of the eval split + hand-corrected gold40 ("gold_eval"), and the
held-out set (8B spoken / paraphrase / multilingual variants of eval-split seeds, label inherited from the seed).
Systems: Apertus-70B old prompt, Apertus-70B-thinking new prompt, rule router, zero-shot Laya, Reflex (+ the other
encoder's heads). route is derived with common.route_of() from each system's own decisions, including gold.
Committed outputs quote no question text unmasked; the full failure list goes to data/models/reflex/.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from .common import DECISIONS, HEADS_FILE, LAYA_ID, MODEL_DIR, PRED_FILE, SPLITS_FILE, ece, mask, route_of

OUT = Path(__file__).resolve().parents[3] / "outputs"
REPORT, PLOT, METRICS = OUT / "reflex_report.md", OUT / "reflex_calibration.png", OUT / "reflex_metrics.json"
GATE_MD, METRICS_V2 = OUT / "reflex_gate.md", OUT / "reflex_metrics_v2.json"
V21_FOCUS = ["needs_clarification", "missing_slot"]
FULL_FAILS = MODEL_DIR / "reflex_failures_full.md"
SCORED = DECISIONS + ["route"]
SYSTEMS = [("teacher_old", "Apertus-70B, old prompt (v1 teacher)"), ("teacher_new", "Apertus-70B-thinking, new prompt"),
           ("rule", "rule router"), ("zero_shot", "zero-shot Laya"), ("reflex", "Reflex (distilled)")]


def lab(p: dict, system: str, d: str) -> str | None:
    v = p["gold"] if system == "gold" else p.get(system)
    if not v:
        return None
    if d == "route":
        return route_of({k: (v[k]["label"] if isinstance(v[k], dict) else v[k]) for k in DECISIONS})
    x = v[d]
    return x["label"] if isinstance(x, dict) else x


def scores(items: list[dict], system: str) -> dict:
    from sklearn.metrics import f1_score
    out = {}
    for d in SCORED:
        pairs = [(lab(p, "gold", d), lab(p, system, d)) for p in items if lab(p, system, d) is not None]
        if not pairs:
            out[d] = None
            continue
        g, y = zip(*pairs)
        out[d] = {"acc": float(np.mean([a == b for a, b in pairs])),
                  "macro_f1": float(f1_score(g, y, average="macro", zero_division=0)), "n": len(pairs)}
    ss = [p for p in items if p["gold"]["risk_structural"] == "yes" and lab(p, system, "risk_structural")]
    out["structural_recall"] = ((float(np.mean([lab(p, system, "risk_structural") == "yes" for p in ss])) if ss else None),
                                len(ss))
    vals = [out[d]["acc"] for d in SCORED if out[d]]
    out["mean_acc"] = float(np.mean(vals)) if vals else None
    out["coverage"] = sum(lab(p, system, "intent") is not None for p in items)
    return out


def calib(items, key):
    out = {}
    for d in DECISIONS:
        conf = np.array([p[key][d]["prob"] for p in items])
        cor = np.array([p[key][d]["label"] == p["gold"][d] for p in items], dtype=float)
        out[d] = {"ece": ece(conf, cor), "conf": conf, "correct": cor}
    return out


def reliability_plot(before, after, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, len(DECISIONS), figsize=(3.2 * len(DECISIONS), 3.5), sharey=True)
    edges = np.linspace(0, 1, 11)
    for ax, d in zip(axes, DECISIONS):
        ax.plot([0, 1], [0, 1], color="#bbbbbb", lw=1, ls="--")
        for res, name, col in ((before, "before", "#d1495b"), (after, "after T", "#2e86ab")):
            c, k = res[d]["conf"], res[d]["correct"]
            idx = np.clip(np.digitize(c, edges[1:-1]), 0, 9)
            xs = [c[idx == b].mean() for b in range(10) if (idx == b).any()]
            ys = [k[idx == b].mean() for b in range(10) if (idx == b).any()]
            ax.plot(xs, ys, marker="o", ms=4, color=col, label=f"{name} ECE {res[d]['ece']:.3f}")
        ax.set_title(d, fontsize=10)
        ax.set_xlabel("confidence")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1.02)
        ax.legend(fontsize=7, loc="upper left")
    axes[0].set_ylabel("accuracy vs gold label")
    fig.suptitle(f"Reflex reliability on gold eval + held-out (n = {n}); one temperature per decision fitted on cal",
                 fontsize=10)
    fig.tight_layout()
    fig.savefig(PLOT, dpi=130)
    plt.close(fig)


def confusions(items, system="reflex", top=8):
    c = defaultdict(list)
    for p in items:
        for d in SCORED:
            g, y = lab(p, "gold", d), lab(p, system, d)
            if y is not None and g != y:
                c[(d, g, y)].append(p)
    return sorted(c.items(), key=lambda kv: -len(kv[1]))[:top]


def bench(device, n=200):
    try:
        r = subprocess.run([sys.executable, "-m", "helix_ai.reflex.predict", "--bench", str(n), "--device", device],
                           capture_output=True, text=True, timeout=900)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        return {"device": device, "error": repr(e)[:200]}


def disk_size(encoder):
    heads = HEADS_FILE.stat().st_size if HEADS_FILE.exists() else 0
    enc = 0
    try:
        from huggingface_hub import scan_cache_dir
        rid = LAYA_ID if encoder == "laya" else "BAAI/bge-m3"
        enc = next((r.size_on_disk for r in scan_cache_dir().repos if r.repo_id == rid), 0)
    except Exception:  # noqa: BLE001
        pass
    return {"heads_mb": heads / 1e6, "encoder_mb": enc / 1e6}


def f2(x):
    return "–" if x is None else f"{x:.2f}"


def _style(p):
    return p.get("style") or "paraphrase_v1"


BARS = {"intent": 0.90, "route": 0.90, "needs_clarification": 0.95, "missing_slot": 0.95, "has_product_code": 0.95}


def per_decision_gate(R, RH, U, UH, after) -> dict:
    """Per decision: (1) bar on gold (structural: recall 1.0 on gold and held-out), (2) ECE ≤ 0.05, (3) strictly
    beats the rule router on gold and on held-out."""
    acc = lambda S, d: S[d]["acc"] if S and S.get(d) else None  # noqa: E731
    out = {}
    for d in SCORED:
        g, h, ug, uh = acc(R, d), acc(RH, d), acc(U, d), acc(UH, d)
        x = {"gold": g, "held": h, "rule_gold": ug, "rule_held": uh, "bar": BARS.get(d),
             "ece": after[d]["ece"] if d in after else None}
        if d == "risk_structural":
            x["recall_gold"], x["recall_held"] = R["structural_recall"][0], (RH or {}).get("structural_recall", (None,))[0]
            x["c1"] = x["recall_gold"] == 1.0 and x["recall_held"] == 1.0
        else:
            x["c1"] = g is not None and g >= BARS[d]
        x["c2"] = None if x["ece"] is None else x["ece"] <= 0.05
        x["c3"] = None not in (g, h, ug, uh) and g > ug and h > uh
        x["safe"] = bool(x["c1"] and x["c2"] is not False and x["c3"])
        out[d] = x
    deps = ["intent", "needs_clarification", "risk_structural", "has_product_code"]
    out["route"]["safe"] = out["route"]["safe"] and all(out[d]["safe"] for d in deps)
    return out


def fresh_scores(items, system):
    out = {}
    for d in V21_FOCUS:
        pairs = [(p["gold"][d], lab(p, system, d)) for p in items if lab(p, system, d) is not None]
        out[d] = float(np.mean([a == b for a, b in pairs])) if pairs else None
    return out


def v21_gate(R, after, fresh, held_R, U) -> dict:
    """v2.1 gate (declared before fresh20 was written): needs_clarification acc >= 0.95 on gold AND on fresh20,
    ECE <= 0.05 (gold + held-out, T fitted on cal), and strictly above the rule router on fresh20."""
    F, FU = (fresh_scores(fresh, "reflex"), fresh_scores(fresh, "rule")) if fresh else ({}, {})
    nc = "needs_clarification"
    g = {"nc_gold_ge_0.95": R[nc]["acc"] >= 0.95,
         "nc_fresh20_ge_0.95": bool(fresh) and F[nc] >= 0.95,
         "nc_ece_le_0.05": after[nc]["ece"] <= 0.05,
         "nc_beats_rule_on_fresh20": bool(fresh) and F[nc] > FU[nc]}
    fe = None
    if fresh:
        conf = np.array([p["reflex"][nc]["prob"] for p in fresh])
        cor = np.array([p["reflex"][nc]["label"] == p["gold"][nc] for p in fresh], dtype=float)
        fe = ece(conf, cor)
    return {"gate": g, "passed": all(g.values()), "pending": not fresh, "fresh": F, "fresh_rule": FU,
            "fresh_n": len(fresh), "fresh_ece_nc": fe,
            "gold": {d: R[d]["acc"] for d in V21_FOCUS}, "gold_rule": {d: U[d]["acc"] for d in V21_FOCUS},
            "heldout": {d: (held_R[d]["acc"] if held_R and held_R.get(d) else None) for d in V21_FOCUS},
            "ece": {d: after[d]["ece"] for d in V21_FOCUS}}


def write_gate_md(v21, S, after, splits, fresh) -> None:
    v2 = json.loads(METRICS_V2.read_text()) if METRICS_V2.exists() else None
    L = ["# Reflex gate\n",
         "Status of the distilled pre-retrieval router. Nothing is wired into the engine unless this file says PASS.\n",
         "## v2.1: needs_clarification (+ missing_slot) only\n",
         "**v2.1 designed after seeing v2 errors.** v2.1 adds contrastive TRAINING templates (same question with the "
         "slot given vs missing; availability / ordering phrasings as policy_refusal), written from the template "
         "definitions, plus one apertus-v1-5-8b paraphrase each; train / cal only. Because gold and held-out had been "
         "seen, the deciding test is fresh20: 20 questions written by hand by the project owner after v2, never used "
         "for training, tuning or encoder choice. Encoder and C chosen on cal, as before.\n",
         f"- contrastive rows used: {splits.get('v21_ctr_rows')}; dropped as too close to an eval item "
         f"(BGE-M3 cosine ≥ {splits.get('v21_ctr_sim')}): {len(splits.get('v21_ctr_dropped_near_eval', []))}\n",
         "### v2 vs v2.1 (side by side)\n",
         "| metric | v2 | v2.1 (designed after seeing v2 errors) |", "|---|---|---|"]
    f3 = lambda v: "–" if v is None else f"{v:.3f}"  # noqa: E731
    for d in V21_FOCUS:
        L.append(f"| {d} acc, gold eval | {f3(v2['gold']['reflex'][d]['acc']) if v2 else '–'} | {f3(v21['gold'][d])} |")
        L.append(f"| {d} acc, held-out | {f3(v2['heldout']['reflex'][d]['acc']) if v2 else '–'} | "
                 f"{f3(v21['heldout'][d])} |")
        L.append(f"| {d} ECE after T | {f3(v2['ece'][d]['after']) if v2 else '–'} | {f3(v21['ece'][d])} |")
        L.append(f"| {d} acc, rule router on gold | {f3(v2['gold']['rule'][d]['acc']) if v2 else '–'} | "
                 f"{f3(v21['gold_rule'][d])} |")
    L.append(f"| mean acc all decisions, gold / held-out | "
             + (f"{v2['gold']['reflex']['mean_acc']:.3f} / {v2['heldout']['reflex']['mean_acc']:.3f}" if v2 else "–")
             + f" | {S['gold']['reflex']['mean_acc']:.3f} / {S['heldout']['reflex']['mean_acc']:.3f} |")
    L.append(f"| encoder (chosen on cal) | {v2['encoder'] if v2 else '–'} | "
             f"{json.loads(METRICS.read_text())['encoder'] if METRICS.exists() else '–'} |\n")
    L.append(f"### fresh20 (n = {v21['fresh_n']}, hand-written, untouched)\n")
    if v21["pending"]:
        L.append("Not yet available: `data/reflex/fresh20.jsonl` is missing or empty. **Gate pending.**\n")
    else:
        L += ["| decision | Reflex v2.1 | rule router |", "|---|---|---|"]
        for d in V21_FOCUS:
            L.append(f"| {d} | {f3(v21['fresh'][d])} | {f3(v21['fresh_rule'][d])} |")
        L.append(f"\nneeds_clarification ECE on fresh20 (info only, n = {v21['fresh_n']}): {f3(v21['fresh_ece_nc'])}\n")
    g = v21["gate"]
    L += ["### Gate (declared before fresh20 was written)\n", "| criterion | value | pass |", "|---|---|---|",
          f"| needs_clarification acc ≥ 0.95 on gold | {f3(v21['gold']['needs_clarification'])} | "
          f"{'yes' if g['nc_gold_ge_0.95'] else 'no'} |",
          f"| needs_clarification acc ≥ 0.95 on fresh20 | {f3(v21['fresh'].get('needs_clarification'))} | "
          f"{'pending' if v21['pending'] else 'yes' if g['nc_fresh20_ge_0.95'] else 'no'} |",
          f"| needs_clarification ECE ≤ 0.05 (gold + held-out) | {f3(v21['ece']['needs_clarification'])} | "
          f"{'yes' if g['nc_ece_le_0.05'] else 'no'} |",
          f"| beats rule router on fresh20 (needs_clarification acc, strictly) | "
          f"{f3(v21['fresh'].get('needs_clarification'))} vs {f3(v21['fresh_rule'].get('needs_clarification'))} | "
          f"{'pending' if v21['pending'] else 'yes' if g['nc_beats_rule_on_fresh20'] else 'no'} |",
          "",
          "missing_slot is reported, not gated.\n"]
    decided_fail = not (g["nc_gold_ge_0.95"] and g["nc_ece_le_0.05"])
    if decided_fail:
        verdict = ("FAIL: a criterion that does not depend on fresh20 already fails, so fresh20 cannot change the "
                   "outcome. Reflex stays an experiment, no wiring")
    elif v21["pending"]:
        verdict = "PENDING (waiting for fresh20)"
    elif v21["passed"]:
        verdict = "PASS: needs_clarification may be wired behind a flag (default off); everything else stays off"
    else:
        verdict = "FAIL: Reflex stays an experiment, no wiring"
    L.append(f"**Result: {verdict}.**\n")
    L.append("Full v2 report with all systems and decisions: `reflex_report.md`.")
    GATE_MD.write_text("\n".join(L) + "\n")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-bench", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(exist_ok=True)
    preds = [json.loads(l) for l in PRED_FILE.open()]
    gold = [p for p in preds if p["set"] == "gold_eval"]
    held = [p for p in preds if p["set"] == "heldout"]
    fresh = [p for p in preds if p["set"] == "fresh20"]
    cal = [p for p in preds if p["set"] == "cal"]
    rows = [json.loads(l) for l in (MODEL_DIR / "rows.jsonl").open()]
    splits = json.loads(SPLITS_FILE.read_text())
    import joblib
    b = joblib.load(HEADS_FILE)
    encoder, meta = b["encoder"], {d: {"C": b["heads"][d].get("C"), "T": b["heads"][d]["T"]} for d in DECISIONS}
    alt = next((k[len("heads_"):] for k in preds[0] if k.startswith("heads_")), None)
    systems = SYSTEMS + [(f"heads_{alt}", f"{alt} heads (pre-declared comparison)")]
    S = {name: {s: scores(items, s) for s, _ in systems} for name, items in (("gold", gold), ("heldout", held))}
    both = gold + held
    before, after = calib(both, "reflex_uncal"), calib(both, "reflex")
    reliability_plot(before, after, len(both))
    lat = {} if a.no_bench else {"cpu": bench("cpu"), "mps": bench("mps")}
    size = disk_size(encoder)
    R, RH = S["gold"]["reflex"], S["heldout"]["reflex"]
    U, UH = S["gold"]["rule"], S["heldout"]["rule"]
    gate = {
        "a_intent_ge_0.90": R["intent"]["acc"] >= 0.90,
        "a_route_ge_0.90": R["route"]["acc"] >= 0.90,
        "a_missing_slot_ge_0.95": R["missing_slot"]["acc"] >= 0.95,
        "b_structural_recall_1.0": R["structural_recall"][0] == 1.0,
        "c_ece_le_0.05": all(after[d]["ece"] <= 0.05 for d in DECISIONS),
        "d_beats_rule_on_gold": R["mean_acc"] > U["mean_acc"],
        "d_beats_rule_on_heldout": bool(held) and RH["mean_acc"] > UH["mean_acc"],
    }
    passed = all(gate.values())
    per = per_decision_gate(R, RH, U, UH, after)
    v21 = v21_gate(R, after, fresh, RH, U)

    L = []
    w = L.append
    w("# Reflex v2: distilled pre-retrieval router (experiment)\n")
    w(f"Generated by `python -m helix_ai.reflex.train`. Encoder **{encoder}** (frozen, chosen on the calibration split: "
      + ", ".join(f"{e} mean macro-F1 {v:.3f}" for e, v in b.get("cal_f1", {}).items())
      + ") + one logistic-regression head and one temperature per decision. Scored against **gold labels** "
      "(template construction + hand-checked gold40), not the 70B. Nothing here is wired into the engine.\n")
    w("Decisions: intent (8 coarse classes), needs_clarification, missing_slot, risk_structural, has_product_code. "
      "route is not learned; `common.route_of()` derives it from the other decisions, for gold and for every "
      "system alike.\n")

    w("## Data\n")
    tr = [r for r in rows if r["set"] == "train"]
    trc = [r for r in rows if r["set"] in ("train", "cal")]
    w(f"- after benchmark exclusion: train {len(tr)}, cal {len(cal)}, gold eval {len(gold)}, held-out {len(held)}; "
      f"{len(splits['excluded_near_benchmark'])} excluded (BGE-M3 cosine ≥ {splits['sim_exclude']} to "
      "`practice_set/*.jsonl` / `data/synthetic.jsonl`, or a variant of such a question)")
    w(f"- split: {splits['grouping']}; groups train {len(splits['groups']['train'])} / cal {len(splits['groups']['cal'])}"
      f" / eval {len(splits['groups']['eval'])}, none shared")
    w(f"- label sources, train + cal: {dict(Counter(r['label_src'] for r in trc).most_common())}; "
      f"gold eval: {dict(Counter(p['label_src'] for p in gold).most_common())}")
    w(f"- held-out styles: {dict(Counter(_style(p) for p in held).most_common())}; "
      f"languages {dict(Counter(p['lang'] for p in held).most_common())}")
    w(f"- languages, train + cal: {dict(Counter(r['lang'] for r in trc).most_common())}")
    w("- label distribution, train + cal:")
    for d in DECISIONS:
        w(f"  - {d}: " + ", ".join(f"{k} {v}" for k, v in Counter(r['gold'][d] for r in trc).most_common()))
    w("")

    w("## Systems on gold labels\n")
    w("Accuracy per decision and the mean over all six (incl. derived route). Last column: items the system labelled.\n")
    for title, key, items in (("gold eval (template seeds + gold40)", "gold", gold),
                              ("held-out spoken / paraphrase / multilingual", "heldout", held)):
        w(f"**{title}, n = {len(items)}**\n")
        w("| system | " + " | ".join(SCORED) + " | mean | structural recall (n) | labelled |")
        w("|---|" + "---|" * (len(SCORED) + 3))
        for s, label in systems:
            x = S[key][s]
            if x["mean_acc"] is None:
                w(f"| {label} | " + " | ".join("–" for _ in SCORED) + " | – | – | 0 |")
                continue
            w(f"| {label} | " + " | ".join(f2(x[d]['acc'] if x[d] else None) for d in SCORED)
              + f" | **{x['mean_acc']:.3f}** | {f2(x['structural_recall'][0])} ({x['structural_recall'][1]}) | {x['coverage']} |")
        w("")
    w("Macro-F1 (Reflex, gold eval): " + ", ".join(f"{d} {R[d]['macro_f1']:.2f}" for d in SCORED) + ".\n")
    gs = Counter(p["label_src"] for p in gold)
    if len(gs) > 1:
        w("Gold eval by source (mean accuracy, Reflex / rule / 70B-thinking new prompt): " + "; ".join(
            f"{src} (n = {n}) {scores([p for p in gold if p['label_src'] == src], 'reflex')['mean_acc']:.3f} / "
            f"{scores([p for p in gold if p['label_src'] == src], 'rule')['mean_acc']:.3f} / "
            f"{f2(scores([p for p in gold if p['label_src'] == src], 'teacher_new')['mean_acc'])}"
            for src, n in gs.items()) + ".\n")
    hs = sorted({_style(p) for p in held})
    if hs:
        w("Held-out by style (mean accuracy, Reflex vs rule): " + "; ".join(
            f"{st} (n = {sum(_style(p) == st for p in held)}) "
            f"{scores([p for p in held if _style(p) == st], 'reflex')['mean_acc']:.3f} vs "
            f"{scores([p for p in held if _style(p) == st], 'rule')['mean_acc']:.3f}" for st in hs) + ".\n")

    w("## Calibration (gold eval + held-out, temperature fitted on cal)\n")
    w("| decision | C | T | ECE before | ECE after |")
    w("|---|---|---|---|---|")
    for d in DECISIONS:
        w(f"| {d} | {meta[d]['C']} | {meta[d]['T']:.2f} | {before[d]['ece']:.3f} | {after[d]['ece']:.3f} |")
    w(f"\n![reliability]({PLOT.name})\n")
    w(f"10 equal-width bins on top-label confidence, n = {len(both)}.\n")

    w("## Latency, size, memory\n")
    if lat:
        w("| device | p50 ms | p95 ms | load s | peak RSS MB |")
        w("|---|---|---|---|---|")
        for k, v in lat.items():
            w(f"| {k} | error: {v['error']} | | | |" if "error" in v else
              f"| {k} | {v['p50_ms']} | {v['p95_ms']} | {v['load_s']} | {v['peak_rss_mb']} |")
        w("\n200 single queries per device (batch 1, 10 warm-up), fresh process each, MacBook M1 Pro 16 GB; peak RSS is "
          "the whole Python process.")
    else:
        w("Benchmark skipped (`--no-bench`).")
    w(f"\nOn disk: encoder {size['encoder_mb']:.0f} MB (HF cache), heads {size['heads_mb']:.2f} MB.\n")

    w("## Where it fails (Reflex on gold eval + held-out; codes and numbers masked)\n")
    w("| decision | gold → Reflex | count | examples |")
    w("|---|---|---|---|")
    full = ["# Reflex v2 failures (unmasked; stays in data/)\n"]
    for (d, g, y), ps in confusions(both):
        w(f"| {d} | {g} → {y} | {len(ps)} | " + "<br>".join(
            f"[{p['lang']}/{p.get('style') or p['label_src']}] {mask(p['question'])}".replace("|", "/") for p in ps[:3]) + " |")
        full.append(f"## {d}: {g} → {y} ({len(ps)})\n" + "\n".join(f"- [{p['lang']}] {p['question']}" for p in ps) + "\n")
    FULL_FAILS.write_text("\n".join(full))
    w("\nFull unmasked list: `data/models/reflex/reflex_failures_full.md`.\n")

    w("## Honest notes\n")
    w(f"- Gold eval is mostly template questions ({gs.get('template', 0)} of {len(gold)}): clean but formulaic, and the "
      "student saw other instances of the same templates (other product families) in train. That favours Reflex over "
      "the rule router and the teachers; gold40 and the held-out variants are the fairer test.")
    w("- gold40 = 40 eval-split items (page questions + debatable template seeds) checked by hand by the project owner "
      "(1 of the 40 proposed labels corrected; risk_structural follows the owner's rule, also used in the r2 teacher "
      "prompt). All other page-derived questions in train / cal carry the unchecked 70B-thinking (r2) label.")
    w("- Held-out variants are LLM-written; spoken style is simulated text, not ASR output. Variants inherit the seed's "
      "label; only codes and numbers are checked verbatim, so a paraphrase that drifts in meaning keeps a wrong label.")
    w("- route is a proposed deterministic function, not the engine's current routing; every system (rule router "
      "included, via the old→coarse mapping) is scored through the same function.")
    w("- Not tested: real users, real speech-to-text, the official test split, end-to-end answer quality (not wired).\n")

    w("## Gate\n")
    w("| criterion | value | pass |")
    w("|---|---|---|")
    w(f"| (a) intent acc ≥ 0.90 | {R['intent']['acc']:.3f} | {'yes' if gate['a_intent_ge_0.90'] else 'no'} |")
    w(f"| (a) route acc ≥ 0.90 | {R['route']['acc']:.3f} | {'yes' if gate['a_route_ge_0.90'] else 'no'} |")
    w(f"| (a) missing_slot acc ≥ 0.95 | {R['missing_slot']['acc']:.3f} | {'yes' if gate['a_missing_slot_ge_0.95'] else 'no'} |")
    w(f"| (b) risk_structural recall = 1.0 | {f2(R['structural_recall'][0])} (n = {R['structural_recall'][1]}) | "
      f"{'yes' if gate['b_structural_recall_1.0'] else 'no'} |")
    w(f"| (c) ECE ≤ 0.05 after calibration, every decision | max {max(after[d]['ece'] for d in DECISIONS):.3f} | "
      f"{'yes' if gate['c_ece_le_0.05'] else 'no'} |")
    w(f"| (d) beats rule router on gold (mean acc) | {R['mean_acc']:.3f} vs {U['mean_acc']:.3f} | "
      f"{'yes' if gate['d_beats_rule_on_gold'] else 'no'} |")
    w(f"| (d) beats rule router on held-out (mean acc) | {f2(RH['mean_acc'])} vs {f2(UH['mean_acc'])} | "
      f"{'yes' if gate['d_beats_rule_on_heldout'] else 'no'} |")
    rec = "REFLEX_ENABLED=on" if passed else "keep off, show as experiment"
    w(f"\nRecommendation: **{rec}**." + ("" if passed else " Failed: " + ", ".join(k for k, v in gate.items() if not v) + "."))
    w("\n### Per-decision gate (which decisions are safe to wire on their own)\n")
    w("A decision is **safe to wire** only if all hold: (1) gold accuracy ≥ its bar (intent / route 0.90; "
      "needs_clarification, missing_slot, has_product_code 0.95; risk_structural instead needs recall 1.0 on gold "
      "*and* held-out); (2) ECE ≤ 0.05 after calibration (route is derived, no own ECE); (3) Reflex accuracy strictly "
      "above the rule router on gold *and* on held-out. A tie with the rule router means: keep the rule (cheaper, "
      "deterministic). route is only as safe as the decisions it is computed from (intent, needs_clarification, "
      "risk_structural, has_product_code).\n")
    w("| decision | gold acc (bar) | held-out acc | ECE after | rule gold / held-out | (1) | (2) | (3) | safe to wire |")
    w("|---|---|---|---|---|---|---|---|---|")
    for d, x in per.items():
        yn_ = lambda b: "–" if b is None else ("yes" if b else "no")  # noqa: E731
        f3 = lambda v: "–" if v is None else f"{v:.3f}"  # noqa: E731
        bar = f"recall {f2(x['recall_gold'])} / {f2(x['recall_held'])} (1.0)" if d == "risk_structural" \
            else f"{f3(x['gold'])} ({x['bar']:.2f})"
        w(f"| {d} | {bar} | {f3(x['held'])} | {'–' if x['ece'] is None else format(x['ece'], '.3f')} | {f3(x['rule_gold'])} / {f3(x['rule_held'])} | "
          f"{yn_(x['c1'])} | {yn_(x['c2'])} | {yn_(x['c3'])} | **{'YES' if x['safe'] else 'no'}** |")
    safe = [d for d, x in per.items() if x["safe"]]
    w("\nSafe to wire now: " + (", ".join(f"**{d}**" for d in safe) if safe else "**none**") + ".")
    w("\nv2.1 (needs_clarification only, fresh20 test): see `reflex_gate.md`.")
    REPORT.write_text("\n".join(L) + "\n")

    metrics = {"encoder": encoder, "cal_f1": b.get("cal_f1"),
               "n": {"train": len(tr), "cal": len(cal), "gold_eval": len(gold), "heldout": len(held)},
               "gold": S["gold"], "heldout": S["heldout"],
               "ece": {d: {"before": before[d]["ece"], "after": after[d]["ece"]} for d in DECISIONS},
               "latency": lat, "size": size, "gate": gate, "per_decision_gate": per, "v21": v21, "recommendation": rec}
    METRICS.write_text(json.dumps(metrics, indent=1, default=float))
    write_gate_md(v21, S, after, splits, fresh)
    print(json.dumps({"encoder": encoder, "gold_acc": {d: round(R[d]["acc"], 3) for d in SCORED},
                      "structural_recall": R["structural_recall"],
                      "ece_after": {d: round(after[d]["ece"], 3) for d in DECISIONS},
                      "latency_p50": {k: v.get("p50_ms") for k, v in lat.items()},
                      "mean_acc": {s: {"gold": S["gold"][s]["mean_acc"], "heldout": S["heldout"][s]["mean_acc"]}
                                   for s, _ in systems},
                      "gate": gate, "safe_to_wire": [d for d, x in per.items() if x["safe"]],
                      "v21": {k: v21[k] for k in ("gate", "passed", "pending", "fresh", "fresh_rule", "gold")},
                      "recommendation": rec}, indent=1, default=float))


if __name__ == "__main__":
    main()
