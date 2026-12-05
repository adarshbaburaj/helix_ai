"""Reflex data, stages R1–R2: question generation + Apertus-70B teacher labels for a fast "reflex" router.

uv run python -m helix_ai.reflex.build --stages r1,r2[,rescore] [--concurrency 2] [--n-per 10] [--n-pages 200]

R1  questions  data/reflex/questions.jsonl
    a) registry seeds (eval/synth templates, DE/EN/FR/IT, every value checked against its source page)
    b) page seeds: Apertus-8B writes one realistic field question per sampled product-sheet / catalogue page
       (open questions the registry cannot template)
    c) paraphrases: Apertus-8B rewrites each seed in a field-engineer voice; kept only if every product code and
       number of the seed survives verbatim
R2  labels     data/reflex/labels.jsonl
    Apertus-70B (temperature 0, JSON schema) labels intent, outcome, entities, missing info; the rule router's label
    is stored next to it (agreement = free signal for where rules and teacher differ).

Resumable: both files are append-only; finished ids are skipped on restart (kill it any time). LLM calls are cached
in data/cache. Concurrency 2 by default so it does not fight the interactive pipeline for the gateway.
Everything stays in data/ (gitignored): the questions quote registry values and page content.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .. import llm
from ..config import settings
from ..engine.router import route
from ..eval import synth as SY
from ..normalize import nfkc

OUT = settings.data_dir / "reflex"
QFILE, LFILE, PROGRESS = OUT / "questions.jsonl", OUT / "labels.jsonl", OUT / "progress.json"
INTENTS = ["policy:price", "policy:ean", "policy:design", "policy:commercial", "out_of_scope", "clarify", "false_premise",
           "lookup_matno", "lookup", "install", "pullthrough", "not_intended", "select", "same_material", "compare",
           "by_substrate", "combinations", "predrill", "open_question"]
LANG_NAME = {"DE": "German (Swiss)", "EN": "English", "FR": "French", "IT": "Italian"}
_lock = threading.Lock()


def _id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def _done(path: Path, key: str = "id") -> set[str]:
    if not path.exists():
        return set()
    out = set()
    for line in path.open():
        try:
            out.add(json.loads(line)[key])
        except (json.JSONDecodeError, KeyError):
            continue  # a line cut by a kill: ignored, redone
    return out


def _append(path: Path, rec: dict) -> None:
    with _lock, path.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()


def _progress(**kw) -> None:
    with _lock:
        d = json.loads(PROGRESS.read_text()) if PROGRESS.exists() else {}
        d.update(kw, updated=time.strftime("%Y-%m-%d %H:%M:%S"))
        PROGRESS.write_text(json.dumps(d, indent=2))


# ------------------------------------------------------------------ R1

_TOKEN = re.compile(r"[A-Z]{1,6}[A-Za-z0-9/-]*[-\d][\w,×x/-]*|\d+(?:[.,]\d+)?")


def _must_keep(q: str) -> list[str]:
    """Product codes / items / numbers in a seed question that a paraphrase must preserve verbatim."""
    return [t for t in _TOKEN.findall(nfkc(q)) if any(c.isdigit() for c in t)]


def _kept(seed: str, para: str) -> bool:
    p = SY._norm(para)
    return all(SY._norm(t) in p for t in _must_keep(seed))


PARA_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["question"],
               "properties": {"question": {"type": "string"}}}
PAGE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["question", "answerable"],
               "properties": {"question": {"type": "string"}, "answerable": {"type": "boolean"}}}


def paraphrase(q: str, lang: str) -> str | None:
    msgs = [{"role": "system", "content":
             f"Rewrite the question as a roofer or field engineer would ask it on site, in {LANG_NAME[lang]}: short, "
             "informal, maybe without articles. Keep every product code, item code and number EXACTLY as written. "
             "Do not add new facts. Return JSON."},
            {"role": "user", "content": q}]
    out, _ = llm.chat_json(msgs, PARA_SCHEMA, name="paraphrase", model=settings.llm_fast_name, max_tokens=120)
    p = (out or {}).get("question", "").strip()
    return p if p and p != q and _kept(q, p) else None


def page_question(page: dict, lang: str) -> dict | None:
    txt = page["text"][:2500]
    msgs = [{"role": "system", "content":
             f"You write test questions for an SFS flat-roof fastening assistant. Read the document page and write ONE "
             f"realistic question in {LANG_NAME[lang]} that a roofer or field engineer could ask and that this page answers. "
             "Use product codes exactly as on the page. No question about prices. Return JSON with answerable=true if the "
             "page alone answers it."},
            {"role": "user", "content": f"PAGE ({page['doc_title']}, p. {page['page']}):\n{txt}"}]
    out, _ = llm.chat_json(msgs, PAGE_SCHEMA, name="page_question", model=settings.llm_fast_name, max_tokens=160)
    q = (out or {}).get("question", "").strip()
    return {"question": q, "answerable": bool(out.get("answerable"))} if q else None


def _sample_pages(n: int, seed: int) -> list[dict]:
    pages = []
    for line in (settings.parsed_dir / "pages.jsonl").open():
        r = json.loads(line)
        if r["doc_type"] in ("product_sheet", "catalogue", "overview", "operating_instructions") and not r.get("skip") \
                and len(r.get("text") or "") > 400 and not r.get("superseded"):
            pages.append({k: r[k] for k in ("doc_id", "doc_title", "page", "text")})
    rng = random.Random(seed)
    return rng.sample(pages, min(n, len(pages)))


def r1(n_per: int, n_pages: int, concurrency: int, seed: int = 11) -> None:
    done = _done(QFILE)
    seeds = []
    for it in SY.make(n_per=n_per, seed=seed):
        seeds.append({"id": _id("seed", it["Question"]), "question": it["Question"], "lang": it["Language"],
                      "source": "registry_seed", "seed_category": it["Category"].split(":", 1)[1],
                      "expected_outcome": it["Expected result"], "src": it["_src"]})
    for s in seeds:
        if s["id"] not in done:
            _append(QFILE, s)
            done.add(s["id"])
    langs = list(LANG_NAME)
    jobs = [("para", s) for s in seeds if _id("para", s["id"]) not in done]
    jobs += [("page", (p, langs[k % 4])) for k, p in enumerate(_sample_pages(n_pages, seed))
             if _id("page", p["doc_id"], str(p["page"])) not in done]
    _progress(stage="r1", r1_total=len(seeds) + len(jobs) + len(done) - len(seeds), r1_todo=len(jobs))

    def work(job):
        kind, x = job
        if kind == "para":
            p = paraphrase(x["question"], x["lang"])
            return {"id": _id("para", x["id"]), "question": p, "lang": x["lang"], "source": "paraphrase", "parent": x["id"],
                    "seed_category": x["seed_category"], "expected_outcome": x["expected_outcome"], "src": x["src"]} if p else \
                {"id": _id("para", x["id"]), "question": None, "source": "paraphrase_rejected", "parent": x["id"]}
        page, lang = x
        r = page_question(page, lang)
        return {"id": _id("page", page["doc_id"], str(page["page"])), "question": r and r["question"], "lang": lang,
                "source": "page_seed" if r else "page_seed_failed", "answerable": r and r["answerable"],
                "src": [page["doc_id"], page["page"]]}

    n = 0
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = [ex.submit(work, j) for j in jobs]
        for f in as_completed(futs):
            try:
                _append(QFILE, f.result())
            except Exception as e:  # noqa: BLE001  (gateway hiccup: the job is redone on the next run)
                print("r1 error:", repr(e)[:160])
            n += 1
            if n % 20 == 0:
                _progress(stage="r1", r1_done=n, r1_todo=len(jobs))
                print(f"r1 {n}/{len(jobs)}", flush=True)
    _progress(stage="r1_done", r1_done=n)


# ------------------------------------------------------------------ R2

LABEL_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["intent", "outcome", "product_codes", "material_numbers", "substrate", "missing", "language"],
    "properties": {
        "intent": {"type": "string", "enum": INTENTS},
        "outcome": {"type": "string", "enum": ["answer", "no_answer", "clarify"]},
        "product_codes": {"type": "array", "items": {"type": "string"}},
        "material_numbers": {"type": "array", "items": {"type": "string"}},
        "substrate": {"type": "string", "enum": ["steel", "timber", "concrete", "aerated_concrete", "critical", "none"]},
        "missing": {"type": "array", "items": {"type": "string", "enum": ["product_code", "sleeve_code", "fastener_code",
                                                                          "buildup_mm", "substrate", "fastening_system"]}},
        "language": {"type": "string", "enum": ["de", "en", "fr", "it"]},
    },
}

TEACHER = """You label questions for the router of an SFS flat-roof fastening assistant (fasteners, sleeves, stress plates,
tools; documents: product sheets, catalogues, system overview, pull-through tables, hardboard pre-drilling tables).

intent (one):
- policy:price / policy:ean / policy:design (wind load, fasteners per m², structural calculation) / policy:commercial
  (delivery time, stock): never answered from the documents
- out_of_scope: not about SFS fastening products (e.g. insulation boards or membranes as products to buy)
- clarify: cannot be answered without information the user did not give (which product, build-up thickness, substrate)
- false_premise: asks about an item/length/number that does not exist (only if you are sure)
- lookup_matno: identify a product from a material/article number
- lookup: lengths, length range, material number or packing unit of a named product/item
- install: setting speed, tools, pre-drilling bits, installation of a named product
- pullthrough: pull-through values of membranes (isoweld)
- not_intended: a named product on a substrate it is not made for
- select: choose fastener/sleeve for a build-up thickness on a substrate
- same_material, compare (difference between products/systems), by_substrate (list products for a substrate),
  combinations (what goes with a product), predrill (pre-drilling of hard boards: Aquapanel, DensDeck, Fermacell, Solarrock)
- open_question: anything else answerable from the documents
outcome: answer | no_answer (documents do not contain it / policy / not intended / false premise) | clarify.
Copy product codes and numbers exactly as written in the question. missing: only for outcome clarify. Return JSON."""


def unwrap(lab: dict) -> dict:
    """The 70B sometimes echoes the schema and puts its label under "properties" (110 of 374 in the first run)."""
    if isinstance(lab, dict) and isinstance(lab.get("properties"), dict) and isinstance(lab["properties"].get("intent"), str):
        return lab["properties"]
    return lab if isinstance(lab, dict) else {}


def teacher_label(q: str) -> tuple[dict, float]:
    t0 = time.perf_counter()
    out, _ = llm.chat_json([{"role": "system", "content": TEACHER}, {"role": "user", "content": q}], LABEL_SCHEMA,
                           name="router_label", model=settings.llm_name, max_tokens=250)
    return unwrap(out), time.perf_counter() - t0


def rescore() -> dict:
    """Recompute rule/teacher agreement from stored labels (no LLM calls): unwrap, re-route with the current rules,
    and count the confusion pairs. Teacher labels are a second opinion for review, not ground truth."""
    from collections import Counter
    rows = [json.loads(l) for l in LFILE.open()] if LFILE.exists() else []
    conf, agree, labelled = Counter(), 0, 0
    for r in rows:
        t = unwrap(r.get("teacher") or {}).get("intent")
        if not t:
            continue
        labelled += 1
        ri = route(r["question"]).intent
        agree += t == ri
        if t != ri:
            conf[(ri, t)] += 1
    res = {"labels": len(rows), "teacher_labelled": labelled, "agree": agree,
           "agreement": round(agree / labelled, 3) if labelled else None,
           "top_disagreements_rule_vs_teacher": [[a, b, n] for (a, b), n in conf.most_common(12)]}
    _progress(stage="rescored", rescore=res)
    return res


def r2(concurrency: int, limit: int | None = None) -> None:
    qs = [json.loads(l) for l in QFILE.open()] if QFILE.exists() else []
    qs = [q for q in qs if q.get("question")]
    done = _done(LFILE)
    todo = [q for q in qs if q["id"] not in done][: limit or None]
    _progress(stage="r2", r2_total=len(qs), r2_done_before=len(done), r2_todo=len(todo))
    print(f"r2: {len(todo)} to label ({len(done)} done)", flush=True)

    def work(q):
        lab, dt = teacher_label(q["question"])
        ro = route(q["question"])
        return {"id": q["id"], "question": q["question"], "lang": q.get("lang"), "source": q["source"],
                "teacher": lab, "teacher_model": settings.llm_name, "teacher_s": round(dt, 2),
                "rule": {"intent": ro.intent, "rule": ro.rule, "codes": ro.ent["codes"], "matnos": ro.ent["matnos"],
                         "substrate": ro.ent["substrate"], "missing": ro.missing},
                "agree_intent": unwrap(lab).get("intent") == ro.intent}

    n, agree = 0, 0
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = [ex.submit(work, q) for q in todo]
        for f in as_completed(futs):
            try:
                rec = f.result()
                _append(LFILE, rec)
                agree += rec["agree_intent"]
            except Exception as e:  # noqa: BLE001
                print("r2 error:", repr(e)[:160])
            n += 1
            if n % 20 == 0:
                _progress(stage="r2", r2_done=n, r2_todo=len(todo), r2_rule_agreement=round(agree / n, 3))
                print(f"r2 {n}/{len(todo)} rule/teacher intent agreement {agree / n:.0%}", flush=True)
    _progress(stage="r2_done", r2_done=n, r2_rule_agreement=round(agree / max(1, n), 3))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="r1,r2")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--n-per", type=int, default=10, help="registry seeds per synth template and language block")
    ap.add_argument("--n-pages", type=int, default=200, help="pages sampled for page-seed questions")
    ap.add_argument("--limit", type=int, default=0, help="R2: label at most this many in this run")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if "r1" in a.stages:
        r1(a.n_per, a.n_pages, a.concurrency)
    if "r2" in a.stages:
        r2(a.concurrency, a.limit or None)
    if "rescore" in a.stages:
        print(json.dumps(rescore(), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
