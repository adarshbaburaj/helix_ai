"""Hybrid retrieval (SPEC §6.4): BM25 (FTS5) ∪ BGE-M3 dense → RRF → bge-reranker-v2-m3 → priors → top-k pages.

search(query, lang, codes) returns evidence items with ids e1..ek and SFS-format citation strings.
Dense and reranker models are optional at runtime: if they are not available, BM25 + priors still work.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
from functools import lru_cache

import numpy as np

from ..config import settings
from ..ingest.doctype import citation_string
from ..normalize import norm_text
from .build import DENSE_MODEL, alnum_key, device

RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
_lock = threading.Lock()
_local = threading.local()

STOP = set("""der die das und ist nicht mit für von den dem ein eine einer zu auf werden wird bei auch oder welche welcher welches
gibt es muss kann ich wir sie im aus wie was wo sind bitte mir uns the and is not with for of to a an in on are be can which what
how does do i we it this that there le la les et est pas avec pour de des du un une en sur sont peut quel quelle quels comment je
il lo gli e è non con per di del della una su può quale quali come sfs""".split())


def db() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = sqlite3.connect(f"file:{settings.index_dir / 'pages.sqlite'}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        _local.con = con
    return con


_load_lock = threading.RLock()  # lru_cache alone lets concurrent first calls load the model several times


def _once(fn):
    cached = lru_cache(maxsize=1)(fn)

    def wrapper():
        with _load_lock:
            return cached()
    wrapper.cache_clear = cached.cache_clear
    return wrapper


@_once
def _dense():
    p = settings.index_dir / "dense.npy"
    if not p.exists():
        return None
    try:
        from sentence_transformers import SentenceTransformer
        emb = np.load(p).astype(np.float32)
        rids = json.loads((settings.index_dir / "dense_rids.json").read_text())
        model = SentenceTransformer(DENSE_MODEL, device=device())
        model.max_seq_length = 512
        return model, emb, rids
    except Exception as e:  # noqa: BLE001
        print(f"[search] dense disabled: {e!r}")
        return None


@_once
def _reranker():
    try:
        from sentence_transformers import CrossEncoder
        return CrossEncoder(RERANK_MODEL, device=device(), max_length=512)
    except Exception as e:  # noqa: BLE001
        print(f"[search] reranker disabled: {e!r}")
        return None


def warmup() -> None:
    with _lock:
        _dense()
        _reranker()


GLOSSARY = {  # DE/FR/IT field vocabulary → EN document vocabulary (most source documents are English)
    "tülle": "sleeve", "tüllen": "sleeve", "tüllensystem": "sleeve system", "douille": "sleeve", "tassello": "sleeve",
    "schraube": "fastener screw", "schrauben": "fastener screw", "befestiger": "fastener", "vis": "fastener screw",
    "vite": "fastener screw", "viti": "fastener", "dübel": "anchor", "lastverteilteller": "stress plate", "teller": "plate",
    "plaquette": "stress plate", "rondella": "plate", "holz": "timber", "bois": "timber", "legno": "timber",
    "beton": "concrete", "béton": "concrete", "calcestruzzo": "concrete", "stahl": "steel", "acier": "steel",
    "acciaio": "steel", "porenbeton": "aerated concrete", "vorbohren": "pre-drilling pre-drill", "vorbohrung": "pre-drilling",
    "deckplatte": "cover board", "dachplatte": "roof board", "bitumenbahn": "bitumen membrane", "bitumenbahnen": "bitumen torched",
    "flamme": "flame torched torch", "verschweissen": "torched welding", "schweissen": "welding", "abdichtungsbahn": "membrane",
    "dachbahn": "membrane", "bahn": "membrane", "dämmung": "insulation", "dämmplatte": "insulation board",
    "lackiert": "coated painted colour", "lackierte": "coated painted colour", "farbig": "colour coated", "magnet": "magnet",
    "magnetset": "magnet set", "drehzahl": "rpm speed", "gerät": "tool screwdriver", "schlagschrauber": "impact tool",
    "akkuschrauber": "battery screwdriver", "klemmlänge": "clamping length", "aufbau": "build-up clamping length",
    "zulassung": "approval eta", "leistungserklärung": "declaration of performance", "sprachen": "languages",
    "langues": "languages", "lingue": "languages", "garantie": "warranty", "gewährleistung": "warranty",
    "korrosion": "corrosion", "harte": "rigid", "hart": "rigid", "untergrund": "substrate", "untergründen": "substrate",
    "support": "substrate", "supporto": "substrate", "arrachement": "pull-through", "estrazione": "pull-out",
    "membrane": "membrane", "épaisseur": "thickness", "spessore": "thickness", "mindestabstand": "minimum distance",
    "abstand": "distance", "spitze": "tip", "tüllenspitze": "sleeve tip", "werkzeug": "tool", "outil": "tool",
}


def expand(query: str) -> str:
    toks = re.findall(r"[a-zäöüàâçéèêëîïôûùüß]+", norm_text(query))
    extra = [GLOSSARY[t] for t in toks if t in GLOSSARY]
    for t in toks:  # German compounds: tüllenlänge → tülle …
        for k, v in GLOSSARY.items():
            if len(k) >= 5 and t != k and t.startswith(k):
                extra.append(v)
    return " ".join(dict.fromkeys(extra))


def _fts_query(query: str, codes: list[str]) -> str:
    q2 = query + " " + expand(query)
    toks = [t for t in re.findall(r"[a-z0-9äöüàâçéèêëîïôûùüß]+", norm_text(q2)) if t not in STOP and len(t) > 1]
    parts = [f'"{t}"' for t in dict.fromkeys(toks)]
    parts += [f'codes:"{alnum_key(c)}"' for c in codes]
    return " OR ".join(parts) if parts else '""'


def bm25(query: str, codes: list[str], k: int = 40) -> list[tuple[str, float]]:
    fq = _fts_query(query, codes)
    try:
        rows = db().execute(
            "SELECT rid, bm25(pages_fts, 0.0, 2.0, 1.0, 6.0) AS s FROM pages_fts WHERE pages_fts MATCH ? ORDER BY s LIMIT ?",
            (fq, k)).fetchall()
    except sqlite3.OperationalError:
        return []
    return [(r["rid"], -r["s"]) for r in rows]


_QV: dict[tuple, np.ndarray] = {}


def query_vectors(queries: list[str]) -> np.ndarray:
    """BGE-M3 query vectors, memoised (adaptive retrieval reuses the first round's vectors instead of encoding again)."""
    key = tuple(queries)
    if key not in _QV:
        model = _dense()[0]
        with _lock:
            _QV[key] = model.encode(queries, normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
        if len(_QV) > 256:
            _QV.pop(next(iter(_QV)))
    return _QV[key]


def dense(queries: list[str], k: int = 40) -> list[tuple[str, float]]:
    d = _dense()
    if d is None:
        return []
    model, emb, rids = d
    qv = query_vectors(queries)
    sims = (emb @ qv.T).max(axis=1)
    top = np.argsort(-sims)[:k]
    return [(rids[i], float(sims[i])) for i in top]


def _rrf(lists: list[list[tuple[str, float]]], k: int = 60) -> dict[str, float]:
    out: dict[str, float] = {}
    for lst in lists:
        for rank, (rid, _) in enumerate(lst):
            out[rid] = out.get(rid, 0.0) + 1.0 / (k + rank + 1)
    return out


SEC = "#s"  # catalogue section record ids (index/build.py build_sections)


def fetch(rids: list[str]) -> dict[str, dict]:
    """Page records by rid. A section rid returns its page record plus the section's title and text (_sec_*)."""
    if not rids:
        return {}
    page_ids = [r for r in rids if SEC not in r]
    sec_ids = [r for r in rids if SEC in r]
    secs: dict[str, dict] = {}
    if sec_ids:
        try:
            qm = ",".join("?" * len(sec_ids))
            secs = {r["rid"]: dict(r) for r in db().execute(f"SELECT * FROM sections WHERE rid IN ({qm})", sec_ids)}
        except sqlite3.OperationalError:
            secs = {}
    want = list(dict.fromkeys(page_ids + [s["page_rid"] for s in secs.values()]))
    qm = ",".join("?" * len(want))
    pages = {r["rid"]: dict(r) for r in db().execute(f"SELECT * FROM pages WHERE rid IN ({qm})", want).fetchall()} \
        if want else {}
    out = {r: pages[r] for r in page_ids if r in pages}
    for rid, sec in secs.items():
        if sec["page_rid"] in pages:
            out[rid] = {**pages[sec["page_rid"]], "_sec_title": sec["title"], "_sec_text": sec["text"]}
    return out


def get_page(doc_id: str, page: int) -> dict | None:
    r = db().execute("SELECT * FROM pages WHERE doc_id=? AND page=?", (doc_id, page)).fetchone()
    return dict(r) if r else None


def best_section(rec: dict, quote: str | None = None) -> str | None:
    secs = json.loads(rec.get("sections") or "[]")
    if not secs:
        return rec.get("section")
    if quote:
        pos = rec["text"].find(quote)
        if pos < 0:
            pos = norm_text(rec["text"]).find(norm_text(quote))
        if pos >= 0:
            cur = None
            for s in secs:
                if s["offset"] <= pos:
                    cur = s["title"]
            return cur or secs[0]["title"]
    return secs[0]["title"]


def make_citation(rec: dict, ui_lang: str = "en", quote: str | None = None) -> dict:
    section = best_section(rec, quote)
    if rec["doc_type"] in ("pullthrough_xlsx", "excel"):
        loc_page = None
        cit = f"{rec['doc_title']}, sheet '{rec.get('section') or ''}'"
    elif rec["doc_type"] in ("video_transcript",):
        loc_page = None
        cit = f"{rec['doc_title']}, {rec.get('locator') or ''}"
    elif rec["doc_type"] in ("ppt",):
        loc_page = rec["page"]
        cit = f"{rec['doc_title']}, slide {rec['page']}"
    else:
        loc_page = rec["page"]
        lang_tag = rec["lang"] if rec["doc_type"] in ("product_sheet", "overview", "tools_sheet") else None
        cit = citation_string(rec["doc_title"], lang_tag, rec.get("version"), loc_page,
                              section if rec["doc_type"] in ("product_sheet", "tools_sheet") else None, ui_lang,
                              date=rec.get("date"))
    return {"doc_id": rec["doc_id"], "doc_title": rec["doc_title"], "doc_type": rec["doc_type"], "page": rec["page"],
            "section": section, "citation": cit, "rel_path": rec["rel_path"], "lang": rec["lang"]}


def page_evidence(refs: list[tuple[str, int]], lang: str = "en", start: int = 1) -> list[dict]:
    """Evidence items for specific (doc_id, page) pairs, e.g. the pages behind registry facts."""
    items, seen = [], set()
    for doc_id, page in refs:
        if (doc_id, page) in seen or not doc_id or not page:
            continue
        seen.add((doc_id, page))
        r = get_page(doc_id, page)
        if not r:
            continue
        c = make_citation(r, lang)
        items.append({"id": f"e{start + len(items)}", "score": 1.0, "kind": "page", **c,
                      "text": r["layout"] if r["doc_type"] in ("product_sheet", "overview", "predrill", "tools_sheet", "catalogue")
                      else r["text"], "plain": r["text"]})
    return items


TITLE_CODE_TYPES = ("dop", "product_sheet", "tools_sheet")
# "what is / difference / which products for" questions: the catalogue's system descriptions and selection tables are a
# primary source, so catalogue pages lose their 0.9 doc-type prior (equal footing with product sheets)
CATALOGUE_Q = re.compile(
    r"\b(was ist|was sind|unterschied|welche[nrs]? .{0,40}(für|bei|auf)|wof(ü|u)r|what is|what are|difference|"
    r"which .{0,40}(for|on|to)|qu'est-ce|différence|quel(le)?s? .{0,40}(pour|sur)|cos'è|che cos|differenza|"
    r"qual[ei]? .{0,40}(per|su))", re.I)


def search(query: str, lang: str = "en", codes: list[str] | None = None, extra_queries: list[str] | None = None,
           k: int = 8, prefer_types: dict[str, float] | None = None, rerank_top: int = 24,
           open_question: bool = False) -> dict:
    """open_question: catalogue-friendly mode (catalogue prior on 'what is / which ... for' questions, up to 3
    catalogue pages). Off for registry intents and comparisons: there it changed good evidence (dev X02/X03/X09)."""
    t0 = time.perf_counter()
    codes = codes or []
    lists = [bm25(query, codes)]
    for eq in extra_queries or []:
        lists.append(bm25(eq, codes))
    dq = [query] + list(extra_queries or [])
    dl = dense(dq)
    if dl:
        lists.append(dl)
    fused = _rrf(lists)
    cand_ids = sorted(fused, key=fused.get, reverse=True)[:max(rerank_top, k * 2)]
    recs = fetch(cand_ids)
    t_ret = time.perf_counter() - t0

    # rerank
    rr = _reranker()
    scores: dict[str, float] = {}
    if rr is not None and recs:
        ids = [i for i in cand_ids if i in recs]
        pairs = [(query, f"{recs[i]['doc_title']} p.{recs[i]['page']}\n{(recs[i].get('_sec_text') or recs[i]['text'])[:1800]}")
                 for i in ids]
        with _lock:
            raw = rr.predict(pairs, batch_size=16, show_progress_bar=False)
        for i, s in zip(ids, raw):
            scores[i] = 1.0 / (1.0 + math.exp(-float(s)))
    else:
        mx = max(fused.values()) if fused else 1.0
        scores = {i: fused[i] / mx for i in cand_ids}

    if open_question and prefer_types is None and CATALOGUE_Q.search(" ".join([query] + list(extra_queries or []))):
        prefer_types = {"catalogue": 1.0 / 0.9}
    code_keys = {alnum_key(c) for c in codes}
    final = []
    for rid, s in scores.items():
        r = recs.get(rid)
        if not r:
            continue
        prior = r["prior"] or 0.5
        if prefer_types and r["doc_type"] in prefer_types:
            prior *= prefer_types[r["doc_type"]]
        boost = 1.0
        pc = {alnum_key(c) for c in json.loads(r["product_codes"] or "[]")}
        # an index / ToC page (e.g. a DoP's language list) names no code itself: it inherits its document's code
        if code_keys and not pc and r["doc_type"] in TITLE_CODE_TYPES:
            tk = alnum_key((r["doc_title"] or "").split(" ")[0])
            pc = {k for k in code_keys if k == tk}
        if code_keys and pc & code_keys:
            boost *= 1.5
        if r["doc_type"] == "product_sheet" and code_keys and not (pc & code_keys) and r["doc_title"]:
            boost *= 0.8
        if r.get("superseded"):
            boost *= 0.3
        if r["doc_type"] == "fr_info" and r.get("year"):
            boost *= 1.0 + 0.03 * max(0, r["year"] - 2015)  # newer circulars win ties
        final.append((s * prior * boost, rid))
    final.sort(reverse=True)

    # collapse: max 2 pages per document, one language per DoP / near-duplicate cluster
    # catalogues are long multi-system documents: up to 3 pages; a page found via several section records counts once
    out, per_doc, seen_cluster, seen_page = [], {}, set(), set()
    for sc, rid in final:
        r = recs[rid]
        if (r["doc_id"], r["page"]) in seen_page:
            continue
        if per_doc.get(r["doc_title"], 0) >= (3 if open_question and r["doc_type"] == "catalogue" else 2):
            continue
        cl = r.get("near_dup_cluster")
        if cl is not None and r["doc_type"] in ("warranty", "fm_coc") and cl in seen_cluster:
            continue
        if cl is not None:
            seen_cluster.add(cl)
        per_doc[r["doc_title"]] = per_doc.get(r["doc_title"], 0) + 1
        seen_page.add((r["doc_id"], r["page"]))
        out.append((sc, r))
        if len(out) >= k:
            break
    items = []
    for n, (sc, r) in enumerate(out, start=1):
        c = make_citation(r, lang)
        items.append({"id": f"e{n}", "score": round(sc, 4), "kind": "page", **c,
                      "text": r["layout"] if r["doc_type"] in ("product_sheet", "overview", "predrill", "tools_sheet", "catalogue")
                      else r["text"], "plain": r["text"]})
    return {"items": items, "t_retrieve": t_ret, "t_rerank": time.perf_counter() - t0 - t_ret,
            "top_score": out[0][0] if out else 0.0}
