"""LLM clarification detector (one measurement; prompt committed before the first run, no tuning after).

Given a question: does it lack information needed to answer it (needs_clarification yes / no) and, if so, which
slot is missing first? One-line definitions + 2 examples per slot value, all taken from TRAINING-split template
instances (templates.TPL / templates.CTR; none of them is a gold item, none comes from fresh60).

    uv run python -m helix_ai.reflex.clarify_llm [--concurrency 4]

Runs apertus-v1-5-8b and apertus-v1-5-70b-thinking on fresh60 (data/reflex/fresh60.jsonl, uncertainty-probe dev set,
never committed) and on gold (gold_eval rows of data/models/reflex/rows.jsonl). Temperature 0, LLM calls cached in
data/cache. Per-item outputs → data/models/reflex/clarify_llm_<set>_<model>.jsonl; numbers (accuracy, yes-recall,
yes-precision, missing_slot accuracy, p50 latency of uncached calls, invalid count) → outputs/reflex_clarify_llm.json
and outputs/reflex_clarify_llm.md. An invalid / unparseable answer is scored as no / none and counted.
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import llm
from .common import MODEL_DIR, REFLEX_DATA, ROWS_FILE, SLOTS_V2

MODELS = ["apertus-v1-5-8b", "apertus-v1-5-70b-thinking"]
FRESH = REFLEX_DATA / "fresh60.jsonl"
OUT_DIR = MODEL_DIR

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["needs_clarification", "missing_slot"],
    "properties": {
        "needs_clarification": {"type": "string", "enum": ["yes", "no"]},
        "missing_slot": {"type": "string", "enum": SLOTS_V2},
    },
}

PROMPT = """You check questions sent to an SFS flat-roof fastening assistant (fasteners, sleeves, stress plates,
installation tools; systems isofast, isotak, isoweld). Decide whether the question lacks information that is needed
to answer it, so the assistant must ask the user back first.

needs_clarification: yes if the question cannot be answered until the user says which product, which substrate,
which build-up thickness or which membrane; no if everything the answer depends on is given, or if the question is
about price, stock, delivery or ordering (those are refused, not clarified).
missing_slot: the first missing piece the answer depends on, in this order: product_code | membrane | substrate |
buildup_mm; none if needs_clarification is no.

- product_code: the user does not say which product, screw or sleeve is meant.
  e.g. "What speed do I set on the screwdriver for steel deck?" | "Passt die ASTL-75 zu unseren Schrauben?"
- membrane: the membrane type (PVC, TPO/FPO, EPDM, bitumen) is needed but not given.
  e.g. "What pull-through value does isoweld reach with a 1.8 mm membrane?" | "Wie viel Durchzugskraft schafft
  isoweld auf einer Bahn von 1,8 mm?"
- substrate: the deck (steel deck, timber, concrete) is needed but not given.
  e.g. "What screw length do I need for 220 mm of insulation?" | "Wie lang muss der Befestiger bei 100 mm Aufbau sein?"
- buildup_mm: the insulation / build-up thickness is needed but not given.
  e.g. "How long does the sleeve need to be on concrete?" | "Wie lang muss der Befestiger auf Beton sein?"
- none: nothing needed is missing.
  e.g. "Which fastener and sleeve do I need for a 120 mm build-up on steel deck?" | "Do you have the TPR-6,3 in
  stock right now?"

Return JSON with needs_clarification and missing_slot."""


def ask(question: str, model: str) -> dict:
    t0 = time.perf_counter()
    try:
        raw, res = llm.chat_json([{"role": "system", "content": PROMPT}, {"role": "user", "content": question}],
                                 SCHEMA, name="clarify_detector", model=model,
                                 max_tokens=3000 if "thinking" in model else 300)
        cached, lat = bool(res.cached), float(res.latency_s)
    except Exception as e:  # noqa: BLE001
        return {"valid": False, "error": repr(e)[:200], "latency_s": time.perf_counter() - t0, "cached": False,
                "needs_clarification": "no", "missing_slot": "none"}
    if isinstance(raw, dict) and "needs_clarification" not in raw and isinstance(raw.get("properties"), dict):
        raw = raw["properties"]  # schema echo
    ok = isinstance(raw, dict) and raw.get("needs_clarification") in ("yes", "no") and raw.get("missing_slot") in SLOTS_V2
    nc = raw["needs_clarification"] if ok else "no"
    ms = (raw["missing_slot"] if nc == "yes" else "none") if ok else "none"
    return {"valid": ok, "raw": raw if not ok else None, "latency_s": lat, "cached": cached,
            "needs_clarification": nc, "missing_slot": ms}


def score(preds: list[dict], gold: list[dict]) -> dict:
    yg = np.array([g["needs_clarification"] == "yes" for g in gold])
    yp = np.array([p["needs_clarification"] == "yes" for p in preds])
    lat = [p["latency_s"] for p in preds if not p["cached"]]
    return {"n": len(gold), "n_yes_gold": int(yg.sum()),
            "nc_acc": float((yg == yp).mean()),
            "yes_recall": float((yg & yp).sum() / max(1, yg.sum())),
            "yes_precision": float((yg & yp).sum() / max(1, yp.sum())) if yp.sum() else None,
            "missing_slot_acc": float(np.mean([p["missing_slot"] == g["missing_slot"] for p, g in zip(preds, gold)])),
            "p50_latency_s": float(np.median(lat)) if lat else None, "n_uncached": len(lat),
            "invalid": sum(not p["valid"] for p in preds)}


def main(argv=None) -> None:
    from pathlib import Path
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args(argv)
    outputs = Path(__file__).resolve().parents[3] / "outputs"
    fresh = [json.loads(l) for l in FRESH.open() if l.strip()]
    fresh = [{"id": f"fresh60-{k:02d}", "question": r["question"], "lang": r["lang"],
              "gold": {"needs_clarification": r["needs_clarification"], "missing_slot": r["missing_slot"]}}
             for k, r in enumerate(fresh, 1)]
    gold = [{"id": r["id"], "question": r["question"], "lang": r["lang"],
             "gold": {d: r["gold"][d] for d in ("needs_clarification", "missing_slot")}}
            for r in (json.loads(l) for l in ROWS_FILE.open()) if r["set"] == "gold_eval"]
    res = {"concurrency": a.concurrency, "prompt_file": "src/helix_ai/reflex/clarify_llm.py", "results": {}}
    for model in MODELS:
        for name, items in (("fresh60", fresh), ("gold", gold)):
            t0 = time.time()
            with ThreadPoolExecutor(max_workers=a.concurrency) as ex:
                preds = list(ex.map(lambda it: ask(it["question"], model), items))
            with (OUT_DIR / f"clarify_llm_{name}_{model}.jsonl").open("w") as f:
                for it, p in zip(items, preds):
                    f.write(json.dumps({"id": it["id"], "gold": it["gold"], **p}, ensure_ascii=False) + "\n")
            s = score(preds, [it["gold"] for it in items])
            s["wall_s"] = round(time.time() - t0, 1)
            if name == "fresh60":
                s["errors"] = [{"n": k + 1, "gold": f"{it['gold']['needs_clarification']}/{it['gold']['missing_slot']}",
                                "pred": f"{p['needs_clarification']}/{p['missing_slot']}"}
                               for k, (it, p) in enumerate(zip(items, preds))
                               if p["needs_clarification"] != it["gold"]["needs_clarification"]]
            res["results"].setdefault(model, {})[name] = s
            print(model, name, {k: v for k, v in s.items() if k != "errors"}, flush=True)
    (outputs / "reflex_clarify_llm.json").write_text(json.dumps(res, indent=1))
    write_md(res, outputs / "reflex_clarify_llm.md")


def write_md(res, path) -> None:
    f3 = lambda v: "–" if v is None else f"{v:.3f}"  # noqa: E731
    L = ["# LLM clarification detector (one measurement)\n",
         "Prompt (`src/helix_ai/reflex/clarify_llm.py`) committed before the first run; nothing tuned after. One-line "
         "definitions + 2 examples per slot value from training-split template instances. Temperature 0. fresh60 = "
         "uncertainty-probe dev set (ChatGPT-generated questions, dev only, no SFS documents shared; labels checked "
         "by hand; never committed). Invalid answers count as no / none. Latency: median of uncached calls at "
         f"concurrency {res['concurrency']} against the shared gateway.\n",
         "| model | set | n (yes) | nc acc | yes-recall | yes-precision | missing_slot acc | p50 latency s | invalid |",
         "|---|---|---|---|---|---|---|---|---|"]
    for m, d in res["results"].items():
        for name, s in d.items():
            L.append(f"| {m} | {name} | {s['n']} ({s['n_yes_gold']}) | {s['nc_acc']:.3f} | {s['yes_recall']:.2f} | "
                     f"{f3(s['yes_precision'])} | {s['missing_slot_acc']:.3f} | {f3(s['p50_latency_s'])} | {s['invalid']} |")
    L.append("\nFor comparison (needs_clarification acc / yes-recall): Reflex v3 fresh60 0.533 / 0.07, gold 0.975 / 1.00; "
             "rule router fresh60 0.517 / 0.03, gold 0.899 / 0.00 (`reflex_gate.md`).\n")
    for m, d in res["results"].items():
        e = d["fresh60"].get("errors", [])
        L.append(f"{m}, fresh60 needs_clarification errors ({len(e)}): "
                 + ", ".join(f"{x['n']} [{x['gold']} → {x['pred']}]" for x in e) + ".\n")
    path.write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
