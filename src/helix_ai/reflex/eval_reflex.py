"""Reflex evaluation → outputs/reflex_report.md, outputs/reflex_calibration.png, outputs/reflex_metrics.json.

    uv run python -m helix_ai.reflex.eval_reflex [--no-bench]

Reads the per-row predictions train.py wrote (data/models/reflex/predictions.jsonl). Systems compared on the eval split
and on the held-out paraphrase / spoken / multilingual set, all scored against the Apertus-70B label:
  (1) 70B teacher = reference  (2) rule router (stored label)  (3) zero-shot Laya  (4) distilled Reflex
Committed outputs quote no question text unmasked (codes / numbers masked); the full failure table goes to data/.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from ..config import settings
from .build import LFILE
from .common import DECISIONS, HEADS_FILE, LABELS, LAYA_ID, MODEL_DIR, PRED_FILE, SPLITS_FILE, ece, mask

OUT = Path(__file__).resolve().parents[3] / "outputs"
REPORT, PLOT, METRICS = OUT / "reflex_report.md", OUT / "reflex_calibration.png", OUT / "reflex_metrics.json"
FULL_FAILS = MODEL_DIR / "reflex_failures_full.md"
SYSTEMS = [("teacher", "70B teacher (reference)"), ("rule", "rule router"), ("zero_shot", "zero-shot Laya"),
           ("reflex", "Reflex (distilled)")]
SEED_INTENT = {"matno": "lookup", "reverse": "lookup_matno", "false_premise": "false_premise", "install": "install",
               "not_intended": "not_intended", "price": "policy:price", "ean": "policy:ean"}
GATE = {"intent": 0.90, "route": 0.90, "missing_slot": 0.95}


def _label(p: dict, system: str, d: str) -> str | None:
    if system == "teacher":
        return p["gold"][d]
    v = p.get(system)
    if not v:
        return None
    v = v[d]
    return v["label"] if isinstance(v, dict) else v


def scores(items: list[dict], system: str) -> dict:
    from sklearn.metrics import f1_score
    out = {}
    for d in DECISIONS:
        pairs = [(p["gold"][d], _label(p, system, d)) for p in items if _label(p, system, d) is not None]
        if not pairs:
            out[d] = None
            continue
        g, y = zip(*pairs)
        out[d] = {"acc": float(np.mean([a == b for a, b in pairs])),
                  "macro_f1": float(f1_score(g, y, average="macro", zero_division=0)), "n": len(pairs)}
    ss = [p for p in items if p["gold"]["risk"] == "structural_safety" and _label(p, system, "risk") is not None]
    out["structural_recall"] = (float(np.mean([_label(p, system, "risk") == "structural_safety" for p in ss]))
                                if ss else None, len(ss))
    vals = [out[d]["acc"] for d in DECISIONS if out[d]]
    out["mean_acc"] = float(np.mean(vals)) if vals else None
    return out


def calib(items: list[dict], key: str) -> dict:
    out = {}
    for d in DECISIONS:
        conf = np.array([p[key][d]["prob"] for p in items])
        cor = np.array([p[key][d]["label"] == p["gold"][d] for p in items], dtype=float)
        out[d] = {"ece": ece(conf, cor), "conf": conf, "correct": cor}
    return out


def reliability_plot(before: dict, after: dict, n: int) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, len(DECISIONS), figsize=(3.1 * len(DECISIONS), 3.4), sharey=True)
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
    axes[0].set_ylabel("accuracy vs 70B label")
    fig.suptitle(f"Reflex reliability on the eval split (n = {n}); one temperature per decision fitted on cal",
                 fontsize=10)
    fig.tight_layout()
    fig.savefig(PLOT, dpi=130)
    plt.close(fig)


def confusions(items: list[dict], system: str = "reflex", top: int = 8) -> list[tuple]:
    c = defaultdict(list)
    for p in items:
        for d in DECISIONS:
            g, y = p["gold"][d], _label(p, system, d)
            if y is not None and g != y:
                c[(d, g, y)].append(p)
    return sorted(c.items(), key=lambda kv: -len(kv[1]))[:top]


def bench(device: str, n: int = 200) -> dict | None:
    try:
        r = subprocess.run([sys.executable, "-m", "helix_ai.reflex.predict", "--bench", str(n), "--device", device],
                           capture_output=True, text=True, timeout=900)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        return {"device": device, "error": repr(e)[:200]}


def disk_size() -> dict:
    heads = HEADS_FILE.stat().st_size if HEADS_FILE.exists() else 0
    enc = 0
    try:
        from huggingface_hub import scan_cache_dir
        enc = next((r.size_on_disk for r in scan_cache_dir().repos if r.repo_id == LAYA_ID), 0)
    except Exception:  # noqa: BLE001
        pass
    return {"heads_mb": heads / 1e6, "encoder_mb": enc / 1e6}


def label_noise() -> dict:
    """70B teacher (and rule router) vs the construction label of registry seeds (the template knows the intent)."""
    rows = [json.loads(l) for l in (MODEL_DIR / "rows.jsonl").open()]
    seeds = [r for r in rows if r.get("seed_category") in SEED_INTENT and r["source"] == "registry_seed"]
    out = {"n": len(seeds), "teacher": float(np.mean([r["gold"]["intent"] == SEED_INTENT[r["seed_category"]]
                                                      for r in seeds])) if seeds else None,
           "rule": float(np.mean([r["rule_raw_intent"] == SEED_INTENT[r["seed_category"]] for r in seeds]))
           if seeds else None}
    per = defaultdict(Counter)
    for r in seeds:
        per[r["seed_category"]][r["gold"]["intent"]] += 1
    out["per_template"] = {k: dict(v.most_common(3)) for k, v in per.items()}
    out["label_status"] = dict(Counter(r["label_status"] for r in rows))
    return out


def construction_scores(ev: list[dict]) -> dict:
    """Rule router and Reflex vs the construction label on eval-split registry seeds (independent of the teacher)."""
    from .common import route_of
    seeds = [p for p in ev if p.get("seed_category") in SEED_INTENT and p.get("source") == "registry_seed"]
    if not seeds:
        return {}
    gi = [SEED_INTENT[p["seed_category"]] for p in seeds]

    def acc(key, d, gold):
        return float(np.mean([_label(p, key, d) == g for p, g in zip(seeds, gold)]))
    return {"n": len(seeds), "rule_intent": acc("rule", "intent", gi), "reflex_intent": acc("reflex", "intent", gi),
            "rule_route": acc("rule", "route", [route_of(g) for g in gi]),
            "reflex_route": acc("reflex", "route", [route_of(g) for g in gi])}


def teacher_latency() -> dict:
    ts = [json.loads(l).get("teacher_s") for l in LFILE.open()]
    ts = [t for t in ts if t]
    return {"p50_s": float(np.percentile(ts, 50)), "p95_s": float(np.percentile(ts, 95))} if ts else {}


def _fmt(x, pct=True):
    if x is None:
        return "–"
    return f"{x:.2f}" if not pct else f"{x:.2f}"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-bench", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(exist_ok=True)
    preds = [json.loads(l) for l in PRED_FILE.open()]
    ev = [p for p in preds if p["split"] == "eval"]
    cal = [p for p in preds if p["split"] == "cal"]
    tr = [p for p in preds if p["split"] == "train"]
    held = [p for p in preds if p["split"] == "heldout"]
    splits = json.loads(SPLITS_FILE.read_text())
    bundle_meta = {}
    try:
        import joblib
        b = joblib.load(HEADS_FILE)
        bundle_meta = {d: {"C": b["heads"][d].get("C"), "T": b["heads"][d]["T"], "classes": b["heads"][d]["classes"]}
                       for d in DECISIONS}
        encoder = b["encoder"]
    except Exception:  # noqa: BLE001
        encoder = "?"
    alt = next((k[len("heads_"):] for k in preds[0] if k.startswith("heads_")), None)

    S = {split: {s: scores(items, s) for s, _ in SYSTEMS + ([(f"heads_{alt}", alt)] if alt else [])}
         for split, items in (("eval", ev), ("heldout", held))}
    before, after = calib(ev, "reflex_uncal"), calib(ev, "reflex")
    reliability_plot(before, after, len(ev))
    held_by_style = {st: scores([p for p in held if p["style"] == st], "reflex") | {
        "_rule": scores([p for p in held if p["style"] == st], "rule")} for st in sorted({p["style"] for p in held})}
    lat = {} if a.no_bench else {"cpu": bench("cpu"), "mps": bench("mps")}
    size = disk_size()
    noise = label_noise()
    cons = construction_scores(ev)
    tlat = teacher_latency()

    R = S["eval"]["reflex"]
    gate = {
        "a_intent_route_ge_0.90": all(R[d] and R[d]["acc"] >= GATE[d] for d in ("intent", "route")),
        "a_missing_slot_ge_0.95": bool(R["missing_slot"] and R["missing_slot"]["acc"] >= GATE["missing_slot"]),
        "b_structural_recall_1.0": R["structural_recall"][0] == 1.0,
        "c_ece_le_0.05": all(after[d]["ece"] <= 0.05 for d in DECISIONS),
        "d_beats_rule_on_heldout": bool(held) and (S["heldout"]["reflex"]["mean_acc"] or 0)
        > (S["heldout"]["rule"]["mean_acc"] or 0),
    }
    passed = all(gate.values())

    L = []
    w = L.append
    w("# Reflex: distilled pre-retrieval router (experiment)\n")
    w(f"Generated by `python -m helix_ai.reflex.train`. Encoder: **{encoder}** (`{LAYA_ID}`, frozen, mean-pooled) + "
      "one logistic-regression head per decision + one temperature per decision. Reference labels: Apertus-70B "
      "teacher (`apertus-v1-5-70b`, temperature 0). Nothing here is wired into the engine.\n")
    w("## Data\n")
    w(f"- usable labelled questions: {len(tr) + len(cal) + len(ev)} (train {len(tr)} / cal {len(cal)} / eval {len(ev)}), "
      f"{len(splits['excluded_near_benchmark'])} more excluded as near-duplicates (BGE-M3 cosine ≥ {splits['sim_exclude']}) "
      "of `practice_set/*.jsonl` and `data/synthetic.jsonl`")
    w(f"- split: {splits['grouping']}; {sum(len(v) for v in splits['groups'].values())} groups, none shared across splits")
    w(f"- held-out set: {len(held)} variants of eval-split questions ("
      + ", ".join(f"{k} {v}" for k, v in Counter(p['style'] for p in held).most_common())
      + "), written by Apertus-8B (codes / numbers checked verbatim), labelled by the same 70B teacher prompt")
    rows_all = tr + cal + ev
    w(f"- languages (train+cal+eval): {dict(Counter(p['lang'] for p in rows_all).most_common())}; held-out: "
      f"{dict(Counter(p['lang'] for p in held).most_common())}")
    w("- label distribution (train+cal+eval):")
    for d in DECISIONS:
        w(f"  - {d}: " + ", ".join(f"{k} {v}" for k, v in Counter(p['gold'][d] for p in rows_all).most_common()))
    w("")

    w("## Per-decision results on the eval split (vs 70B label)\n")
    w("| decision | Reflex acc | Reflex macro-F1 | rule acc | rule macro-F1 | zero-shot Laya acc | "
      f"{alt} heads acc | n |")
    w("|---|---|---|---|---|---|---|---|")
    for d in DECISIONS:
        r, ru, z, b = (S["eval"][k][d] for k in ("reflex", "rule", "zero_shot", f"heads_{alt}"))
        w(f"| {d} | {r['acc']:.3f} | {r['macro_f1']:.3f} | {ru['acc']:.3f} | {ru['macro_f1']:.3f} | "
          f"{z['acc'] if z else float('nan'):.3f} | {b['acc']:.3f} | {r['n']} |")
    sr, n_ss = R["structural_recall"]
    w(f"\nrisk = structural_safety recall on eval: Reflex **{_fmt(sr)}** (n = {n_ss}), rule "
      f"{_fmt(S['eval']['rule']['structural_recall'][0])}, zero-shot "
      f"{_fmt(S['eval']['zero_shot']['structural_recall'][0])}. On held-out: Reflex "
      f"{_fmt(S['heldout']['reflex']['structural_recall'][0])} (n = {S['heldout']['reflex']['structural_recall'][1]}).\n")

    w("## Calibration (eval split, temperature fitted on cal)\n")
    w("| decision | T | ECE before | ECE after |")
    w("|---|---|---|---|")
    for d in DECISIONS:
        w(f"| {d} | {bundle_meta.get(d, {}).get('T', float('nan')):.2f} | {before[d]['ece']:.3f} | {after[d]['ece']:.3f} |")
    w(f"\n![reliability]({PLOT.name})\n")
    w(f"ECE uses 10 equal-width bins on top-label confidence; with n = {len(ev)} each bin holds few items, so "
      "single-digit ECE differences are within noise.\n")

    w("## Latency, size, memory\n")
    if lat:
        w("| device | p50 ms | p95 ms | load s | peak RSS MB |")
        w("|---|---|---|---|---|")
        for k, v in lat.items():
            if "error" in v:
                w(f"| {k} | error: {v['error']} | | | |")
            else:
                w(f"| {k} | {v['p50_ms']} | {v['p95_ms']} | {v['load_s']} | {v['peak_rss_mb']} |")
        w(f"\n{next(iter(lat.values())).get('n', 200)} single queries each (batch size 1, after 10 warm-up queries), "
          "measured in a fresh process per device on a MacBook M1 Pro (16 GB). Peak RSS is the whole Python process "
          "(torch + encoder + heads).")
    else:
        w("Benchmark skipped (`--no-bench`).")
    w(f"\nOn disk: encoder {size['encoder_mb']:.0f} MB (HF cache), heads {size['heads_mb']:.2f} MB. "
      + (f"For scale: the 70B teacher took p50 {tlat['p50_s']:.1f} s / p95 {tlat['p95_s']:.1f} s per label." if tlat else "")
      + "\n")

    w("## Four-row comparison (all scored against the 70B label)\n")
    w("Mean accuracy over the five decisions; per-decision accuracy in brackets "
      "(intent / missing_slot / risk / route / products).\n")
    w("| system | eval split | held-out paraphrase / spoken / multilingual |")
    w("|---|---|---|")
    for s, name in SYSTEMS:
        cells = []
        for split in ("eval", "heldout"):
            x = S[split][s]
            cells.append("–" if x["mean_acc"] is None else
                         f"{x['mean_acc']:.3f} ({' / '.join(f'{x[d]['acc']:.2f}' for d in DECISIONS)})")
        w(f"| {name} | {cells[0]} | {cells[1]} |")
    w(f"\nn: eval {len(ev)}, held-out {len(held)}. Row 1 is 1.000 by definition; how trustworthy that reference is "
      "is in the label-noise section below.\n")
    if held_by_style:
        w("Held-out by style (mean accuracy over decisions, Reflex vs rule router):\n")
        w("| style | n | Reflex | rule |")
        w("|---|---|---|---|")
        for st, v in held_by_style.items():
            n = sum(p["style"] == st for p in held)
            w(f"| {st} | {n} | {v['mean_acc']:.3f} | {v['_rule']['mean_acc']:.3f} |")
        w("")

    w("## Where it fails (Reflex, eval + held-out; codes and numbers masked)\n")
    w("| decision | 70B label → Reflex | count | examples |")
    w("|---|---|---|---|")
    full = ["# Reflex failures (unmasked, stays in data/)\n"]
    for (d, g, y), ps in confusions(ev + held):
        ex = ps[:3]
        w(f"| {d} | {g} → {y} | {len(ps)} | " + "<br>".join(
            f"[{p['lang']}{'/' + p['style'] if p.get('style') else ''}] {mask(p['question'])}".replace("|", "/")
            for p in ex) + " |")
        full.append(f"## {d}: {g} → {y} ({len(ps)})\n" + "\n".join(f"- [{p['lang']}] {p['question']}" for p in ps) + "\n")
    FULL_FAILS.write_text("\n".join(full))
    w(f"\nFull unmasked list: `{FULL_FAILS.relative_to(settings.data_dir.parent) if FULL_FAILS.is_relative_to(settings.data_dir.parent) else FULL_FAILS}`.\n")

    w("## Honest notes\n")
    w(f"- **Data size.** {len(tr)} training questions for 19 intents; several intents have 0–3 training examples "
      f"({', '.join(k for k in LABELS['intent'] if sum(p['gold']['intent'] == k for p in tr) <= 3)}). The model cannot "
      "predict a class it never saw in train. Eval n = "
      f"{len(ev)}: one question is {100 / max(1, len(ev)):.1f} accuracy points; confidence intervals are wide "
      f"(±{196 * np.sqrt(0.25 / max(1, len(ev))):.0f} points at worst).")
    if noise["n"]:
        w(f"- **Label noise.** On {noise['n']} registry-seed questions whose intent is known by construction, the 70B "
          f"teacher agrees {noise['teacher']:.0%} of the time; the rule router {noise['rule']:.0%}. Teacher intents per "
          "template: " + "; ".join(f"{k}: {v}" for k, v in noise["per_template"].items())
          + ". Reflex learns (and is scored on) these teacher mistakes, so rule-vs-teacher disagreement is largely "
          "teacher error, and the 0.90 intent / route gate is partly a gate on the teacher, not the student.")
        if cons:
            w(f"- **Against construction labels** (eval-split registry seeds, n = {cons['n']}; intent and route derived "
              f"from the template): rule router intent {cons['rule_intent']:.2f} / route {cons['rule_route']:.2f}; "
              f"Reflex intent {cons['reflex_intent']:.2f} / route {cons['reflex_route']:.2f}. On questions whose answer "
              "is known, the rule router is the better router; Reflex inherits the teacher's confusions.")
    w(f"- {noise['label_status'].get('schema_echo', 0)} of the used teacher outputs came back as a schema echo (values under `properties`); they are kept when every value "
      "is a valid enum, exactly like direct outputs. Invalid labels were dropped (counts printed by train).")
    w("- The teacher label for `missing_slot` is only set when its outcome is `clarify`; slots use a fixed priority "
      "(product_code > fastening_system > sleeve_code > fastener_code > substrate > buildup_mm).")
    w("- `products` is yes/no only (any product code / item / material number named); the codes themselves must come "
      "from the registry alias table. Too little data for per-code multi-label.")
    w("- Held-out variants are LLM-written, not real field transcripts; spoken-style is simulated text, not ASR output. "
      "Their 70B labels carry the same noise as above.")
    w("- Not tested: real users, real speech-to-text errors, Swiss German beyond a few generated variants, questions "
      "with images, the effect on end-to-end answer quality (Reflex is not wired in), and the official test split.")
    w(f"- Heads C picked on the calibration split by macro-F1, then T fitted on the same split: "
      + ", ".join(f"{d} C={m['C']}" for d, m in bundle_meta.items()) + ". Eval was never used for any choice.\n")

    w("## Gate\n")
    w("| criterion | value | pass |")
    w("|---|---|---|")
    w(f"| (a) intent acc ≥ 0.90 | {R['intent']['acc']:.3f} | {'yes' if R['intent']['acc'] >= 0.90 else 'no'} |")
    w(f"| (a) route acc ≥ 0.90 | {R['route']['acc']:.3f} | {'yes' if R['route']['acc'] >= 0.90 else 'no'} |")
    w(f"| (a) missing_slot acc ≥ 0.95 | {R['missing_slot']['acc']:.3f} | {'yes' if gate['a_missing_slot_ge_0.95'] else 'no'} |")
    w(f"| (b) structural_safety recall = 1.0 | {_fmt(sr)} (n = {n_ss}) | {'yes' if gate['b_structural_recall_1.0'] else 'no'} |")
    w(f"| (c) ECE ≤ 0.05 after calibration (all decisions) | max {max(after[d]['ece'] for d in DECISIONS):.3f} | "
      f"{'yes' if gate['c_ece_le_0.05'] else 'no'} |")
    hr, hu = S["heldout"]["reflex"]["mean_acc"], S["heldout"]["rule"]["mean_acc"]
    w(f"| (d) beats rule router on held-out (mean acc) | {_fmt(hr)} vs {_fmt(hu)} | {'yes' if gate['d_beats_rule_on_heldout'] else 'no'} |")
    rec = "**REFLEX_ENABLED=on**" if passed else "**keep off, show as experiment**"
    w(f"\nRecommendation: {rec}.")
    if not passed:
        w("Failed: " + ", ".join(k for k, v in gate.items() if not v) + ".")
    REPORT.write_text("\n".join(L) + "\n")

    metrics = {"encoder": encoder, "n": {"train": len(tr), "cal": len(cal), "eval": len(ev), "heldout": len(held)},
               "eval": {s: {d: S["eval"][s][d] for d in DECISIONS} | {"structural_recall": S["eval"][s]["structural_recall"],
                                                                      "mean_acc": S["eval"][s]["mean_acc"]} for s in S["eval"]},
               "heldout": {s: {"mean_acc": S["heldout"][s]["mean_acc"],
                               **{d: S["heldout"][s][d] for d in DECISIONS}} for s in S["heldout"]},
               "ece": {d: {"before": before[d]["ece"], "after": after[d]["ece"]} for d in DECISIONS},
               "latency": lat, "size": size, "label_noise": noise, "construction": cons, "gate": gate, "recommendation": rec.strip("*")}
    METRICS.write_text(json.dumps(metrics, indent=1, default=float))
    print(json.dumps({"eval_acc": {d: round(R[d]["acc"], 3) for d in DECISIONS},
                      "eval_macro_f1": {d: round(R[d]["macro_f1"], 3) for d in DECISIONS},
                      "structural_recall": R["structural_recall"],
                      "ece_after": {d: round(after[d]["ece"], 3) for d in DECISIONS},
                      "latency_p50": {k: v.get("p50_ms") for k, v in lat.items()},
                      "four_rows": {s: {"eval": S["eval"][s]["mean_acc"], "heldout": S["heldout"][s]["mean_acc"]}
                                    for s, _ in SYSTEMS},
                      "gate": gate, "recommendation": rec.strip("*")}, indent=1, default=float))


if __name__ == "__main__":
    main()
