"""Reflex data: load the 70B-labelled questions, exclude benchmark near-duplicates, grouped split, held-out set.

Gold = the Apertus-70B teacher label (reference), only where it is valid JSON with allowed enum values. Outputs where
the gateway echoed the schema with the values under "properties" are kept (values validated the same way) and counted
separately. The rule router's stored label is carried along for the comparison row.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import llm
from ..config import settings
from .build import LFILE, QFILE, _kept
from .common import (DECISIONS, HELDOUT_FILE, LABELS, MODEL_DIR, rule_decisions, teacher_decisions,
                     teacher_valid)

SIM_EXCLUDE = 0.85


def _family(src) -> str:
    """Product family of the question's source: the product of a product sheet (astl_50, ti_t25_6_3, ...), a section of
    25 pages of a catalogue, or the whole operating manual (one manual = one tool family)."""
    if not src:
        return "none"
    doc, page = str(src[0]), (src[1] if len(src) > 1 and isinstance(src[1], int) else 0)
    m = re.search(r"product_sheets_\d\d_[a-z]+_(.+?)_product_she", doc)
    if m:
        return "sheet:" + m.group(1)
    m = re.search(r"product_sheets_(\d\d_[a-z]+)", doc)
    if m:
        return "sheet:" + m.group(1)
    if doc.startswith("catalogue"):
        return f"cat:{doc[-6:]}:{page // 25}"
    return f"doc:{doc[-6:]}"


def load_rows() -> tuple[list[dict], Counter]:
    qs = {}
    for line in QFILE.open():
        try:
            q = json.loads(line)
        except json.JSONDecodeError:
            continue
        qs[q["id"]] = q
    rows, status = [], Counter()
    seen = set()
    for line in LFILE.open():
        try:
            lab = json.loads(line)
        except json.JSONDecodeError:
            status["invalid:cut_line"] += 1
            continue
        if lab["id"] in seen:
            continue
        seen.add(lab["id"])
        t, st = teacher_valid(lab.get("teacher"))
        status[st] += 1
        if t is None:
            continue
        q = qs.get(lab["id"], {})
        base = qs.get(q.get("parent", ""), q) if q.get("parent") else q  # paraphrases share their seed's group
        cat = base.get("seed_category")
        template = f"seed:{cat}" if cat else "page"
        rows.append({"id": lab["id"], "question": lab["question"], "lang": (lab.get("lang") or t["language"]).upper(),
                     "source": lab["source"], "template": template, "family": _family(base.get("src")),
                     "seed_category": cat, "label_status": st,
                     "gold": teacher_decisions(t), "teacher_outcome": t["outcome"],
                     "rule": rule_decisions(lab["rule"]), "rule_raw_intent": lab["rule"]["intent"]})
    return rows, status


# ------------------------------------------------------------------ benchmark exclusion

def benchmark_questions() -> list[str]:
    """practice_set/*.jsonl (official dev/test questions) + data/synthetic.jsonl (synthetic benchmark)."""
    out = []
    for p in sorted(settings.practice_dir.glob("*.jsonl")) + [settings.data_dir / "synthetic.jsonl"]:
        if p.exists():
            for line in p.open():
                d = json.loads(line)
                q = d.get("Question") or d.get("question")
                if q:
                    out.append(q)
    return out


def embed_cached(enc_name: str, texts: list[str], get_encoder) -> np.ndarray:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(("\x1e".join(texts) + enc_name).encode()).hexdigest()[:12]
    p = MODEL_DIR / f"emb_{enc_name}_{h}.npy"
    if p.exists():
        return np.load(p)
    v = get_encoder(enc_name).embed(texts)
    np.save(p, v)
    return v


def max_sim_to_benchmark(texts: list[str], get_encoder) -> np.ndarray:
    bench = benchmark_questions()
    if not bench or not texts:
        return np.zeros(len(texts))
    a = embed_cached("bge-m3", texts, get_encoder)
    b = embed_cached("bge-m3", bench, get_encoder)
    return (a @ b.T).max(axis=1)


# ------------------------------------------------------------------ split

def grouped_split(rows: list[dict], seed: int = 0) -> None:
    """train / cal / eval ≈ 60 / 20 / 20, whole (template, product family) groups only, stratified by teacher intent."""
    from sklearn.model_selection import StratifiedGroupKFold
    for r in rows:
        r["group"] = f"{r['template']}|{r['family']}"
    y = [r["gold"]["intent"] for r in rows]
    g = [r["group"] for r in rows]
    folds = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed).split(np.zeros(len(rows)), y, g))
    for i, r in enumerate(rows):
        r["split"] = "train"
    for i in folds[0][1]:
        rows[i]["split"] = "eval"
    for i in folds[1][1]:
        rows[i]["split"] = "cal"
    groups = {s: {r["group"] for r in rows if r["split"] == s} for s in ("train", "cal", "eval")}
    assert not (groups["train"] & groups["eval"]) and not (groups["train"] & groups["cal"]) \
        and not (groups["cal"] & groups["eval"]), "group leak across splits"


# ------------------------------------------------------------------ held-out set (paraphrase / spoken / multilingual)

STYLE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["question"],
                "properties": {"question": {"type": "string"}}}
LANG_NAME = {"DE": "German", "EN": "English", "FR": "French", "IT": "Italian", "GSW": "Swiss German dialect"}
OTHER = {"DE": ["FR", "EN", "IT", "GSW"], "EN": ["DE", "FR", "IT", "GSW"], "FR": ["DE", "IT", "EN", "GSW"],
         "IT": ["FR", "DE", "EN", "GSW"]}


def _style_prompt(style: str, lang: str, target: str) -> str:
    keep = "Keep every product code, item code and number EXACTLY as written. Do not add facts. Return JSON."
    if style == "spoken":
        return (f"Rewrite the question as a roofer would say it out loud on site, as a speech-to-text transcript in "
                f"{LANG_NAME[lang]}: all lowercase, little punctuation, a filler word or two, informal, run-on. {keep}")
    if style == "paraphrase":
        return (f"Rewrite the question in {LANG_NAME[lang]} with clearly different words and sentence structure but "
                f"the same meaning, as a busy field engineer would type it. {keep}")
    return f"Translate the question into {LANG_NAME[target]} as a roofer would ask it. {keep}"


def build_heldout(eval_rows: list[dict], concurrency: int = 2) -> list[dict]:
    """Two variants per eval-split question (styles rotate), written by Apertus-8B, kept only if every code/number
    survives, then labelled by the same Apertus-70B teacher prompt and the rule router. Derived only from eval-split
    questions, so no train group leaks in. Cached (data/cache + HELDOUT_FILE); rerun-safe."""
    from ..engine.router import route
    from .build import teacher_label
    have = {}
    if HELDOUT_FILE.exists():
        for line in HELDOUT_FILE.open():
            d = json.loads(line)
            have[d["hid"]] = d
    styles = ["spoken", "paraphrase", "multilingual"]
    jobs = []
    for k, r in enumerate(sorted(eval_rows, key=lambda r: r["id"])):
        for j in (0, 1):
            style = styles[(k + j) % 3]
            lang = r["lang"] if r["lang"] in OTHER else "EN"
            target = OTHER[lang][k % 4] if style == "multilingual" else lang
            hid = hashlib.sha1(f"{r['id']}|{style}|{target}".encode()).hexdigest()[:12]
            if hid not in have:
                jobs.append((hid, r, style, lang, target))

    def work(job):
        hid, r, style, lang, target = job
        out, _ = llm.chat_json([{"role": "system", "content": _style_prompt(style, lang, target)},
                                {"role": "user", "content": r["question"]}], STYLE_SCHEMA, name="reflex_heldout",
                               model=settings.llm_fast_name, max_tokens=160)
        q = ((out or {}).get("question") or "").strip()
        rec = {"hid": hid, "parent": r["id"], "style": style, "lang": target, "question": q or None}
        if not q or q == r["question"] or not _kept(r["question"], q):
            rec["question"], rec["rejected"] = None, True
            return rec
        lab, _ = teacher_label(q)
        ro = route(q)
        rec.update(teacher=lab, rule={"intent": ro.intent, "codes": ro.ent["codes"], "matnos": ro.ent["matnos"],
                                      "items": ro.ent.get("items") or [], "substrate": ro.ent["substrate"],
                                      "missing": ro.missing})
        return rec

    if jobs:
        print(f"held-out: generating + labelling {len(jobs)} variants", flush=True)
        with ThreadPoolExecutor(max_workers=concurrency) as ex, HELDOUT_FILE.open("a") as f:
            for rec in ex.map(lambda j: _safe(work, j), jobs):
                if rec:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
                    have[rec["hid"]] = rec
    parents = {r["id"] for r in eval_rows}
    out, status = [], Counter()
    for d in have.values():
        if d["parent"] not in parents or not d.get("question"):
            status["rejected_or_stale"] += 1
            continue
        t, st = teacher_valid(d.get("teacher"))
        status[st] += 1
        if t is None:
            continue
        out.append({"id": d["hid"], "parent": d["parent"], "question": d["question"], "lang": d["lang"],
                    "style": d["style"], "label_status": st, "gold": teacher_decisions(t),
                    "rule": rule_decisions(d["rule"]), "split": "heldout"})
    print(f"held-out: {len(out)} usable, status {dict(status)}", flush=True)
    return out


def _safe(fn, job):
    try:
        return fn(job)
    except Exception as e:  # noqa: BLE001  (gateway hiccup: redone on the next run)
        print("held-out error:", repr(e)[:160], flush=True)
        return None


def label_counts(rows: list[dict]) -> dict:
    return {"per_decision": {d: dict(Counter(r["gold"][d] for r in rows).most_common()) for d in DECISIONS},
            "per_language": dict(Counter(r["lang"] for r in rows).most_common()),
            "per_source": dict(Counter(r["source"] for r in rows).most_common()),
            "label_status": dict(Counter(r["label_status"] for r in rows).most_common())}


__all__ = ["load_rows", "grouped_split", "build_heldout", "max_sim_to_benchmark", "embed_cached", "label_counts",
           "SIM_EXCLUDE", "LABELS"]
