"""Benchmark ladder by capability level: what each layer of helix_ai adds.

uv run python -m helix_ai.eval.levels [--levels L0,L1,L2,L3,L4] [--sets dev,dbq] [--workers 2] [--limit N]
                                      [--no-judge] [--report-only]

L0  apertus-v1-5-70b alone, no documents
L1  naive RAG: top-5 keyword (BM25) pages, simple prompt; no registry, rules or verifier
L2  full hybrid search (BM25 + BGE-M3 + RRF) + bge-reranker-v2-m3, top-8 pages, same simple prompt
L3  + registry tools, rule router and DE/EN/FR/IT refusal / lookup templates; LLM answers still unverified
L4  the full current pipeline: engine.pipeline.ask() incl. verifier, repair round and fallback chain
L5  + Reflex router (later: added once the Reflex is wired behind its flag)

Levels are built from the existing pieces (index.search, registry facts, router, templates, llm client, ask());
nothing in the engine is changed. Sets: dev (20 golden practice questions) and dbq (eval/dbq.py, ~150 registry
questions). The test split is never used.

Metrics per level and set:
  correct    share fully correct (Apertus-70B judge, eval/judge.py, correctness == 2)
  halluc     share of answers with an unsupported value: a number, 7-digit number or product code that is in the
             answer but not in the question and not in the cited evidence (cited pages + registry facts used);
             for L0, not anywhere in pages.jsonl or the registry. A must-not-say hit also counts.
  behaviour  right outcome (answer / no answer / clarify); judge's reading where the item has no labelled outcome
  source     right document and page, over items with a gold source
  p50_s / p95_s  latency per question

LLM cache: reads on, writes off (this run never changes what the eval harness reads). Resumable: one row per
(level, set, item) in data/ladder/rows.jsonl (gitignored: it holds answer text); rerun to continue.
Writes outputs/ladder_levels.json and outputs/ladder_levels.md (scores only, no SFS text).
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import llm
from ..config import settings
from ..engine import facts as F
from ..engine import pipeline
from ..engine import templates as TPL
from ..engine.router import route
from ..engine.verify import CODE_RE, TRIVIAL
from ..index import search as S
from ..normalize import norm_text, numbers_in
from ..registry import tools as RT
from . import dbq as DBQ
from . import judge as J
from .run_eval import load_split
from .synth import det_checks

LEVELS = ["L0", "L1", "L2", "L3", "L4"]
LEVEL_NAMES = {"L0": "70B alone, no documents", "L1": "naive RAG (BM25 top-5, simple prompt)",
               "L2": "hybrid search + reranker, simple prompt", "L3": "+ registry, router, templates",
               "L4": "full pipeline incl. verifier", "L5": "+ Reflex (later)"}
ROWS = settings.data_dir / "ladder" / "rows.jsonl"
_lock = threading.Lock()

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["outcome", "answer", "sources"],
          "properties": {"outcome": {"type": "string", "enum": ["answer", "no_answer", "clarify"]},
                         "answer": {"type": "string"},
                         "sources": {"type": "array", "items": {"type": "string"}}}}
SYS_L0 = ("You answer questions from field engineers about SFS flat-roof fastening products (fasteners, sleeves, "
          "stress plates, tools). Answer in the language of the question, in 1-5 sentences. If you do not know, say "
          "so (outcome no_answer). If the question lacks information you need, ask for it (outcome clarify). "
          "Return JSON with outcome, answer and sources (an empty list).")
SYS_DOCS = ("You answer questions from field engineers about SFS flat-roof fastening products (fasteners, sleeves, "
            "stress plates, tools). Use only the documents below. Answer in the language of the question, in 1-5 "
            "sentences. If the documents do not contain the answer, say so (outcome no_answer). If the question lacks "
            "information you need, ask for it (outcome clarify). Return JSON with outcome, answer and sources (the ids "
            "of the documents you used).")


# ------------------------------------------------------------------ helpers

def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", norm_text(s or ""))


def _cite_rec(rec: dict, lang: str) -> dict:
    return S.make_citation(rec, lang)


def _cite_page(doc_id: str, page: int, lang: str) -> dict | None:
    rec = S.get_page(doc_id, page) if doc_id and page is not None else None
    return _cite_rec(rec, lang) if rec else None


def _page_text(c: dict) -> str:
    rec = S.get_page(c.get("doc_id"), c.get("page")) if c.get("doc_id") else None
    return ((rec.get("layout") or "") + "\n" + (rec.get("text") or "")) if rec else ""


def _ask_docs(question: str, docs: list[tuple[str, str]]) -> tuple[dict, float, bool]:
    """Simple prompt over (id, text) documents with the 70B. Returns (json, latency, cached)."""
    body = "\n\n".join(f"[{i}]\n{t[:2500]}" for i, t in docs) or "(no documents)"
    msgs = [{"role": "system", "content": SYS_DOCS if docs else SYS_L0},
            {"role": "user", "content": (f"DOCUMENTS:\n{body}\n\n" if docs else "") + f"QUESTION: {question}"}]
    out, res = llm.chat_json(msgs, SCHEMA, name="ladder_answer", model=settings.llm_name, max_tokens=500)
    return out, res.latency_s, res.cached


def _lang(question: str) -> str:
    return route(question).lang


# ------------------------------------------------------------------ levels

def level_l0(q: str) -> dict:
    out, _, cached = _ask_docs(q, [])
    return {"answer": out.get("answer", ""), "outcome": out.get("outcome"), "citations": [], "evidence": None,
            "cached": cached}


def _from_pages(q: str, recs: list[dict], lang: str) -> dict:
    ids = {f"d{n}": r for n, r in enumerate(recs, start=1)}
    out, _, cached = _ask_docs(q, [(k, f"{r['doc_title']} p.{r['page']}\n{r.get('text') or ''}") for k, r in ids.items()])
    cited = [ids[s] for s in out.get("sources") or [] if s in ids]
    cits = [_cite_rec(r, lang) for r in cited]
    return {"answer": out.get("answer", ""), "outcome": out.get("outcome"), "citations": cits,
            "evidence": "\n".join((r.get("layout") or "") + "\n" + (r.get("text") or "") for r in cited),
            "cached": cached}


def level_l1(q: str) -> dict:
    lang = _lang(q)
    hits = S.bm25(q, [], k=5)
    recs = S.fetch([rid for rid, _ in hits])
    return _from_pages(q, [recs[rid] for rid, _ in hits if rid in recs], lang)


def level_l2(q: str) -> dict:
    lang = _lang(q)
    res = S.search(q, lang, k=8)
    recs = [{**it, "text": it.get("plain") or it.get("text") or "", "layout": it.get("text") or ""} for it in res["items"]]
    return _from_pages_items(q, recs, lang)


def _from_pages_items(q: str, items: list[dict], lang: str, facts: list[dict] | None = None) -> dict:
    """Simple prompt over registry facts (r…) + search items (d…); citations from the ids the model names."""
    facts = facts or []
    docs = [(f["id"], f["text"] + ("\n" + f["quote"] if f.get("quote") else "")) for f in facts]
    ids = {f"d{n}": it for n, it in enumerate(items, start=1)}
    docs += [(k, f"{it['doc_title']} p.{it['page']}\n{it.get('layout') or it.get('text') or ''}") for k, it in ids.items()]
    out, _, cached = _ask_docs(q, docs)
    src = out.get("sources") or []
    cits, ev = [], []
    fmap = {f["id"]: f for f in facts}
    for s in src:
        if s in ids:
            it = ids[s]
            c = _cite_page(it["doc_id"], it["page"], lang)
            if c:
                cits.append(c)
            ev.append((it.get("layout") or "") + "\n" + (it.get("text") or ""))
        elif s in fmap:
            f = fmap[s]
            ev.append(f["text"] + "\n" + (f.get("quote") or ""))
            c = _cite_page(f.get("doc_id"), f.get("page"), lang)
            if c:
                cits.append(c)
    return {"answer": out.get("answer", ""), "outcome": out.get("outcome"), "citations": cits,
            "evidence": "\n".join(ev), "cached": cached}


def level_l3(q: str) -> dict:
    ro = route(q)
    fb = F.build(ro)
    tpl = TPL.render(ro, fb, q)
    if tpl is not None:  # template (no LLM); cite the facts its claims rest on
        fmap = {f["id"]: f for f in fb.items}
        used = [fmap[c["evidence_id"]] for c in tpl.get("claims") or [] if c.get("evidence_id") in fmap] or fb.items
        cits = [c for c in (_cite_page(f.get("doc_id"), f.get("page"), ro.lang) for f in used) if c]
        return {"answer": tpl.get("answer", ""), "outcome": tpl.get("outcome"), "citations": cits,
                "evidence": "\n".join(f["text"] + "\n" + (f.get("quote") or "") for f in fb.items), "cached": True,
                "template": True}
    items = []
    if ro.intent not in pipeline.NO_RETRIEVAL:
        items = [{**it, "layout": it.get("text") or "", "text": it.get("plain") or ""}
                 for it in S.search(q, ro.lang, codes=ro.ent.get("codes") or [], k=8)["items"]]
    return _from_pages_items(q, items, ro.lang, fb.items)


def level_l4(q: str) -> dict:
    bot = pipeline.ask(q)
    tr = bot.get("trace") or {}
    facts = tr.get("facts") or []
    ev = "\n".join((f.get("text") or "") + "\n" + (f.get("quote") or "") for f in facts)
    ev += "\n" + "\n".join(_page_text(c) for c in bot.get("citations") or [])
    calls = tr.get("llm_calls") or []
    return {"answer": bot.get("answer", ""), "outcome": bot.get("outcome"), "citations": bot.get("citations") or [],
            "evidence": ev, "cached": all(c.get("cached") for c in calls) if calls else True,
            "template": (bot.get("route") or {}).get("model") == "template"}


RUN = {"L0": level_l0, "L1": level_l1, "L2": level_l2, "L3": level_l3, "L4": level_l4}


# ------------------------------------------------------------------ hallucination check

_CORPUS: dict | None = None
_corpus_lock = threading.Lock()


def corpus() -> dict:
    """Numbers and product codes anywhere in the parsed pages or the registry (L0 reference)."""
    global _CORPUS
    with _corpus_lock:
        if _CORPUS is None:
            _CORPUS = _build_corpus()
    return _CORPUS


def _build_corpus() -> dict:
    nums, codes = set(), set()
    for line in (settings.parsed_dir / "pages.jsonl").open():
        t = json.loads(line).get("text") or ""
        nums |= numbers_in(t)
        codes |= {_alnum(c) for c in CODE_RE.findall(t)}
    for tbl, cols in (("variant", ("item", "code", "mat_no")), ("matno", ("number", "item", "code")),
                      ("product", ("code",)), ("alias", ("alias_key", "target"))):
        for r in RT.q(f"SELECT {', '.join(cols)} FROM {tbl}"):
            for c in cols:
                if r.get(c):
                    nums |= numbers_in(str(r[c]))
                    codes.add(_alnum(str(r[c])))
    return {"nums": nums, "codes": codes}


def unsupported(answer: str, question: str, evidence: str | None) -> list[str]:
    qn, qa = numbers_in(question), _alnum(question)
    nums = {n for n in numbers_in(answer) if n not in TRIVIAL and n not in qn}
    codes = {c for c in CODE_RE.findall(answer or "") if _alnum(c) not in qa}
    if evidence is None:  # L0: anywhere in the documents or the registry
        C = corpus()
        return sorted([n for n in nums if n not in C["nums"]] + [c for c in codes if _alnum(c) not in C["codes"]])
    en, ea = numbers_in(evidence), _alnum(evidence)
    return sorted([n for n in nums if n not in en] + [c for c in codes if _alnum(c) not in ea])


# ------------------------------------------------------------------ run

_STAMP: str | None = None


def index_stamp() -> str:
    """Code + index version a row was produced with: git HEAD (+dirty), dense rows, section records present."""
    global _STAMP
    if _STAMP is None:
        import subprocess
        import numpy as np
        try:
            head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                  cwd=settings.outputs_dir.parent).stdout.strip()
            dirty = subprocess.run(["git", "status", "--porcelain", "--", "src"], capture_output=True, text=True,
                                   cwd=settings.outputs_dir.parent).stdout.strip()
        except OSError:
            head, dirty = "?", ""
        try:
            dense = np.load(settings.index_dir / "dense.npy", mmap_mode="r").shape[0]
        except (OSError, ValueError):
            dense = 0
        try:
            secs = S.db().execute("SELECT count(*) FROM sections").fetchone()[0]
        except Exception:  # noqa: BLE001
            secs = 0
        _STAMP = f"{head}{'+dirty' if dirty else ''} dense={dense} sections={secs}"
    return _STAMP

def _done() -> set[tuple]:
    if not ROWS.exists():
        return set()
    out = set()
    for line in ROWS.open():
        try:
            r = json.loads(line)
            out.add((r["level"], r["set"], r["id"]))
        except (json.JSONDecodeError, KeyError):
            continue
    return out


def run_one(level: str, set_name: str, item: dict, use_judge: bool) -> dict | None:
    try:
        return _run_one(level, set_name, item, use_judge)
    except Exception as e:  # noqa: BLE001  (not written: retried on the next run)
        print(f"FAILED {level} {set_name} {item.get('ID')}: {e!r}"[:300], flush=True)
        return None


def _run_one(level: str, set_name: str, item: dict, use_judge: bool) -> dict:
    q = item["Question"]
    t0 = time.perf_counter()
    try:
        res = RUN[level](q)
        err = None
    except Exception as e:  # noqa: BLE001
        res, err = {"answer": "", "outcome": "error", "citations": [], "evidence": "", "cached": False}, repr(e)[:300]
    dt = time.perf_counter() - t0
    bot = {"answer": res["answer"], "text": res["answer"], "citations": res["citations"]}
    row = {"level": level, "set": set_name, "id": item.get("ID"), "lang": item.get("Language"), "stamp": index_stamp(),
           "expected_outcome": J.expected_outcome(item), "bot_outcome": res.get("outcome"), "t_s": round(dt, 3),
           "cached": res.get("cached"), "template": bool(res.get("template")), "error": err,
           "answer": res["answer"],
           "citations": [{k: c.get(k) for k in ("doc_id", "doc_title", "page")} for c in res["citations"]]}
    row["unsupported"] = unsupported(res["answer"], q, res.get("evidence")) if not err else []
    row.update(J.source_checks(item, bot))
    det = det_checks(item, res["answer"])
    row["det_forbid"] = bool(det.get("det_forbid_violated"))
    if use_judge and not err:
        jr = J.judge(item, bot)
        row.update({k: jr.get(k) for k in ("correctness", "must_not_violated", "outcome_match_llm", "notes")})
    exp = row["expected_outcome"]
    row["outcome_ok"] = (exp == row["bot_outcome"]) if exp else row.get("outcome_match_llm")
    row["halluc"] = bool(row["unsupported"]) or bool(row.get("must_not_violated")) or row["det_forbid"]
    return row


def _items(set_name: str) -> list[dict]:
    if set_name == "dev":
        return load_split("dev")
    if set_name == "dbq":
        return DBQ.load()
    raise SystemExit(f"unknown set {set_name} (the test split is never used here)")


def _q(vals: list[float], p: float) -> float | None:
    v = sorted(vals)
    return round(v[min(len(v) - 1, int(p * len(v)))], 2) if v else None


def summarise(levels: list[str], sets: list[str]) -> dict:
    rows = [json.loads(l) for l in ROWS.open()] if ROWS.exists() else []
    out = {"levels": [], "level_names": {}, "sets": {}, "n": {},
           "note": "dev n=20, dbq ~150: small samples. LLM cache reads on, so repeated LLM calls are fast; "
                   "halluc = unsupported number/code vs cited evidence (L0: vs all documents) or must-not-say hit."}
    have = [L for L in levels if any(r["level"] == L for r in rows)]
    out["levels"] = have
    out["level_names"] = {L: LEVEL_NAMES[L] for L in have}
    out["stamps"] = {L: sorted({r.get("stamp") or "?" for r in rows if r["level"] == L}) for L in have}
    out["judge_versions"] = sorted({r.get("judge_version") or "v1" for r in rows if r.get("correctness") is not None})
    for s in sets:
        d = {"correct": [], "halluc": [], "behaviour": [], "source": [], "p50_s": [], "p95_s": [], "n": []}
        for L in have:
            rs = [r for r in rows if r["level"] == L and r["set"] == s]

            def share(key, sub=None):
                sub = [r for r in (sub if sub is not None else rs) if r.get(key) is not None]
                return round(sum(bool(r[key]) for r in sub) / len(sub), 3) if sub else None
            d["correct"].append(round(sum(r.get("correctness") == 2 for r in rs if r.get("correctness") is not None)
                                      / max(1, sum(r.get("correctness") is not None for r in rs)), 3)
                                if any(r.get("correctness") is not None for r in rs) else None)
            d["halluc"].append(share("halluc"))
            d["behaviour"].append(share("outcome_ok"))
            d["source"].append(share("src_page_hit", [r for r in rs if r.get("src_applicable")]))
            d["p50_s"].append(_q([r["t_s"] for r in rs], 0.5))
            d["p95_s"].append(_q([r["t_s"] for r in rs], 0.95))
            d["n"].append(len(rs))
        out["sets"][s] = d
    return out


# Levels whose rows carry more than one stamp but were checked to run the same code for that level (git diff of the
# code the level uses is empty or behaviour-neutral). Anything not listed here is flagged "mixed versions".
VERSION_NOTES = {
    "L0": "a9060c3 vs 4b38edb: L0 uses only the 70B and the gateway, unchanged; 9 rows re-answered after HTTP 403",
    "L2": "b129563 vs 4b38edb: only index/search.py query-vector memoisation (behaviour-neutral); 8 rows re-answered "
          "after HTTP 403, 1 for the rebuilt DBQ-095",
    "L1": "b129563 vs 4b38edb: BM25 and the simple prompt unchanged; 1 row re-answered for the rebuilt DBQ-095",
    "L3": "NOT rerun after the engine fixes: 150 DBQ + 20 dev rows from b129563 (before the router, template, language, "
          "verifier and registry fixes of 5 Dec), 1 row (rebuilt DBQ-095) from 4b38edb",
    "L4": "2880a2b (DBQ, answered by session 1) and 4b38edb (dev): no src difference between the two",
}


def write_reports(summary: dict) -> None:
    od = settings.outputs_dir
    (od / "ladder_levels.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    L = ["# Benchmark ladder by capability level", "",
         "`uv run python -m helix_ai.eval.levels` · judge apertus-v1-5-70b, eval/judge.py "
         f"{', '.join(summary.get('judge_versions') or ['v1'])} · LLM cache reads on, writes off · test split never used", ""]
    for L_ in summary["levels"]:
        L.append(f"- **{L_}** {summary['level_names'][L_]}")
    L.append("- **L5** + Reflex: `TODO` (added once the Reflex is wired)")
    L += ["", "Code / index version per level (git HEAD, dense rows, catalogue section records):", ""]
    for L_, st in summary.get("stamps", {}).items():
        flag = " **(mixed versions: rerun this level)**" if len(st) > 1 and L_ not in VERSION_NOTES else ""
        note = f" ({VERSION_NOTES[L_]})" if len(st) > 1 and L_ in VERSION_NOTES else ""
        L.append(f"- {L_}: {', '.join(st)}{flag}{note}")
    for s, d in summary["sets"].items():
        L += ["", f"## {s}", "", "| level | n | fully correct | hallucination | right outcome | right doc + page | p50 s | p95 s |",
              "|---|---|---|---|---|---|---|---|"]
        pct = lambda x: "–" if x is None else f"{x:.0%}"  # noqa: E731
        for i, L_ in enumerate(summary["levels"]):
            L.append(f"| {L_} | {d['n'][i]} | {pct(d['correct'][i])} | {pct(d['halluc'][i])} | {pct(d['behaviour'][i])} | "
                     f"{pct(d['source'][i])} | {d['p50_s'][i]} | {d['p95_s'][i]} |")
    L += ["", summary["note"]]
    (od / "ladder_levels.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


# ------------------------------------------------------------------ re-judge (no new answer calls)

def rows_rejudged() -> "Path":
    return ROWS.parent / f"rows_judge_{J.JUDGE_VERSION}.jsonl"  # one file per judge version (v2 file: keys v1_*)
JUDGE_KEYS = ("correctness", "must_not_violated", "outcome_match_llm", "notes")


def rejudge_one(r: dict, item: dict) -> dict | None:
    """Judge a stored ladder answer again with the current judge; the answer itself is not regenerated."""
    if J.JUDGE_VERSION == "v3" and r.get("judge_version") == "v2" and r.get("correctness") is not None:
        # v3 = the v2 LLM prompt unchanged + the code-side language cap: reuse the stored v2 verdict, no LLM call
        lc = J.language_cap(item, r["answer"])
        corr = min(r["correctness"], 1) if lc["mismatch"] else r["correctness"]
        jr = {"correctness": corr, "must_not_violated": r.get("must_not_violated"),
              "outcome_match_llm": r.get("outcome_match_llm"),
              "notes": (r.get("notes") or "") + (f" [language cap: question {lc['q_lang']}, answer {lc['a_lang']}]"
                                                  if lc["mismatch"] and r["correctness"] > 1 else ""),
              "judge_version": "v3", "support": r.get("support"), "language": lc}
    else:
        jr = J.judge(item, {"answer": r["answer"], "text": r["answer"], "citations": r.get("citations") or []})
    if jr.get("error"):
        print(f"FAILED rejudge {r['level']} {r['set']} {r['id']}: {jr['error']}"[:300], flush=True)
        return None
    out = dict(r)
    out.update({f"prev_{k}": r.get(k) for k in JUDGE_KEYS + ("outcome_ok", "halluc")})
    out["prev_judge_version"] = r.get("judge_version") or ("v1" if r.get("correctness") is not None else None)
    out.update({k: jr.get(k) for k in JUDGE_KEYS})
    out["judge_version"], out["support"], out["language"] = jr.get("judge_version"), jr.get("support"), jr.get("language")
    exp = out["expected_outcome"]
    out["outcome_ok"] = (exp == out["bot_outcome"]) if exp else out.get("outcome_match_llm")
    out["halluc"] = bool(out["unsupported"]) or bool(out.get("must_not_violated")) or out["det_forbid"]
    return out


def rejudge(levels: list[str], sets: list[str], workers: int) -> None:
    rows = [json.loads(l) for l in ROWS.open()]
    rv = rows_rejudged()
    done = {(r["level"], r["set"], r["id"]) for r in map(json.loads, rv.open())} if rv.exists() else set()
    items = {s: {it.get("ID"): it for it in _items(s)} for s in sets}
    jobs = [r for r in rows if r["level"] in levels and r["set"] in sets and not r.get("error")
            and (r["level"], r["set"], r["id"]) not in done and r["id"] in items[r["set"]]]
    print(f"{len(jobs)} to re-judge ({len(done)} done)", flush=True)
    n = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(rejudge_one, r, items[r["set"]][r["id"]]) for r in jobs]
        for f in as_completed(futs):
            r = f.result()
            if r is None:
                continue
            with _lock, rv.open("a") as fh:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
            if n % 25 == 0 or n == len(jobs):
                print(f"{n}/{len(jobs)} {r['level']} {r['set']} {r['id']}", flush=True)


def rejudge_report(levels: list[str], sets: list[str]) -> None:
    rv = rows_rejudged()
    rows = [json.loads(l) for l in rv.open()] if rv.exists() else []
    new = J.JUDGE_VERSION
    prevs = sorted({r.get("prev_judge_version") or "none" for r in rows})

    def pct(rs, key):
        rs = [r for r in rs if r.get(key) is not None]
        return round(sum(r[key] == 2 if key.endswith("correctness") else bool(r[key]) for r in rs) / len(rs), 3) if rs else None
    out = {"judge_old": prevs, "judge_new": new, "sets": {},
           "note": f"Same stored answers, judged twice (prev = the verdict stored with the row: {', '.join(prevs)}; new = "
                   f"judge {new}). Rows answered without a judge have no prev verdict. LLM cache reads on, writes off."}
    L = [f"# Ladder re-judged with judge {new} (same answers, no new answer calls)", "",
         f"`uv run python -m helix_ai.eval.levels --rejudge` · judge apertus-v1-5-70b · prev = stored verdict "
         f"({', '.join(prevs)}) · new = eval/judge.py JUDGE_VERSION {new} (docs/prompt_changelog.json)", ""]
    for s in sets:
        d = {}
        L += [f"## {s}", "", f"| level | n | hallucination prev → {new} | right outcome prev → {new} | fully correct prev → {new} | must-not hits prev → {new} | verdicts changed |",
              "|---|---|---|---|---|---|---|"]
        for lv in levels:
            rs = [r for r in rows if r["level"] == lv and r["set"] == s]
            if not rs:
                continue
            m = {k: (pct(rs, "prev_" + k), pct(rs, k)) for k in ("correctness", "halluc", "outcome_ok", "must_not_violated")}
            rp = [r for r in rs if r.get("prev_correctness") is not None]
            ch = sum(r.get("prev_correctness") != r.get("correctness") for r in rp)
            up = sum((r.get("correctness") or 0) > (r.get("prev_correctness") or 0) for r in rp)
            d[lv] = {"n": len(rs), **{k: {"v1": a, "v2": b} for k, (a, b) in m.items()}, "changed": ch, "up": up, "down": ch - up}
            f = lambda t: "—" if t[1] is None else (f"– → {t[1]:.0%}" if t[0] is None else f"{t[0]:.0%} → {t[1]:.0%}")
            L.append(f"| {lv} | {len(rs)} | {f(m['halluc'])} | {f(m['outcome_ok'])} | {f(m['correctness'])} | "
                     f"{f(m['must_not_violated'])} | {ch} ({up} up, {ch - up} down) |")
        out["sets"][s] = d
        L.append("")
    L.append(out["note"])
    (settings.outputs_dir / f"ladder_rejudge_{new}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (settings.outputs_dir / f"ladder_rejudge_{new}.md").write_text("\n".join(L) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default=",".join(LEVELS))
    ap.add_argument("--sets", default="dev,dbq")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="first N items per set (smoke test)")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--rejudge", action="store_true", help="judge the stored answers again with the current judge")
    a = ap.parse_args()
    levels, sets = a.levels.split(","), a.sets.split(",")
    if "test" in sets:
        raise SystemExit("the test split is never used for the ladder")
    if a.rejudge:
        llm.READ_CACHE, llm.WRITE_CACHE = True, False
        if not a.report_only:
            rejudge(levels, sets, a.workers)
        rejudge_report(levels, sets)
        return
    if not a.report_only:
        llm.READ_CACHE, llm.WRITE_CACHE = True, False  # cache on, but never write what the eval harness reads
        S.warmup()
        ROWS.parent.mkdir(parents=True, exist_ok=True)
        done = _done()
        jobs = [(L, s, it) for L in levels for s in sets for it in (_items(s)[: a.limit] if a.limit else _items(s))
                if (L, s, it.get("ID")) not in done]
        print(f"{len(jobs)} to run ({len(done)} done)", flush=True)
        n = 0
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(run_one, L, s, it, not a.no_judge) for L, s, it in jobs]
            for f in as_completed(futs):
                r = f.result()
                if r is None:
                    continue
                with _lock, ROWS.open("a") as fh:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                n += 1
                if n % 10 == 0 or n == len(jobs):
                    print(f"{n}/{len(jobs)} {r['level']} {r['set']} {r['id']} t={r['t_s']}s", flush=True)
    write_reports(summarise(levels, sets))


if __name__ == "__main__":
    main()
