"""Team answer memory: a verified answer given to one person is reused for the next person who asks the same thing.

Safety first (a fast answer for the wrong product is the failure we must not create):
- Only verified LLM answers are stored (template answers are already instant): verifier ok, not deferred / fallback,
  confidence high or medium, outcome answer / no_answer.
- Reuse needs ALL of: same language; cosine >= THRESHOLD on BGE-M3 question vectors (the index's own model); and an
  identical entity signature: intent, product codes, items, material numbers, mm values, substrate, membrane,
  systems. "BS-6,1×300" never reuses an answer about "BS-6,1×320"; a zone-context question carries its build-up.
- Entries are tied to the knowledge stamp (registry + index file times): rebuilding either retires them all.
- Feedback per entry: helpful / unclear / wrong. "wrong" retires the entry; an entry with more "unclear" than
  "helpful" is not reused (the next person gets a fresh answer). A follow-up question asked within FOLLOWUP_S after an
  answer is attached to it, so the next person also sees what the first person needed to ask.
Lives in the field layer only: the scored engine and the evals never read it. Storage: data/field/answer_memory.sqlite.
"""
from __future__ import annotations

import contextvars
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

import numpy as np

from ..config import settings

DB = settings.data_dir / "field" / "answer_memory.sqlite"
THRESHOLD = 0.90
FOLLOWUP_S = 180
FOLLOWUP_SIM = 0.75
_lock = threading.Lock()
_con: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _con
    if _con is None:
        DB.parent.mkdir(parents=True, exist_ok=True)
        _con = sqlite3.connect(DB, check_same_thread=False)
        _con.row_factory = sqlite3.Row
        _con.executescript("""
CREATE TABLE IF NOT EXISTS qa (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, asked_by TEXT, lang TEXT, question TEXT,
  signature TEXT, vec BLOB, result TEXT, stamp TEXT, uses INT DEFAULT 0, helpful INT DEFAULT 0, unclear INT DEFAULT 0,
  wrong INT DEFAULT 0, last_used REAL, t_s REAL, llm_calls INT, tokens_in INT, tokens_out INT, model TEXT);
CREATE TABLE IF NOT EXISTS reuse (id INTEGER PRIMARY KEY AUTOINCREMENT, qa_id INT, ts REAL, by TEXT, t_s REAL,
  similarity REAL, question TEXT);
CREATE TABLE IF NOT EXISTS followup (id INTEGER PRIMARY KEY AUTOINCREMENT, qa_id INT, ts REAL, asked_by TEXT,
  question TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, qa_id INT, ts REAL, by TEXT, verdict TEXT,
  note TEXT);
""")
    return _con


# ---- token accounting for one engine call (field layer only: wraps llm.chat, the engine is unchanged)
_usage: contextvars.ContextVar[dict | None] = contextvars.ContextVar("helix_usage", default=None)
_wrapped = False


def _install_counter() -> None:
    global _wrapped
    if _wrapped:
        return
    from .. import llm
    orig = llm.chat

    def counted(*a, **k):
        res = orig(*a, **k)
        u = _usage.get()
        if u is not None:
            us = res.usage or {}
            u["calls"] += 1
            u["in"] += int(us.get("prompt_tokens") or 0)
            u["out"] += int(us.get("completion_tokens") or 0)
        return res
    llm.chat = counted
    _wrapped = True


@contextmanager
def track():
    """with track() as u: ... → u = {'calls', 'in', 'out'} for the LLM calls made inside (cached calls included)."""
    _install_counter()
    u = {"calls": 0, "in": 0, "out": 0}
    tok = _usage.set(u)
    try:
        yield u
    finally:
        _usage.reset(tok)


def stamp() -> str:
    """Knowledge version: registry + index modification times. A rebuild retires every stored answer."""
    parts = []
    for p in (settings.data_dir / "registry.sqlite", settings.data_dir / "index"):
        try:
            parts.append(str(int(p.stat().st_mtime)))
        except OSError:
            parts.append("0")
    return "-".join(parts)


def signature(question: str) -> dict:
    from ..engine.router import route
    ro = route(question)
    e = ro.ent
    norm = lambda xs: sorted({str(x).lower() for x in (xs or [])})  # noqa: E731
    return {"intent": ro.intent, "codes": norm(e.get("codes")), "items": norm(e.get("items")), "matnos": norm(e.get("matnos")),
            "mm": sorted({float(x) for x in e.get("mm_values") or []}), "substrate": e.get("substrate"),
            "membrane": (e.get("membrane") or "").lower() or None, "systems": norm(e.get("systems"))}


def _vec(question: str) -> np.ndarray:
    from ..index import search as S
    return S.query_vectors([question])[0].astype(np.float32)


def warmup() -> None:
    try:
        _vec("warm-up")
        signature("warm-up")
    except Exception:  # noqa: BLE001
        pass


def eligible(res: dict) -> bool:
    v = res.get("verify") or {}
    return (res.get("route", {}).get("model") not in (None, "template", "evidence-only") and v.get("ok", False)
            and not v.get("deferred") and not v.get("fallback") and res.get("confidence") in ("high", "medium")
            and res.get("outcome") in ("answer", "no_answer") and bool((res.get("answer") or "").strip()))


def lookup(question: str, lang: str, count: bool = True) -> dict | None:
    """Best stored answer for this question, or None. Returns {'id', 'similarity', 'result', ...}."""
    t0 = time.perf_counter()
    sig = json.dumps(signature(question), sort_keys=True)
    st = stamp()
    with _lock:
        rows = _db().execute("SELECT * FROM qa WHERE lang=? AND signature=? AND stamp=? AND wrong=0 AND unclear<=helpful "
                             "AND vec IS NOT NULL",
                             (lang, sig, st)).fetchall()
    if not rows:
        return None
    q = _vec(question)
    best, sim = None, -1.0
    for r in rows:
        s = float(np.dot(q, np.frombuffer(r["vec"], dtype=np.float32)))
        if s > sim:
            best, sim = r, s
    if best is None or sim < THRESHOLD:
        return None
    with _lock:
        if count:
            _db().execute("UPDATE qa SET uses=uses+1, last_used=? WHERE id=?", (time.time(), best["id"]))
            _db().commit()
        fu = [dict(x) for x in _db().execute("SELECT question, answer, asked_by FROM followup WHERE qa_id=? ORDER BY ts",
                                             (best["id"],)).fetchall()]
    return {"id": best["id"], "similarity": round(sim, 3), "result": json.loads(best["result"]), "asked_by": best["asked_by"],
            "asked_at": best["ts"], "original_question": best["question"], "uses": best["uses"] + 1,
            "helpful": best["helpful"], "unclear": best["unclear"], "followups": fu,
            "t_lookup_s": round(time.perf_counter() - t0, 3)}


def store(question: str, lang: str, res: dict, asked_by: str, t_s: float | None = None, usage: dict | None = None,
          defer_vec: bool = False) -> int | None:
    """Insert the answer; with defer_vec the question embedding (~0.1 s) is computed in the background, so the reply
    is not delayed (the entry becomes reusable a moment later)."""
    if not eligible(res):
        return None
    keep = {k: res.get(k) for k in ("question", "lang", "outcome", "answer", "text", "voice", "citations", "confidence",
                                    "confidence_label", "follow_up_question", "claims", "viz", "viz_data", "route", "verify")}
    with _lock:
        u = usage or {}
        cur = _db().execute("INSERT INTO qa (ts, asked_by, lang, question, signature, vec, result, stamp, t_s, llm_calls, "
                            "tokens_in, tokens_out, model) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (time.time(), asked_by, lang, question, json.dumps(signature(question), sort_keys=True),
                             None if defer_vec else _vec(question).tobytes(), json.dumps(keep, ensure_ascii=False), stamp(), t_s,
                             u.get("calls"), u.get("in"), u.get("out"), (res.get("route") or {}).get("model")))
        _db().commit()
        qid = cur.lastrowid
    if defer_vec:
        def _fill():
            try:
                v = _vec(question).tobytes()
                with _lock:
                    _db().execute("UPDATE qa SET vec=? WHERE id=?", (v, qid))
                    _db().commit()
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_fill, daemon=True).start()
    return qid


def record_reuse(qa_id: int, by: str, t_s: float, similarity: float, question: str) -> None:
    with _lock:
        _db().execute("INSERT INTO reuse (qa_id, ts, by, t_s, similarity, question) VALUES (?,?,?,?,?,?)",
                      (qa_id, time.time(), by, t_s, similarity, question))
        _db().commit()


def attach_followup(prev_qa_id: int | None, prev_ts: float | None, question: str, answer: str, asked_by: str) -> None:
    """A question asked soon after an answer by the same person is what they needed next: keep it with that answer."""
    if not prev_qa_id or not prev_ts or time.time() - prev_ts > FOLLOWUP_S:
        return
    with _lock:
        row = _db().execute("SELECT vec, unclear FROM qa WHERE id=?", (prev_qa_id,)).fetchone()
    if row is None or row["vec"] is None:
        return
    # only a question about the same thing (or any question after an "unclear"), not the next unrelated topic
    related = float(np.dot(_vec(question), np.frombuffer(row["vec"], dtype=np.float32))) >= FOLLOWUP_SIM
    if not related and not row["unclear"]:
        return
    with _lock:
        _db().execute("INSERT INTO followup (qa_id, ts, asked_by, question, answer) VALUES (?,?,?,?,?)",
                      (prev_qa_id, time.time(), asked_by, question, answer))
        _db().commit()


def feedback(qa_id: int, verdict: str, by: str = "", note: str = "") -> dict:
    if verdict not in ("helpful", "unclear", "wrong"):
        raise ValueError("verdict must be helpful | unclear | wrong")
    with _lock:
        _db().execute(f"UPDATE qa SET {verdict}={verdict}+1 WHERE id=?", (qa_id,))
        _db().execute("INSERT INTO feedback (qa_id, ts, by, verdict, note) VALUES (?,?,?,?,?)", (qa_id, time.time(), by, verdict, note))
        _db().commit()
        r = _db().execute("SELECT id, uses, helpful, unclear, wrong FROM qa WHERE id=?", (qa_id,)).fetchone()
    return dict(r) if r else {}


def summary() -> dict:
    with _lock:
        c = _db()
        n = c.execute("SELECT COUNT(*), COALESCE(SUM(uses),0) FROM qa WHERE stamp=?", (stamp(),)).fetchone()
        top = [dict(r) for r in c.execute("SELECT id, question, asked_by, uses, helpful, unclear, wrong FROM qa WHERE stamp=? "
                                          "ORDER BY uses DESC, ts DESC LIMIT 10", (stamp(),)).fetchall()]
    return {"answers": n[0], "reuses": n[1], "threshold": THRESHOLD, "top": top}


def graph(sim_edge: float = 0.80) -> dict:
    """Nodes and edges for the memory graph view: people, questions, products / substrates, cited pages, the model
    that answered; edges asked / reused / about / cites / answered-by / similar (cosine of the stored BGE-M3 vectors).
    Stats: seconds, LLM calls and tokens saved by reuses (original cost minus the reuse's own time)."""
    st = stamp()
    with _lock:
        c = _db()
        qa = [dict(r) for r in c.execute("SELECT * FROM qa WHERE stamp=? ORDER BY ts", (st,)).fetchall()]
        ru = [dict(r) for r in c.execute("SELECT r.* FROM reuse r JOIN qa q ON q.id=r.qa_id WHERE q.stamp=?", (st,)).fetchall()]
        fu = [dict(r) for r in c.execute("SELECT f.* FROM followup f JOIN qa q ON q.id=f.qa_id WHERE q.stamp=?", (st,)).fetchall()]
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def node(nid, kind, label, **kw):
        nodes.setdefault(nid, {"id": nid, "kind": kind, "label": label, **kw})
        return nid
    vecs = {}
    for q in qa:
        res = json.loads(q["result"])
        sig = json.loads(q["signature"])
        qid = node(f"q{q['id']}", "question", q["question"], uses=q["uses"], helpful=q["helpful"], unclear=q["unclear"],
                   wrong=q["wrong"], t_s=q["t_s"], llm_calls=q["llm_calls"], tokens=(q["tokens_in"] or 0) + (q["tokens_out"] or 0),
                   answer=(res.get("answer") or "")[:280], lang=q["lang"], intent=sig.get("intent"))
        who = q["asked_by"] or "anonymous"
        edges.append({"s": node(f"p:{who}", "warmup" if who.startswith("warm-up") else "person", who), "t": qid, "kind": "asked"})
        if sig.get("intent"):
            edges.append({"s": qid, "t": node(f"i:{sig['intent']}", "route", f"route: {sig['intent'].replace('_', ' ')}"), "kind": "routed"})
        nodes[qid]["cites"] = [f"{c.get('doc_title')} p. {c.get('page')}" for c in (res.get("citations") or [])[:3] if c.get("doc_title")]
        nodes[qid]["confidence"] = res.get("confidence")
        m = q["model"] or "?"
        edges.append({"s": qid, "t": node(f"m:{m}", "model", {"apertus-v1-5-70b": "Apertus 70B", "apertus-v1-5-8b": "Apertus 8B"}.get(m, m)),
                      "kind": "answered by"})
        for x in (sig.get("codes") or []) + (sig.get("items") or []):
            edges.append({"s": qid, "t": node(f"e:{x}", "product", x), "kind": "about"})
        for x in [sig.get("substrate"), sig.get("membrane"), *(sig.get("systems") or [])]:
            if x:
                edges.append({"s": qid, "t": node(f"e:{x}", "topic", x), "kind": "about"})
        for ci in (res.get("citations") or [])[:3]:
            if ci.get("doc_title"):
                lab = f"{ci['doc_title']}" + (f" p. {ci['page']}" if ci.get("page") else "")
                edges.append({"s": qid, "t": node(f"d:{lab}", "source", lab), "kind": "cites"})
        if q["vec"] is not None:
            vecs[qid] = np.frombuffer(q["vec"], dtype=np.float32)
    ids = list(vecs)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            s_ = float(np.dot(vecs[a], vecs[b]))
            if s_ >= sim_edge:
                edges.append({"s": a, "t": b, "kind": "similar", "w": round(s_, 3)})
    byq = {q["id"]: q for q in qa}
    saved_s = calls = tok = 0.0
    for r in ru:
        q = byq.get(r["qa_id"])
        rid = node(f"r{r['id']}", "reuse", r["question"], t_s=r["t_s"], similarity=r["similarity"])
        edges.append({"s": node(f"p:{r['by']}", "person", r["by"]), "t": rid, "kind": "asked"})
        edges.append({"s": rid, "t": f"q{r['qa_id']}", "kind": "reused", "w": r["similarity"]})
        if q:
            saved_s += max(0.0, (q["t_s"] or 0) - (r["t_s"] or 0))
            calls += q["llm_calls"] or 0
            tok += (q["tokens_in"] or 0) + (q["tokens_out"] or 0)
    for f in fu:
        fid = node(f"f{f['id']}", "followup", f["question"], answer=(f["answer"] or "")[:200])
        edges.append({"s": f"q{f['qa_id']}", "t": fid, "kind": "follow-up"})
    node("m:bge", "model", "BGE-M3 similarity")
    for q in qa:
        edges.append({"s": "m:bge", "t": f"q{q['id']}", "kind": "indexed"})
    return {"nodes": list(nodes.values()), "edges": [e for e in edges if e["s"] in nodes and e["t"] in nodes],
            "stats": {"answers": len(qa), "reuses": len(ru),
                      "warmup_answers": sum(1 for q in qa if (q["asked_by"] or "").startswith("warm-up")),
                      "hit_rate": round(len(ru) / (len(ru) + len(qa)), 2) if (ru or qa) else None, "seconds_saved": round(saved_s, 1), "llm_calls_saved": int(calls),
                      "tokens_saved": int(tok), "threshold": THRESHOLD,
                      "avg_reuse_s": _median([r["t_s"] for r in ru], 3),  # medians: one cold start must not dominate
                      "avg_original_s": _median([q["t_s"] for q in qa], 2)}}


def _median(xs: list, nd: int):
    xs = sorted(x for x in xs if x is not None)
    return round(xs[len(xs) // 2], nd) if xs else None


# ---- samples + warm-up (questions from files at runtime; answers always from the engine)

DEMO_FILE = settings.data_dir.parent / "docs" / "examples" / "demo_questions.json"


def samples() -> list[dict]:
    """Demo questions (docs/examples/demo_questions.json) + the SFS practice set (dev), read at runtime."""
    out = []
    try:
        for x in json.loads(DEMO_FILE.read_text())["questions"]:
            out.append({"q": x["q"], "lang": x.get("lang"), "source": "demo"})
    except (OSError, ValueError, KeyError):
        pass
    try:
        from ..eval.run_eval import load_split
        for it in load_split("dev"):
            out.append({"q": it["Question"], "lang": (it.get("Language") or "").lower() or None, "source": "SFS practice set",
                        "id": it.get("ID")})
    except Exception:  # noqa: BLE001
        pass
    seen = set()
    return [x for x in out if not (x["q"] in seen or seen.add(x["q"]))]


def dbq_llm_samples() -> list[dict]:
    """DBQ questions that need the LLM (open questions, comparisons, install, pre-drilling); templates are instant."""
    from ..engine.router import route
    try:
        from ..eval import dbq as DBQ
        items = DBQ.load()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in items:
        if route(it["Question"]).intent in ("open_question", "compare", "install", "predrill", "same_material", "combinations"):
            out.append({"q": it["Question"], "lang": (it.get("Language") or "").lower() or None, "source": "DBQ", "id": it["ID"]})
    return out


def warm(sources: tuple[str, ...] = ("demo", "SFS practice set")) -> list[dict]:
    """Ask every sample once through the normal engine (no photo, no zone context) and store the verified LLM
    answers, labelled 'warm-up'. Template answers are not stored (already instant)."""
    from ..engine import pipeline
    log = []
    for x in samples() + (dbq_llm_samples() if "DBQ" in sources else []):
        if x["source"] not in sources:
            continue
        q = x["q"]
        t0 = time.perf_counter()
        lang = x.get("lang") if x.get("lang") in ("de", "en", "fr", "it") else None
        try:
            hit = lookup(q, lang, count=False) if lang else None
            if hit:
                log.append({"q": q, "status": "already in memory", "id": hit["id"]})
                continue
            with track() as u:
                res = pipeline.ask(q, lang)
            mid = store(q, res.get("lang") or lang or "en", res, f"warm-up ({x['source']})", round(time.perf_counter() - t0, 3), u)
            log.append({"q": q, "status": "stored" if mid else f"not stored ({(res.get('route') or {}).get('model')})", "id": mid,
                        "t_s": round(time.perf_counter() - t0, 2)})
        except Exception as e:  # noqa: BLE001
            log.append({"q": q, "status": f"error {e!r}"[:120]})
    return log


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="team answer memory: warm-up with the demo questions + SFS practice set")
    ap.add_argument("--warm", action="store_true")
    ap.add_argument("--dbq", action="store_true", help="also the DBQ questions that need the LLM")
    a = ap.parse_args()
    if a.warm:
        for r in warm(("demo", "SFS practice set", "DBQ") if a.dbq else ("demo", "SFS practice set")):
            print(f"{r.get('t_s', 0):6.2f}s  {r['status']:28s} {r['q'][:80]}")
        print(summary())


# ---- predictive typing: suggestions while the person types

def _words(s: str) -> set[str]:
    import re as _re
    return {w for w in _re.findall(r"[\wäöüÄÖÜß,×-]+", s.lower()) if len(w) > 2}


def suggest(q: str, k: int = 5) -> list[dict]:
    """Team-memory questions close in meaning (instant answers) + sample questions sharing words with the draft."""
    q = (q or "").strip()
    if len(q) < 4:
        return []
    out: list[dict] = []
    if len(q) >= 8:
        with _lock:
            rows = _db().execute("SELECT id, question, lang, result, uses FROM qa WHERE stamp=? AND wrong=0 AND vec IS NOT NULL "
                                 "AND unclear<=helpful", (stamp(),)).fetchall()
            vecs = {r["id"]: _db().execute("SELECT vec FROM qa WHERE id=?", (r["id"],)).fetchone()["vec"] for r in rows}
        if rows:
            v = _vec(q)
            scored = sorted(((float(np.dot(v, np.frombuffer(vecs[r["id"]], dtype=np.float32))), r) for r in rows),
                            key=lambda x: -x[0])
            for sim, r in scored[:3]:
                if sim >= 0.72:
                    out.append({"q": r["question"], "kind": "memory", "similarity": round(sim, 3), "lang": r["lang"],
                                "preview": (json.loads(r["result"]).get("answer") or "")[:110], "uses": r["uses"]})
    have = {x["q"] for x in out}
    qw = _words(q)
    cands = []
    for x in samples():
        if x["q"] in have:
            continue
        sw = _words(x["q"])
        overlap = len(qw & sw)
        if overlap or x["q"].lower().startswith(q.lower()):
            cands.append((overlap + (3 if x["q"].lower().startswith(q.lower()) else 0), x))
    for _, x in sorted(cands, key=lambda c: -c[0])[: max(0, k - len(out))]:
        out.append({"q": x["q"], "kind": "sample", "source": x["source"], "lang": x.get("lang")})
    return out[:k]


def doc_titles(n: int = 60) -> list[dict]:
    """Real document titles from the registry (for the 'reading the documents' animation)."""
    import sqlite3 as _sq
    try:
        c = _sq.connect(settings.data_dir / "registry.sqlite")
        rows = c.execute("SELECT doc_title, doc_type, n_pages FROM doc WHERE doc_title IS NOT NULL "
                         "ORDER BY CASE WHEN doc_type='product_sheet' THEN 0 WHEN doc_type LIKE 'catalog%' THEN 1 "
                         "WHEN doc_title LIKE '%Declaration%' THEN 2 ELSE 3 END, RANDOM() LIMIT ?", (n,)).fetchall()
        total = c.execute("SELECT COUNT(*) FROM doc").fetchone()[0]
    except Exception:  # noqa: BLE001
        return []
    return [{"title": t, "type": ty, "pages": p, "total": total} for t, ty, p in rows]
