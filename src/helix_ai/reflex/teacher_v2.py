"""Reflex v2 teacher: Apertus-70B-thinking with a short definition + 2 examples per coarse class.

Used ONLY for page-derived open questions (template seeds and their variants carry their template label) and, for the
report, on the gold set (old prompt vs new prompt). Examples come from the practice training sets (never the test set).
Writes data/reflex/v2_teacher_r2.jsonl (append-only; the old label files are never touched).

    uv run python -m helix_ai.reflex.teacher_v2 [--concurrency 3]
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import llm
from .common import INTENTS_V2, REFLEX_DATA, SLOTS_V2, labels_v2

MODEL = "apertus-v1-5-70b-thinking"
OUT = REFLEX_DATA / "v2_teacher_r2.jsonl"  # r2: user risk rule; v2_teacher.jsonl (r1) is kept
_lock = threading.Lock()

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["intent", "missing_slot", "risk_structural", "has_product_code"],
    "properties": {
        "intent": {"type": "string", "enum": INTENTS_V2},
        "missing_slot": {"type": "string", "enum": SLOTS_V2},
        "risk_structural": {"type": "string", "enum": ["yes", "no"]},
        "has_product_code": {"type": "string", "enum": ["yes", "no"]},
    },
}

PROMPT = """You label user questions for the router of an SFS flat-roof fastening assistant (fasteners, sleeves, stress
plates, installation tools; systems isofast, isotak, isoweld). Label what the user ASKS, not whether it can be answered.

intent (exactly one):
- lookup: a fact about a named product or number: lengths, material/article number, material, coating, packing unit,
  a value from a table.
  e.g. "Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die 300 mm?" | "Suche mir die Bezeichnung für diese Artikelnummer 1814780"
- compare: the difference between products or systems. e.g. "What is the difference between isofast, isotak and isoweld?" | "Was ist der Unterschied zwischen isotak und isofast?"
- select: which product(s) to choose for a build-up, substrate, board or membrane, or what goes with a product.
  e.g. "Welche TIA und Tüllenlänge brauche ich für 250 mm Aufbau auf Beton?" | "Welchen Lastverteilteller sollte ich auf harten Untergründen wie einem Aquapanel einsetzen?"
- install: how to install: setting speed, tool, drill bit, pre-drilling. e.g. "Welche Drehzahl und welches Gerät empfiehlt SFS zum Setzen der BS-6,1 in Holz?" | "Muss ich bei einer 12,5 mm Knauf Aquapanel Deckplatte mit dem isotak Tüllensystem vorbohren?"
- policy_refusal: price, price list, EAN/GTIN, delivery/stock, or a structural design calculation (wind load, fasteners per m²).
  e.g. "Was kostet die BS-6,1×100 pro 100 Stück?" | "Welche Windsoglast habe ich auf einem 24 m hohen Gebäude in Zone 2?"
- out_of_scope: not about SFS fastening products. e.g. "Does SFS supply the insulation boards as well?" | "Which membrane brand is best for a green roof?"
- ask_back_needed: cannot be answered at all until the user says which product, substrate, build-up or membrane.
  e.g. "Passt die Tülle auf unsere Schraube?" | "Welche Schraubenlänge brauche ich auf Stahltrapezblech?"
- open: any other question about the products, documents, safety or properties.
  e.g. "Sind auch lackierte SFS Flachdachbefestiger erhältlich?" | "Nehmen isotak Tüllen bei Verschweißen von Bitumenbahnen mit offener Flamme Schaden?"
missing_slot: for ask_back_needed only, the first missing piece: product_code | substrate | buildup_mm | membrane; else none.
risk_structural: yes if the answer gives or depends on a load/holding value (pull-out, pull-through, wind load), a
  length or clamping choice for a specific build-up, a suitability judgement for a specific substrate, or a deviation
  from installation limits; no for product/combination lists, tool use, tool electrical safety, warranty/disclaimer
  and spec values not tied to a build-up. e.g. yes: "Qual è il valore di estrazione della BS-6,1 su calcestruzzo?";
  no: "Welche Tüllen und Teller passen zur BS-6,1?"
has_product_code: yes if the question names an SFS product code, item or material/article number (BS-6,1, RP50n,
  IR2-4,8×80, 1814780); system names alone (isoweld, isotak) are no.
Return JSON."""


def label(question: str) -> tuple[dict | None, dict]:
    t0 = time.perf_counter()
    raw, res = llm.chat_json([{"role": "system", "content": PROMPT}, {"role": "user", "content": question}], SCHEMA,
                             name="router_label_v2", model=MODEL, max_tokens=3000)
    meta = {"secs": round(time.perf_counter() - t0, 2)}
    if isinstance(raw, dict) and "intent" not in raw and isinstance(raw.get("properties"), dict):
        raw, meta["schema_echo"] = raw["properties"], True
    if not isinstance(raw, dict) or raw.get("intent") not in INTENTS_V2 or raw.get("missing_slot") not in SLOTS_V2 \
            or raw.get("risk_structural") not in ("yes", "no") or raw.get("has_product_code") not in ("yes", "no"):
        return None, meta | {"raw": raw}
    d = labels_v2(raw["intent"], raw["missing_slot"], raw["risk_structural"] == "yes", raw["has_product_code"] == "yes")
    return d, meta


def done() -> dict[str, dict]:
    out = {}
    if OUT.exists():
        for line in OUT.open():
            try:
                d = json.loads(line)
                out[d["id"]] = d
            except json.JSONDecodeError:
                continue
    return out


def run(items: list[dict], concurrency: int = 3) -> dict[str, dict]:
    """items: [{id, question}] → labels (cached in OUT; only missing ids are sent)."""
    have = done()
    todo = [it for it in items if it["id"] not in have]
    if todo:
        print(f"teacher v2: labelling {len(todo)} ({len(have)} cached)", flush=True)

    def work(it):
        lab, meta = label(it["question"])
        return {"id": it["id"], "question": it["question"], "label": lab, "model": MODEL, **meta}

    n = 0
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        for f in as_completed([ex.submit(work, it) for it in todo]):
            try:
                rec = f.result()
            except Exception as e:  # noqa: BLE001  (redone next run)
                print("teacher v2 error:", repr(e)[:160], flush=True)
                continue
            with _lock, OUT.open("a") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            have[rec["id"]] = rec
            n += 1
            if n % 20 == 0:
                print(f"teacher v2: {n}/{len(todo)}", flush=True)
    return have


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--probe", help="label one question and print it")
    a = ap.parse_args()
    if a.probe:
        print(label(a.probe))
        return
    from .build import QFILE
    qs = [json.loads(l) for l in QFILE.open()]
    run([{"id": q["id"], "question": q["question"]} for q in qs if q.get("source") == "page_seed" and q.get("question")],
        a.concurrency)


if __name__ == "__main__":
    main()
