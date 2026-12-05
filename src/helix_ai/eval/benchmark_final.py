"""Final benchmark: the same questions through several systems, one judge, fair timing.

uv run --with llama-index-core --with matplotlib \
    python -m helix_ai.eval.benchmark_final [--build-rag] [--run] [--judge] [--report] [--limit N]

Sets (never mixed in one number): dev = SFS practice set (training 10 + extra 10), dbq = 151 registry-generated
questions (eval/dbq.py), test = the 5 held-out items, only from the final eval run (outputs/eval_latest_test.json,
L4 only, added as its own column when that run exists).

Systems
  L0      apertus-v1-5-70b alone, no documents (eval/levels.py level_l0)
  RAG     standard RAG baseline, LlamaIndex defaults: SentenceSplitter default chunking over data/parsed/pages.jsonl
          text, BGE-M3 embeddings (same model as helix), VectorStoreIndex top-k 5, default text-QA prompt, no reranker,
          no registry, no rules, no verifier; same 70B through the same gateway client; one system line asks for the
          question's language. Index built once, cached in data/benchmark_final/rag_index (gitignored).
  L4      current helix pipeline (pipeline.ask), fresh run
  L5      helix + Reflex: only if the Reflex is wired into main; otherwise "planned, not measured" (no numbers)
  history stored dev runs from docs/prompt_changelog.json (earliest, mid-night, current), answers re-judged with
          the current judge where the stored answers exist; latency as logged at the time

Fair timing: answers are produced interleaved per question (L0, RAG, L4 for Q1, then Q2 ...), concurrency 1, LLM cache
reads and writes off; every gateway call is logged (system, question, model, latency, tokens, wall-clock start) so
gateway load is visible. Judging happens afterwards and is not timed.

Metrics per system and set: fully correct (judge score 2), hallucination (deterministic number/code check against the
cited evidence or a forbidden term, plus judge-flagged must-not-say), right outcome (code against the label where the
item has one; judge otherwise, and always for RAG, which has no outcome field), right doc / right page (gold-source
items), p50 / p95 latency, LLM calls per question, tokens in / out per question, share answered without an LLM.
Counts plus 95 % Wilson intervals.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import threading
import time
from pathlib import Path

from .. import llm
from ..config import settings
from . import dbq as DBQ
from . import judge as J
from .run_eval import load_split

OUT_DIR = settings.data_dir / "benchmark_final"
ANS = OUT_DIR / "answers.jsonl"      # one row per (system, set, id): answer, citations, timing, calls (no verdict)
JUD = OUT_DIR / "judged.jsonl"       # the same rows + verdict and derived metrics
CALLS = OUT_DIR / "gateway_calls.jsonl"
RAG_DIR = OUT_DIR / "rag_index"
SYSTEMS = ["L0", "RAG", "L4"]
HISTORY = [("20261204_184238_dev", "earliest"), ("20261205_003851_dev", "mid-night"), ("20261205_050738_dev", "current")]
LABEL = {"L0": "L0 · 70B alone, no documents", "RAG": "Standard RAG (LlamaIndex defaults)",
         "L4": "L4 · helix full pipeline (now)", "L5": "L5 · helix + Reflex"}
REPO = Path(__file__).resolve().parents[3]

# ------------------------------------------------------------------ gateway call log (wraps llm.chat, no engine edits)

_cur: list | None = None
_cur_lock = threading.Lock()
_orig_chat = llm.chat


def _logged_chat(*a, **k):
    t0 = time.time()
    try:
        res = _orig_chat(*a, **k)
    except Exception as e:  # noqa: BLE001
        with _cur_lock:
            if _cur is not None:
                _cur.append({"model": k.get("model") or (a[1] if len(a) > 1 else None), "t": round(t0, 3),
                             "latency_s": round(time.time() - t0, 3), "error": repr(e)[:120]})
        raise
    u = res.usage or {}
    with _cur_lock:
        if _cur is not None:
            _cur.append({"model": res.model, "t": round(t0, 3), "latency_s": round(res.latency_s, 3), "cached": res.cached,
                         "in": u.get("prompt_tokens"), "out": u.get("completion_tokens")})
    return res


llm.chat = _logged_chat

# ------------------------------------------------------------------ RAG baseline (LlamaIndex defaults)

_RAG = None


def rag_engine():
    global _RAG
    if _RAG is not None:
        return _RAG
    from llama_index.core import (Document, Settings, StorageContext, VectorStoreIndex, load_index_from_storage)
    from llama_index.core.llms import CompletionResponse, CustomLLM, LLMMetadata
    from llama_index.core.llms.callbacks import llm_completion_callback
    from llama_index.core.embeddings import BaseEmbedding

    class GatewayLLM(CustomLLM):
        """The same Apertus 70B through the same gateway client as helix (so calls are logged the same way)."""
        model_name: str = settings.llm_name

        @property
        def metadata(self) -> LLMMetadata:
            return LLMMetadata(context_window=32000, num_output=512, model_name=self.model_name)

        @llm_completion_callback()
        def complete(self, prompt: str, formatted: bool = False, **kw) -> CompletionResponse:
            r = llm.chat([{"role": "system", "content": "Answer in the language of the question."},
                          {"role": "user", "content": prompt}], self.model_name, max_tokens=512)
            return CompletionResponse(text=r.text)

        @llm_completion_callback()
        def stream_complete(self, prompt: str, formatted: bool = False, **kw):
            raise NotImplementedError

    class BGEM3(BaseEmbedding):
        """BGE-M3 through the project's own sentence-transformers loader (index/search.py), normalised like LlamaIndex's
        HuggingFaceEmbedding default. llama-index-embeddings-huggingface would pull a newer sentence-transformers that
        needs model files the offline cache does not have."""
        def _m(self):
            from ..index import search as S
            return S._dense()[0]

        def _enc(self, texts):
            return self._m().encode(texts, normalize_embeddings=True, convert_to_numpy=True, batch_size=16).tolist()

        def _get_query_embedding(self, query): return self._enc([query])[0]
        async def _aget_query_embedding(self, query): return self._get_query_embedding(query)
        def _get_text_embedding(self, text): return self._enc([text])[0]
        def _get_text_embeddings(self, texts): return self._enc(texts)

    Settings.embed_model = BGEM3(model_name="BAAI/bge-m3", embed_batch_size=64)
    Settings.llm = GatewayLLM()
    if (RAG_DIR / "docstore.json").exists():
        index = load_index_from_storage(StorageContext.from_defaults(persist_dir=str(RAG_DIR)))
    else:
        docs = []
        with (settings.data_dir / "parsed" / "pages.jsonl").open() as fh:
            for line in fh:
                r = json.loads(line)
                if (r.get("text") or "").strip():
                    docs.append(Document(text=r["text"], metadata={"doc_id": r["doc_id"], "doc_title": r.get("doc_title"),
                                                                   "page": r["page"]}))
        t0 = time.time()
        index = VectorStoreIndex.from_documents(docs, show_progress=True)  # default SentenceSplitter
        RAG_DIR.mkdir(parents=True, exist_ok=True)
        index.storage_context.persist(persist_dir=str(RAG_DIR))
        print(f"RAG index: {len(docs)} pages, built in {time.time() - t0:.0f} s", flush=True)
    _RAG = index.as_query_engine(similarity_top_k=5)  # default response mode + default text-QA prompt
    return _RAG


def system_rag(q: str) -> dict:
    from . import levels as LV
    resp = rag_engine().query(q)
    cits, ev, seen = [], [], set()
    for n in resp.source_nodes:
        md = n.node.metadata
        ev.append(n.node.get_content())
        key = (md.get("doc_id"), md.get("page"))
        if key not in seen:
            seen.add(key)
            c = LV._cite_page(md.get("doc_id"), md.get("page"), "en")
            cits.append(c or {"doc_id": md.get("doc_id"), "doc_title": md.get("doc_title"), "page": md.get("page")})
    return {"answer": str(resp.response or ""), "outcome": None, "citations": cits, "evidence": "\n".join(ev)}


def run_system(name: str, q: str) -> dict:
    from . import levels as LV
    if name == "L0":
        return LV.level_l0(q)
    if name == "RAG":
        return system_rag(q)
    if name == "L4":
        return LV.level_l4(q)
    raise ValueError(name)


# ------------------------------------------------------------------ run (interleaved, cache off, concurrency 1)

def items(set_name: str) -> list[dict]:
    return load_split("dev") if set_name == "dev" else DBQ.load()


def _done(path: Path) -> set:
    return {(r["system"], r["set"], r["id"]) for r in map(json.loads, path.open())} if path.exists() else set()


def run(sets: list[str], limit: int) -> None:
    global _cur
    from . import levels as LV
    llm.READ_CACHE, llm.WRITE_CACHE = False, False
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    done = _done(ANS)
    LV.S.warmup()
    rag_engine()
    stamp = LV.index_stamp()
    for s in sets:
        its = items(s)[:limit] if limit else items(s)
        for k, it in enumerate(its):
            for name in SYSTEMS:  # interleaved: every system on Q1, then Q2 ...
                if (name, s, it["ID"]) in done:
                    continue
                with _cur_lock:
                    _cur = []
                t0 = time.perf_counter()
                try:
                    res, err = run_system(name, it["Question"]), None
                except Exception as e:  # noqa: BLE001
                    res, err = {"answer": "", "outcome": "error", "citations": [], "evidence": ""}, repr(e)[:300]
                dt = time.perf_counter() - t0
                with _cur_lock:
                    calls, _cur = _cur, None
                row = {"system": name, "set": s, "id": it["ID"], "lang": it.get("Language"), "stamp": stamp,
                       "t_s": round(dt, 3), "error": err, "answer": res.get("answer", ""), "outcome": res.get("outcome"),
                       "citations": [{k2: c.get(k2) for k2 in ("doc_id", "doc_title", "page")} for c in res.get("citations") or []],
                       "evidence": res.get("evidence"), "calls": calls}
                with ANS.open("a") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                with CALLS.open("a") as fh:
                    for c in calls:
                        fh.write(json.dumps({"system": name, "set": s, "id": it["ID"], **c}) + "\n")
            print(f"{s} {k + 1}/{len(its)} {it['ID']}", flush=True)


# ------------------------------------------------------------------ judge (after the timed run; not timed)

def _score(it: dict, row: dict) -> dict:
    from . import levels as LV
    bot = {"answer": row["answer"], "text": row["answer"], "citations": row["citations"]}
    out = dict(row)
    out["expected_outcome"] = J.expected_outcome(it)
    out["unsupported"] = LV.unsupported(row["answer"], it["Question"], row.get("evidence")) if not row.get("error") else []
    out["det_forbid"] = bool(LV.det_checks(it, row["answer"]).get("det_forbid_violated"))
    out.update(J.source_checks(it, bot))
    if row.get("error"):
        out.update({"correctness": 0, "must_not_violated": False, "outcome_match_llm": False, "notes": "error"})
    else:
        jr = J.judge(it, bot)
        if jr.get("error"):
            return {}
        out.update({k: jr.get(k) for k in ("correctness", "must_not_violated", "outcome_match_llm", "notes", "judge_version")})
    exp = out["expected_outcome"]
    code_outcome = row.get("outcome") is not None or row.get("error")
    out["outcome_by"] = "code" if (exp and code_outcome) else "judge"
    out["outcome_ok"] = (exp == row.get("outcome")) if out["outcome_by"] == "code" else bool(out.get("outcome_match_llm"))
    out["halluc_code"] = bool(out["unsupported"]) or out["det_forbid"]
    out["halluc"] = out["halluc_code"] or bool(out.get("must_not_violated"))
    out.pop("evidence", None)
    return out


def judge_all(workers: int) -> None:
    from concurrent.futures import ThreadPoolExecutor
    llm.READ_CACHE, llm.WRITE_CACHE = True, False
    its = {s: {i["ID"]: i for i in items(s)} for s in ("dev", "dbq")}
    done = _done(JUD)
    rows = [r for r in map(json.loads, ANS.open()) if (r["system"], r["set"], r["id"]) not in done]
    lock = threading.Lock()

    def one(r):
        o = _score(its[r["set"]][r["id"]], r)
        if o:
            with lock, JUD.open("a") as fh:
                fh.write(json.dumps(o, ensure_ascii=False) + "\n")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, rows))
    print(f"judged {len(rows)} rows", flush=True)


def judge_history() -> list[dict]:
    """Re-judge the stored dev answers of the history runs with the current judge (answers are not regenerated)."""
    llm.READ_CACHE, llm.WRITE_CACHE = True, False
    from . import levels as LV
    its = {i["ID"]: i for i in items("dev")}
    path = OUT_DIR / "history_judged.jsonl"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    done = {(r["run"], r["id"]) for r in map(json.loads, path.open())} if path.exists() else set()
    hist = json.loads((REPO / "docs" / "prompt_changelog.json").read_text())
    for run_id, _ in HISTORY:
        f = settings.outputs_dir / f"answers_{run_id}.jsonl"
        if not f.exists():
            continue
        for r in map(json.loads, f.open()):
            if (run_id, r["id"]) in done or r["id"] not in its:
                continue
            b = r.get("bot") or {}
            ev = "\n".join((x.get("text") or "") + "\n" + (x.get("quote") or "") for x in (b.get("trace") or {}).get("facts") or [])
            ev += "\n" + "\n".join(LV._page_text(c) for c in b.get("citations") or [])
            row = {"system": run_id, "set": "dev", "id": r["id"], "t_s": r.get("t_total"), "error": None,
                   "answer": b.get("answer") or b.get("text") or "", "outcome": b.get("outcome"),
                   "citations": [{k: c.get(k) for k in ("doc_id", "doc_title", "page")} for c in b.get("citations") or []],
                   "evidence": ev, "calls": (b.get("trace") or {}).get("llm_calls") or [],
                   "stored_judge": {"correctness": r.get("correctness"), "judge_version": r.get("judge_version") or "v1"}}
            o = _score(its[r["id"]], row)
            if o:
                o["run"] = run_id
                with path.open("a") as fh:
                    fh.write(json.dumps(o, ensure_ascii=False) + "\n")
    rows = [json.loads(l) for l in path.open()] if path.exists() else []
    meta = {e["run"]: e for e in hist if e.get("run")}
    return rows, meta


# ------------------------------------------------------------------ report

def wilson(k: int, n: int, z: float = 1.96) -> list:
    if not n:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def _q(v: list[float], p: float):
    v = sorted(x for x in v if x is not None)
    return round(v[min(len(v) - 1, int(p * len(v)))], 2) if v else None


def metrics(rows: list[dict]) -> dict:
    def rate(pred, sub=None):
        sub = rows if sub is None else sub
        k = sum(1 for r in sub if pred(r))
        return {"k": k, "n": len(sub), "rate": round(k / len(sub), 3) if sub else None, "ci95": wilson(k, len(sub))}
    gold = [r for r in rows if r.get("src_applicable")]
    # every call the system made (fresh runs: cache off; history runs: as logged, cached or not)
    calls = [[c for c in (r.get("calls") or []) if "error" not in c] for r in rows]
    n = len(rows) or 1
    tok = lambda key: round(sum((c.get(key) or 0) for cs in calls for c in cs) / n)  # noqa: E731
    flat = [c for cs in calls for c in cs]
    known_tokens = bool(flat) and all(c.get("in") is not None for c in flat)
    return {"n": len(rows),
            "correct": rate(lambda r: r.get("correctness") == 2),
            "halluc": rate(lambda r: r.get("halluc")),
            "halluc_code": rate(lambda r: r.get("halluc_code")),
            "outcome": rate(lambda r: r.get("outcome_ok")),
            "outcome_by_judge": sum(1 for r in rows if r.get("outcome_by") == "judge"),
            "doc": rate(lambda r: r.get("src_doc_hit"), gold), "page": rate(lambda r: r.get("src_page_hit"), gold),
            "p50_s": _q([r.get("t_s") for r in rows], 0.5), "p95_s": _q([r.get("t_s") for r in rows], 0.95),
            "llm_calls_per_q": round(sum(len(c) for c in calls) / n, 2),
            "tokens_in_per_q": tok("in") if known_tokens else None, "tokens_out_per_q": tok("out") if known_tokens else None,
            "no_llm": rate(lambda r: not [c for c in (r.get("calls") or [])]),
            "tokens_logged": known_tokens or not flat}


def _test_column() -> dict | None:
    """L4 on the held-out test split, only from the final run (09:30 or later on 5 Dec 2026)."""
    p = settings.outputs_dir / "eval_latest_test.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    if (d.get("run") or "") < "20261205_0930":
        return None
    rows = d.get("rows") or []
    for r in rows:
        r["halluc_code"] = bool(r.get("unsupported")) or bool(r.get("det_forbid"))
        r["halluc"] = r["halluc_code"] or bool(r.get("must_not_violated"))
        r.setdefault("t_s", r.get("t_total"))
    m = metrics(rows)
    m["run"], m["note"] = d.get("run"), "from outputs/eval_latest_test.json (final run); hallucination there is must-not + det checks only"
    return m


def report() -> dict:
    jud = [json.loads(l) for l in JUD.open()] if JUD.exists() else []
    hist_rows, meta = judge_history()
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "judge": J.JUDGE_VERSION, "stamp": None, "systems": [],
           "sets": ["dev", "dbq", "test"], "notes": []}
    if jud:
        out["stamp"] = jud[0].get("stamp")
    for name in SYSTEMS:
        row = {"system": name, "label": LABEL[name], "kind": "fresh"}
        for s in ("dev", "dbq"):
            rs = [r for r in jud if r["system"] == name and r["set"] == s]
            row[s] = metrics(rs) if rs else None
        row["test"] = _test_column() if name == "L4" else None
        out["systems"].append(row)
    reflex_wired = any("REFLEX_ENABLED" in p.read_text(errors="ignore") for p in (REPO / "src" / "helix_ai").rglob("*.py")
                       if "reflex" not in p.parts and p.name != "benchmark_final.py")
    out["systems"].append({"system": "L5", "label": LABEL["L5"], "kind": "planned" if not reflex_wired else "todo",
                           "dev": None, "dbq": None, "test": None,
                           "status": "planned, not measured (the Reflex is not wired into main)" if not reflex_wired
                           else "wired: run with REFLEX_ENABLED=1"})
    for run_id, tag in HISTORY:
        rs = [r for r in hist_rows if r["run"] == run_id]
        e = meta.get(run_id, {})
        stored_v = sorted({(r.get("stored_judge") or {}).get("judge_version") or "v1" for r in rs})
        out["systems"].append({"system": f"history:{tag}", "kind": "history",
                               "label": f"helix {tag} ({'4' if run_id.startswith('20261204') else '5'} Dec {run_id[9:11]}:{run_id[11:13]})",
                               "tag": e.get("tag", ""),
                               "run": run_id, "stored_judge": stored_v,
                               "stored": {k: e.get(k) for k in ("correct_2", "correctness_mean", "outcome_accuracy",
                                                                "latency_p50_s", "latency_p95_s", "no_llm_share")},
                               "dev": metrics(rs) if rs else None, "dbq": None, "test": None})
    calls = [json.loads(l) for l in CALLS.open()] if CALLS.exists() else []
    out["gateway"] = gateway_load(calls)
    (settings.outputs_dir / "benchmark_final.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    write_md(out)
    plot(out)
    timing_report()
    return out


def gateway_load(calls: list[dict]) -> dict:
    ok = [c for c in calls if "error" not in c and not c.get("cached")]
    by_model: dict[str, list] = {}
    for c in ok:
        by_model.setdefault(c["model"], []).append(c)
    res = {"calls": len(calls), "errors": len(calls) - len(ok), "by_model": {}}
    for m, cs in by_model.items():
        cs.sort(key=lambda c: c["t"])
        thirds = [cs[i * len(cs) // 3:(i + 1) * len(cs) // 3] for i in range(3)]
        res["by_model"][m] = {"n": len(cs), "p50_s": _q([c["latency_s"] for c in cs], 0.5),
                              "p95_s": _q([c["latency_s"] for c in cs], 0.95),
                              "p50_by_third_of_run": [_q([c["latency_s"] for c in t], 0.5) for t in thirds]}
    return res


def _pct(m: dict | None, key: str) -> str:
    if not m or not m.get(key) or m[key]["n"] == 0:
        return "–"
    x = m[key]
    lo, hi = x["ci95"]
    return f"{x['k']}/{x['n']} ({x['rate']:.0%}, {lo:.0%}–{hi:.0%})"


def write_md(out: dict) -> None:
    L = ["# Final benchmark", "",
         f"`uv run python -m helix_ai.eval.benchmark_final` · {out['generated']} · judge apertus-v1-5-70b, eval/judge.py "
         f"{out['judge']} (v2 + language rule) · code {out['stamp']}", "",
         "Each cell: count / n (rate, 95 % Wilson interval). Sets are never mixed. Fresh systems ran interleaved per "
         "question, concurrency 1, LLM cache off.", ""]
    for s in ("dev", "dbq", "test"):
        rows = [r for r in out["systems"] if r.get(s) or (r["kind"] == "planned" and s != "test")]
        if s == "test" and not any(r.get("test") for r in out["systems"]):
            L += ["## test (5)", "", "`pending`: added from the final test run (09:30), L4 only.", ""]
            continue
        title = {"dev": "dev: SFS practice set (training 10 + extra 10)", "dbq": "DBQ: 151 registry-generated questions",
                 "test": "test: 5 held-out questions (final run)"}[s]
        L += [f"## {title}", "",
              "| system | hallucination | of which code check | right outcome | fully correct | right doc | right page | "
              "p50 s | p95 s | LLM calls / q | tokens in / out per q | no LLM |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            m = r.get(s)
            if r["kind"] == "planned":
                L.append(f"| {r['label']} | {r['status']} |||||||||||")
                continue
            tok = (f"{m['tokens_in_per_q']} / {m['tokens_out_per_q']}" if m.get("tokens_in_per_q") is not None
                   else ("0 / 0" if m.get("tokens_logged") else "not logged"))
            oc = _pct(m, "outcome") + (f" ({m['outcome_by_judge']} by judge)" if m.get("outcome_by_judge") else "")
            lat = (f"{m['p50_s']} | {m['p95_s']}" if r["kind"] != "history" else f"{m['p50_s']}* | {m['p95_s']}*")
            L.append(f"| {r['label']} | {_pct(m, 'halluc')} | {_pct(m, 'halluc_code')} | {oc} | {_pct(m, 'correct')} | "
                     f"{_pct(m, 'doc')} | {_pct(m, 'page')} | {lat} | {m['llm_calls_per_q']} | {tok} | {_pct(m, 'no_llm')} |")
        L.append("")
    hist = [r for r in out["systems"] if r["kind"] == "history"]
    if hist:
        L += ["History rows: stored dev answers re-judged with the current judge (no new answers). Version, stored judge "
              "and stored scores for comparison:", "", "| run | version (changelog tag) | stored judge | stored correct_2 | "
              "stored mean | stored p50 s |", "|---|---|---|---|---|---|"]
        for r in hist:
            st = r["stored"]
            L.append(f"| {r['label']} | {r.get('tag', '')} | {', '.join(r['stored_judge'])} | {st.get('correct_2')} | "
                     f"{st.get('correctness_mean')} | {st.get('latency_p50_s')} |")
        L += ["", "\\* latency as logged at the time (cache state and gateway load of that night, not re-measured).", ""]
    g = out["gateway"]
    L += ["## Gateway load during the fresh run", "", f"{g['calls']} gateway calls, {g['errors']} failed.", "",
          "| model | calls | p50 s | p95 s | p50 s in 1st / 2nd / 3rd third of the run |", "|---|---|---|---|---|"]
    for m, x in g["by_model"].items():
        L.append(f"| {m} | {x['n']} | {x['p50_s']} | {x['p95_s']} | {' / '.join(str(v) for v in x['p50_by_third_of_run'])} |")
    L += ["", "## Notes", "",
          "1. **Small n.** dev has 20 questions and test 5: one question moves a rate by 5 or 20 points. Read the Wilson "
          "intervals, not the point estimates; DBQ (151) is larger but generated from the registry, so it favours "
          "lookups the registry covers.",
          "2. **Judge-based vs code-based.** Fully correct is the Apertus-70B judge (v2 rules + language cap in code). "
          "The code check part of hallucination (unsupported number / code, forbidden term) and right outcome on "
          "labelled items are counted by code. Must-not-say hits and right outcome on unlabelled dev items and on all "
          "RAG answers (no outcome field) come from the judge. On 10 hand-checked verdicts the judge agreed 6 times.",
          "3. **Gateway load.** All systems share one gateway; latency includes its queueing. The per-call log "
          "(data/benchmark_final/gateway_calls.jsonl) and the thirds above show whether load drifted during the run. "
          "Interleaving per question spreads drift evenly over the systems.",
          "4. **What the RAG baseline is.** LlamaIndex defaults on the same pages and the same embedding model "
          "(BGE-M3), top-5 chunks, default QA prompt, same 70B. It has no reranker, no product registry, no routing or "
          "templates, no verifier, no outcome field, and no citations beyond the retrieved chunks. One system line "
          "asks for the question's language. It is a standard baseline, not a tuned competitor.",
          "5. **What \"next\" means.** L5 (Reflex router) is planned and not measured: it is not wired into main, so no "
          "number is shown. The test column comes only from the final 09:30 run.", ""]
    (settings.outputs_dir / "benchmark_final.md").write_text("\n".join(L) + "\n")


def plot(out: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = [r for r in out["systems"] if r.get("dev") or r.get("dbq")]
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.6, 1]})
    names, x = [], 0
    colors = {"correct": "#2b6cb0", "halluc": "#c53030", "outcome": "#2f855a"}
    ticks = []
    for r in rows:
        for s in ("dev", "dbq"):
            m = r.get(s)
            if not m:
                continue
            for j, key in enumerate(("correct", "halluc", "outcome")):
                v = m[key]
                lo, hi = v["ci95"]
                a.bar(x + j * 0.26, v["rate"], 0.26, color=colors[key])
                a.errorbar(x + j * 0.26, v["rate"], yerr=[[v["rate"] - lo], [hi - v["rate"]]], color="#333", capsize=2, lw=0.8)
            ticks.append((x + 0.26, f"{r['system'].replace('history:', 'h:')}\n{s}"))
            names.append(r["system"])
            x += 1
    a.set_xticks([t for t, _ in ticks], [l for _, l in ticks], fontsize=7)
    a.set_ylim(0, 1.08)
    a.set_ylabel("share of questions (95 % Wilson)")
    a.set_title("(a) quality: fully correct / hallucination / right outcome")
    from matplotlib.patches import Patch
    a.legend(handles=[Patch(color=colors["correct"], label="fully correct (judge)"),
                      Patch(color=colors["halluc"], label="hallucination (code check + must-not)"),
                      Patch(color=colors["outcome"], label="right outcome")], fontsize=8, loc="upper left")
    lat = [(f"{r['system']}\n{s}", r[s]["p50_s"]) for r in rows if r["kind"] == "fresh" for s in ("dev", "dbq")
           if r.get(s) and r[s]["p50_s"]]
    b.barh([l for l, _ in lat], [max(v, 0.005) for _, v in lat], color="#4a5568")
    b.set_xscale("log")
    b.set_xlabel("median latency per question, s (log scale; cache off, concurrency 1)")
    b.set_title("(b) median latency")
    for i, (_, v) in enumerate(lat):
        b.text(max(v, 0.005) * 1.1, i, f"{v:.2f} s", va="center", fontsize=8)
    b.tick_params(axis="y", labelsize=8)
    fig.suptitle("helix_ai final benchmark (dev and DBQ kept separate; L5 planned, not measured)", fontsize=11)
    fig.tight_layout()
    fig.savefig(settings.outputs_dir / "benchmark_final.png", dpi=150)


# ------------------------------------------------------------------ timing log: where each question's time went

def _why(r: dict, intent: str | None) -> tuple[str, dict]:
    """Plain-language reason for one question's latency, from its logged gateway calls."""
    calls = r.get("calls") or []
    ok = [c for c in calls if "error" not in c]
    gw = round(sum(c.get("latency_s") or 0 for c in calls), 2)
    local = round(max(0.0, (r.get("t_s") or 0) - gw), 2)
    by_model: dict[str, float] = {}
    for c in ok:
        by_model[c["model"]] = round(by_model.get(c["model"], 0) + (c.get("latency_s") or 0), 2)
    out_tok = sum(c.get("out") or 0 for c in ok)
    parts = []
    if r.get("error"):
        parts.append(f"error: {r['error'][:80]}")
    errs = [c for c in calls if "error" in c]
    if errs:
        parts.append(f"{len(errs)} failed gateway call(s), {round(sum(c['latency_s'] for c in errs), 1)} s lost "
                     f"({errs[0]['error'][:60]})")
    if not calls:
        parts.append("no LLM call" + (f" (template, route {intent})" if intent else ""))
    if len(ok) > 1:
        parts.append(f"{len(ok)} LLM calls (" + ", ".join(f"{m.replace('apertus-v1-5-', '')} {v} s" for m, v in by_model.items()) + ")")
    elif len(ok) == 1:
        c = ok[0]
        parts.append(f"1 call {c['model'].replace('apertus-v1-5-', '')} {c['latency_s']} s, {c.get('out')} tokens out"
                     + (f" (~{round(c.get('out') / c['latency_s'])} tok/s)" if c.get("out") and c["latency_s"] else ""))
    if gw and r.get("t_s") and gw > 0.8 * r["t_s"]:
        parts.append("time = gateway wait")
    if local > 2:
        parts.append(f"{local} s local (retrieval / rerank / embedding)")
    if out_tok > 250:
        parts.append(f"long answer ({out_tok} tokens): generation time grows with length")
    return "; ".join(parts), {"gateway_s": gw, "local_s": local, "by_model": by_model, "tokens_out": out_tok}


def timing_report(top: int = 12) -> dict:
    from ..engine.router import route
    rows = [json.loads(l) for l in ANS.open()] if ANS.exists() else []
    qtext = {(s, i["ID"]): i["Question"] for s in ("dev", "dbq") for i in items(s)}
    intents: dict[tuple, str] = {}
    for r in rows:
        if r["system"] == "L4" and (r["set"], r["id"]) not in intents:
            try:
                intents[(r["set"], r["id"])] = route(qtext[(r["set"], r["id"])]).intent
            except Exception:  # noqa: BLE001
                intents[(r["set"], r["id"])] = "?"
    log = []
    for r in rows:
        intent = intents.get((r["set"], r["id"])) if r["system"] == "L4" else None
        why, br = _why(r, intent)
        log.append({"system": r["system"], "set": r["set"], "id": r["id"], "t_s": r["t_s"], "intent": intent,
                    "llm_calls": len(r.get("calls") or []), **br, "why": why,
                    "calls": [{k: c.get(k) for k in ("model", "latency_s", "in", "out", "error", "t")} for c in r.get("calls") or []]})
    summ = {}
    for sysn in SYSTEMS:
        ls = [x for x in log if x["system"] == sysn]
        tot = sum(x["t_s"] or 0 for x in ls) or 1
        summ[sysn] = {"n": len(ls), "total_s": round(tot, 1), "gateway_share": round(sum(x["gateway_s"] for x in ls) / tot, 3),
                      "local_share": round(sum(x["local_s"] for x in ls) / tot, 3),
                      "slowest": sorted(ls, key=lambda x: -(x["t_s"] or 0))[:top]}
    per_intent: dict[str, list] = {}
    for x in log:
        if x["system"] == "L4":
            per_intent.setdefault(x["intent"] or "?", []).append(x)
    intents_tab = sorted(({"intent": k, "n": len(v), "llm_share": round(sum(1 for x in v if x["llm_calls"]) / len(v), 2),
                           "p50_s": _q([x["t_s"] for x in v], 0.5), "max_s": round(max(x["t_s"] for x in v), 2),
                           "total_s": round(sum(x["t_s"] for x in v), 1)} for k, v in per_intent.items()),
                         key=lambda d: -d["total_s"])
    res = {"summary": {k: {kk: vv for kk, vv in v.items() if kk != "slowest"} for k, v in summ.items()},
           "l4_by_intent": intents_tab, "rows": log}
    (OUT_DIR / "timing_log.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    L = ["# Final benchmark: timing log (why each question took its time)", "",
         "From `data/benchmark_final/answers.jsonl` (fresh run: cache off, concurrency 1, interleaved). gateway = sum of "
         "the logged Apertus call latencies for that question; local = the rest (retrieval, rerank, embedding, "
         "templates, Python). Full per-call log: `data/benchmark_final/timing_log.json` and `gateway_calls.jsonl`.", "",
         "## Where the time goes", "", "| system | questions | total s | gateway share | local share |", "|---|---|---|---|---|"]
    for k, v in summ.items():
        L.append(f"| {LABEL[k]} | {v['n']} | {v['total_s']} | {v['gateway_share']:.0%} | {v['local_share']:.0%} |")
    L += ["", "## L4 by route (where to gain speed)", "",
          "Routes sorted by total time spent. A route with a high LLM share and many questions is the next candidate "
          "for a template or a smaller model.", "", "| route (intent) | questions | answered with LLM | p50 s | max s | total s |",
          "|---|---|---|---|---|---|"]
    for d in intents_tab:
        L.append(f"| {d['intent']} | {d['n']} | {d['llm_share']:.0%} | {d['p50_s']} | {d['max_s']} | {d['total_s']} |")
    for k, v in summ.items():
        L += ["", f"## Slowest {top}: {LABEL[k]}", "", "| set | id | s | route | why |", "|---|---|---|---|---|"]
        for x in v["slowest"]:
            L.append(f"| {x['set']} | {x['id']} | {x['t_s']} | {x['intent'] or '–'} | {x['why']} |")
    (settings.outputs_dir / "benchmark_final_timing.md").write_text("\n".join(L) + "\n")
    return res


# ------------------------------------------------------------------ speed fixes: L4 re-timed, before vs after

SPEED = OUT_DIR / "speed_l4.jsonl"


def speed_check(sets: list[str]) -> None:
    """Re-time L4 alone (cache off, concurrency 1) after the speed fixes and compare per route with the L4 rows of the
    final benchmark run. Writes data/benchmark_final/speed_l4.jsonl and outputs/benchmark_speed_fix.md."""
    global _cur
    from . import levels as LV
    from ..engine.router import route
    llm.READ_CACHE, llm.WRITE_CACHE = False, False
    LV.S.warmup()
    stamp = LV.index_stamp()
    new = []
    for s in sets:
        for k, it in enumerate(items(s)):
            with _cur_lock:
                _cur = []
            t0 = time.perf_counter()
            try:
                res, err = LV.level_l4(it["Question"]), None
            except Exception as e:  # noqa: BLE001
                res, err = {"answer": "", "outcome": "error"}, repr(e)[:300]
            dt = time.perf_counter() - t0
            with _cur_lock:
                calls, _cur = _cur, None
            new.append({"system": "L4", "set": s, "id": it["ID"], "stamp": stamp, "t_s": round(dt, 3), "error": err,
                        "answer": res.get("answer", ""), "outcome": res.get("outcome"), "calls": calls})
            print(f"speed {s} {k + 1}/{len(items(s))} {it['ID']} {dt:.2f}s", flush=True)
    SPEED.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in new))
    old = {(r["set"], r["id"]): r for r in map(json.loads, ANS.open()) if r["system"] == "L4"}
    qtext = {(s, i["ID"]): i["Question"] for s in sets for i in items(s)}
    tab: dict[tuple, dict] = {}
    for r in new:
        key = (r["set"], r["id"])
        o = old.get(key)
        if not o:
            continue
        intent = route(qtext[key]).intent
        d = tab.setdefault((r["set"], intent), {"n": 0, "old": [], "new": [], "old_llm": 0, "new_llm": 0, "old_out": 0, "new_out": 0,
                                                "same": 0})
        d["n"] += 1
        d["old"].append(o["t_s"]); d["new"].append(r["t_s"])
        d["old_llm"] += bool(o.get("calls")); d["new_llm"] += bool(r.get("calls"))
        d["old_out"] += sum(c.get("out") or 0 for c in o.get("calls") or [])
        d["new_out"] += sum(c.get("out") or 0 for c in r.get("calls") or [])
        d["same"] += (o.get("answer") or "").strip() == (r.get("answer") or "").strip()
    L = ["# Speed fixes: L4 before vs after", "",
         f"Before: L4 rows of the final benchmark run (`data/benchmark_final/answers.jsonl`). After: L4 re-run on {stamp} "
         "(`data/benchmark_final/speed_l4.jsonl`). Both cache off, concurrency 1, same gateway; the gateway's own speed "
         "varies over the day, so compare totals and LLM share first, single times second.", "",
         "Fixes measured: (2) ask-backs (clarify) from a 4-language template (1a31b7f); (3) range lookups ('which lengths "
         "does X come in') and item lookups whose name contains a membrane (FI-P-6,8-TPO) use the lookup template "
         "(a27ed02). The open_question rows of the 07:00 run used a concise-answer prompt with max_tokens 600 that was "
         "rejected afterwards (outputs/concise_ab.md): ignore those rows.", ""]
    for s in sets:
        rows = [(k[1], v) for k, v in tab.items() if k[0] == s]
        if not rows:
            continue
        L += [f"## {s}", "", "| route | n | LLM before → after | p50 s before → after | total s before → after | "
              "output tokens before → after | same answer |", "|---|---|---|---|---|---|---|"]
        tot_o = tot_n = 0.0
        for intent, d in sorted(rows, key=lambda x: -sum(x[1]["old"])):
            tot_o += sum(d["old"]); tot_n += sum(d["new"])
            L.append(f"| {intent} | {d['n']} | {d['old_llm']} → {d['new_llm']} | {_q(d['old'], 0.5)} → {_q(d['new'], 0.5)} | "
                     f"{sum(d['old']):.1f} → {sum(d['new']):.1f} | {d['old_out']} → {d['new_out']} | {d['same']}/{d['n']} |")
        allo = [x for _, d in rows for x in d["old"]]; alln = [x for _, d in rows for x in d["new"]]
        L.append(f"| **all** | {len(allo)} | {sum(d['old_llm'] for _, d in rows)} → {sum(d['new_llm'] for _, d in rows)} | "
                 f"{_q(allo, 0.5)} → {_q(alln, 0.5)} | {tot_o:.1f} → {tot_n:.1f} | | |")
        L.append(f"\np95 s: {_q(allo, 0.95)} → {_q(alln, 0.95)}\n")
    (settings.outputs_dir / "benchmark_speed_fix.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-rag", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--timing", action="store_true", help="only the timing log (no judge needed)")
    ap.add_argument("--speed", action="store_true", help="re-time L4 alone and compare with the benchmark run per route")
    ap.add_argument("--sets", default="dev,dbq")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3, help="judge concurrency (judging is not timed)")
    a = ap.parse_args()
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    if a.build_rag:
        rag_engine()
    if a.run:
        run(a.sets.split(","), a.limit)
    if a.judge:
        judge_all(a.workers)
    if a.report:
        report()
    if a.timing:
        timing_report()
    if a.speed:
        speed_check(a.sets.split(","))


if __name__ == "__main__":
    main()
