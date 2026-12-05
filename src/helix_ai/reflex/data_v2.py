"""Reflex v2 data: label pool with provenance, stable group split, 8B variants with inherited labels.

Label priority (never overwrites data/reflex/questions.jsonl / labels.jsonl):
  a) template seeds (v2_seeds.jsonl + old synth seeds)            label_src = template
  b) 8B paraphrase / spoken / translated variants of a seed       label_src = inherited (v2_variants.jsonl)
  c) page-derived open questions → Apertus-70B-thinking, new prompt label_src = teacher_v2 (v2_teacher.jsonl)
     overridden by a human correction in gold40.jsonl            label_src = gold40
Split: whole (template, product family) groups, by a stable hash: eval 20 % / cal 20 % / train 60 %. Variants share their
seed's group. Variants of eval-split seeds form the held-out spoken / paraphrase / multilingual set.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .. import llm
from ..config import settings
from .build import QFILE, _kept
from .common import INTENTS_V2, REFLEX_DATA, labels_v2
from .data import OTHER, STYLE_SCHEMA, _family, _style_prompt
from .templates import CTR, CTR_FILE, SEEDS_FILE, TPL, old_seeds

VARIANTS_FILE = REFLEX_DATA / "v2_variants.jsonl"
CTR_VARIANTS_FILE = REFLEX_DATA / "v21_ctr_variants.jsonl"
GOLD40_FILE = REFLEX_DATA / "gold40.jsonl"
from .teacher_v2 import OUT as TEACHER_FILE  # noqa: E402  (r2 labels)
FAST = "apertus-v1-5-8b"
TARGET_PER_INTENT = 75  # seeds + variants in train + cal


def split_of(group: str) -> str:
    h = int(hashlib.sha1(group.encode()).hexdigest()[:8], 16) % 100
    return "eval" if h < 20 else "cal" if h < 40 else "train"


def _jsonl(path):
    if not path.exists():
        return []
    out = []
    for line in path.open():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def ctr_split(group: str) -> str:
    """v2.1 contrastive templates are TRAINING data: train / cal only, never eval."""
    h = int(hashlib.sha1(group.encode()).hexdigest()[:8], 16) % 100
    return "cal" if h < 33 else "train"


def seeds(v21: bool = True) -> list[dict]:
    rows = _jsonl(SEEDS_FILE) + old_seeds()
    for r in rows:
        if r["template"] in TPL:  # the template table in code is the label source (e.g. open_material -> lookup)
            r["gold"] = dict(TPL[r["template"]][0])
        r["group"] = f"{r['template']}|{r['family']}"
        r["split"] = split_of(r["group"])
    if v21:
        for r in _jsonl(CTR_FILE):
            r["gold"] = dict(CTR[r["template"]][0])
            r["group"] = f"{r['template']}|{r['family']}"
            r["split"] = ctr_split(r["group"])
            rows.append(r)
    return rows


def page_items() -> list[dict]:
    """Page-derived open questions, labelled by teacher v2 (if available) and gold40 (if available)."""
    teach = {d["id"]: d for d in _jsonl(TEACHER_FILE) if d.get("label")}
    gold = {d["id"]: d for d in _jsonl(GOLD40_FILE)}
    out = []
    for q in _jsonl(QFILE):
        if q.get("source") != "page_seed" or not q.get("question"):
            continue
        r = {"id": q["id"], "question": q["question"], "lang": q.get("lang", "EN"), "source": "page_seed",
             "template": "page", "family": _family(q.get("src")), "teacher_v2": (teach.get(q["id"]) or {}).get("label")}
        r["group"] = f"page|{r['family']}"
        r["split"] = split_of(r["group"])
        if q["id"] in gold:
            g = gold[q["id"]]
            r["gold"], r["label_src"] = g["label"], "gold40"
        elif r["teacher_v2"]:
            r["gold"], r["label_src"] = r["teacher_v2"], "teacher_v2"
        else:
            r["gold"], r["label_src"] = None, "unlabelled"
        out.append(r)
    return out


def variants(v21: bool = True) -> list[dict]:
    out = [v for v in _jsonl(VARIANTS_FILE) if v.get("question")]
    return out + ([v for v in _jsonl(CTR_VARIANTS_FILE) if v.get("question")] if v21 else [])


def gen_ctr_variants(concurrency: int = 6) -> None:
    """v2.1: one 8B paraphrase per contrastive seed (styles rotate spoken / paraphrase / multilingual); the label is
    inherited from the seed, the split stays train / cal. Resumable."""
    S = [s for s in seeds() if s["template"] in CTR]
    have = {v["vid"] for v in _jsonl(CTR_VARIANTS_FILE)}
    styles = ["spoken", "paraphrase", "multilingual"]
    todo = []
    for k, s in enumerate(sorted(S, key=lambda s: s["id"])):
        style = styles[k % 3]
        lang = s["lang"] if s["lang"] in OTHER else "EN"
        target = OTHER[lang][k % 4] if style == "multilingual" else lang
        i = hashlib.sha1(f"v21var|{s['id']}|{style}|{target}".encode()).hexdigest()[:12]
        if i not in have:
            todo.append((i, s, style, lang, target))
    print(f"ctr variants: generating {len(todo)}", flush=True)
    _write_variants(todo, CTR_VARIANTS_FILE, "variant_v21", concurrency)


def _write_variants(todo, path, source, concurrency) -> None:
    def work(job):
        i, s, style, lang, target = job
        try:
            out, _ = llm.chat_json([{"role": "system", "content": _style_prompt(style, lang, target)},
                                    {"role": "user", "content": s["question"]}], STYLE_SCHEMA,
                                   name="reflex_variant_v2", model=FAST, max_tokens=160)
        except Exception as e:  # noqa: BLE001
            print("variant error:", repr(e)[:120], flush=True)
            return None
        q = ((out or {}).get("question") or "").strip()
        ok = bool(q) and q != s["question"] and _kept(s["question"], q)
        return {"vid": i, "id": i, "parent": s["id"], "question": q if ok else None, "style": style, "lang": target,
                "source": source, "template": s["template"], "family": s["family"], "group": s["group"],
                "split": s["split"], "gold": s["gold"], "label_src": "inherited"}

    with ThreadPoolExecutor(max_workers=concurrency) as ex, path.open("a") as f:
        for rec in ex.map(work, todo):
            if rec:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()


def gen_variants(concurrency: int = 3, seed: int = 5) -> None:
    """Held-out: one variant per eval-split seed (styles rotate). Train/cal: variants of seeds of intents below
    TARGET_PER_INTENT until they reach it. Label and group inherited from the seed. Resumable."""
    rng = random.Random(seed)
    S = seeds()
    have = {v["vid"] for v in _jsonl(VARIANTS_FILE)}
    styles = ["spoken", "paraphrase", "multilingual"]
    jobs = []
    ev = sorted([s for s in S if s["split"] == "eval"], key=lambda s: s["id"])
    for k, s in enumerate(ev):
        jobs.append((s, styles[k % 3], k))
    trc = [s for s in S if s["split"] != "eval"]
    cnt = Counter(s["gold"]["intent"] for s in trc)
    cnt.update(v["gold"]["intent"] for v in variants() if v["split"] != "eval")
    for intent in INTENTS_V2:
        pool = sorted([s for s in trc if s["gold"]["intent"] == intent], key=lambda s: s["id"])
        rng.shuffle(pool)
        need = max(0, TARGET_PER_INTENT - cnt[intent])
        for k in range(min(need, 2 * len(pool))):
            jobs.append((pool[k % len(pool)], styles[(k // max(1, len(pool)) + k) % 3], k))

    def vid(s, style, k):
        lang = s["lang"] if s["lang"] in OTHER else "EN"
        target = OTHER[lang][k % 4] if style == "multilingual" else lang
        return hashlib.sha1(f"v2var|{s['id']}|{style}|{target}".encode()).hexdigest()[:12], lang, target

    todo = []
    for s, style, k in jobs:
        i, lang, target = vid(s, style, k)
        if i not in have:
            have.add(i)
            todo.append((i, s, style, lang, target))
    print(f"variants: generating {len(todo)}", flush=True)

    def work(job):
        i, s, style, lang, target = job
        try:
            out, _ = llm.chat_json([{"role": "system", "content": _style_prompt(style, lang, target)},
                                    {"role": "user", "content": s["question"]}], STYLE_SCHEMA,
                                   name="reflex_variant_v2", model=FAST, max_tokens=160)
        except Exception as e:  # noqa: BLE001
            print("variant error:", repr(e)[:120], flush=True)
            return None
        q = ((out or {}).get("question") or "").strip()
        ok = bool(q) and q != s["question"] and _kept(s["question"], q)
        return {"vid": i, "id": i, "parent": s["id"], "question": q if ok else None, "style": style, "lang": target,
                "source": "variant_v2", "template": s["template"], "family": s["family"], "group": s["group"],
                "split": s["split"], "gold": s["gold"], "label_src": "inherited"}

    with ThreadPoolExecutor(max_workers=concurrency) as ex, VARIANTS_FILE.open("a") as f:
        for n, rec in enumerate(ex.map(work, todo), 1):
            if rec:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
            if n % 50 == 0:
                print(f"variants: {n}/{len(todo)}", flush=True)


def pool(include_unlabelled: bool = False) -> list[dict]:
    """All rows; a hand label in gold40.jsonl overrides any other label (template, inherited or teacher)."""
    S = seeds()
    seed_gold = {s["id"]: s["gold"] for s in S}
    rows = S + variants() + page_items()
    gold = {d["id"]: d for d in _jsonl(GOLD40_FILE)}
    for r in rows:
        if r.get("label_src") == "inherited" and r.get("parent") in seed_gold:
            r["gold"] = dict(seed_gold[r["parent"]])  # variants follow their seed's current label
        if r.get("source") == "variant_v1":
            r.setdefault("style", "paraphrase_v1")
        if r["id"] in gold:
            g = gold[r["id"]]["label"]
            r["corrected"] = g != r.get("gold")
            r["gold"], r["label_src"] = g, "gold40"
        elif r.get("parent") in gold and r.get("label_src") == "inherited":
            r["gold"] = gold[r["parent"]]["label"]  # a corrected seed passes its hand label to its variants
    return [r for r in rows if include_unlabelled or r.get("gold")]


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--ctr", action="store_true", help="v2.1: paraphrase the contrastive training seeds only")
    a = ap.parse_args()
    if a.ctr:
        gen_ctr_variants(a.concurrency)
    else:
        gen_variants(a.concurrency)
    P = pool(True)
    print(Counter((r["label_src"], r["split"]) for r in P))
    print(Counter(r["gold"]["intent"] for r in P if r.get("gold")))


if __name__ == "__main__":
    main()


__all__ = ["pool", "seeds", "page_items", "variants", "split_of", "labels_v2", "settings"]


CANDIDATES_FILE = REFLEX_DATA / "gold40_candidates.jsonl"
DEBATABLE = ["synth:not_intended", "pullthrough", "per_m2", "ab_no_product_fit", "sel_by_sub", "predrill",
             "open_material", "ab_no_membrane", "sel_combo", "cmp_sys"]


def gold40_candidates(n: int = 40, per_intent: int = 4, seed: int = 40) -> list[dict]:
    """40 eval-split items for hand checking: page questions stratified by their 70B-thinking intent (up to per_intent
    each), filled with template seeds of the templates whose mapping is most debatable. Near-benchmark items skipped."""
    from .data import max_sim_to_benchmark
    from .train import get_encoder
    rng = random.Random(seed)
    P = [r for r in pool(True) if r["split"] == "eval" and r["label_src"] in ("teacher_v2", "template")]
    sims = max_sim_to_benchmark([r["question"] for r in P], get_encoder)
    P = [r for r, s in zip(P, sims) if s < 0.85]
    pages = [r for r in P if r["label_src"] == "teacher_v2"]
    rng.shuffle(pages)
    out = []
    for intent in INTENTS_V2:
        out += [r for r in pages if r["gold"]["intent"] == intent][:per_intent]
    rest = [r for r in pages if r not in out]
    seeds_ = [r for r in P if r["label_src"] == "template"]
    rng.shuffle(seeds_)
    for t in DEBATABLE:
        if len(out) >= n:
            break
        out += [r for r in seeds_ if r["template"] == t][:1]
    have = Counter(r["gold"]["intent"] for r in out)
    for r in sorted(seeds_, key=lambda r: have[r["gold"]["intent"]]):
        if len(out) >= n:
            break
        if r not in out and have[r["gold"]["intent"]] < per_intent:
            out.append(r)
            have[r["gold"]["intent"]] += 1
    out += rest[: max(0, n - len(out))]
    out = out[:n]
    with CANDIDATES_FILE.open("w") as f:
        for r in out:
            f.write(json.dumps({k: r[k] for k in ("id", "question", "lang", "label_src", "template", "gold")},
                               ensure_ascii=False) + "\n")
    return out
