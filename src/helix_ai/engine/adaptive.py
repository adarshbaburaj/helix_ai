"""Adaptive retrieval on the LLM path (templates and registry intents never get here).

1. Sufficiency check, deterministic first: do the top pages contain the question's product codes / items, the named
   system family, and the attribute asked for (length, VPE, material no., pull-through, languages, rpm, clamping
   length, pre-drilling)? An attribute must appear on a page that also names one of the codes (when codes are named).
   No requirement at all → unclear → one apertus-v1-5-8b call (cached): "do these passages answer the question?".
2. If insufficient: ONE extra round, capped at ROUND_CAP_S: exact product-code search, the German query (catalogue
   language) plus the missing terms, the pages of the top-2 documents (all pages of short documents, ±1 neighbours
   of long ones, reranked), and the registry pages of the named products. Merged with the first round by RRF, then
   the sufficiency check runs again.
3. Still insufficient: a policy fact tells the model to answer only what is documented and to say what is missing.

Everything is logged in trace["sufficiency"].
"""
from __future__ import annotations

import os
import re
import time

from .. import llm
from ..config import settings
from ..index import search as S
from ..index.build import alnum_key
from ..normalize import norm_text
from ..registry import tools as T
from .router import BUILDUP, LENGTH_Q, MATNO_Q, PREDRILL, PULLT

# off by default: dev A/B 03:30 — right outcome 18 -> 17/20, must-not 0 -> 2 (X08: a round-2 page put "lackiert" into
# the answer; X01: the "answer only what is documented" policy made the 70B say nothing is documented)
ENABLED = os.environ.get("HELIX_ADAPTIVE", "0") == "1"
ROUND_CAP_S = 2.0
TOP_CHECK = 5  # pages looked at by the sufficiency check

PU_Q = re.compile(r"(verpackung|vpe|\bve\b|packing|packaging|\bpu\b|stück|pieces|conditionnement|confezion)", re.I)
LANG_Q = re.compile(r"(sprache|language|langue|lingua)", re.I)
# the router's INSTALL also matches 'einsetzen' / 'montage': too broad for "is the attribute on the page"
SPEED_Q = re.compile(r"(drehzahl|rpm|u/min|umdrehung|speed|vitesse|velocità|giri|schrauber|screwdriver|visseuse|avvitatore|"
                     r"setzgerät|setting tool)", re.I)
# attribute asked → evidence vocabulary that shows the attribute is on the page
ATTRS = [
    ("length", LENGTH_Q, re.compile(r"\d\s*mm\b|[×x]\s?\d{2,3}\b", re.I)),
    ("packing unit", PU_Q, re.compile(r"\b(vpe|pu|packing|verpackung|conditionnement|confezione|st\.|pcs|pieces)\b", re.I)),
    ("material number", MATNO_Q, re.compile(r"(?<!\d)\d{7}(?!\d)")),
    ("pull-through value", PULLT, re.compile(r"(pull-?through|durchzug|arrachement|estrazione|design value)", re.I)),
    ("languages", LANG_Q, re.compile(r"(language|sprache|langue|lingua|\b(DE|EN|FR|IT)\b\s*[-–])", re.I)),
    ("speed / tool", SPEED_Q, re.compile(r"(rpm|u/min|min-1|min⁻¹|tours|giri|screwdriver|schrauber|visseuse|avvitatore)", re.I)),
    ("clamping length", BUILDUP, re.compile(r"(clamping|klemml|\bCL\b|serrage|serraggio)", re.I)),
    ("pre-drilling", PREDRILL, re.compile(r"(pre-?drill|vorbohr|pré-?perç|prefor)", re.I)),
]

_SUFF_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answers", "missing"],
                "properties": {"answers": {"type": "boolean"}, "missing": {"type": "string"}}}


def _page_has_code(p: dict, key: str) -> bool:
    return key in alnum_key(p.get("plain") or p.get("text") or "") or key in alnum_key(p.get("doc_title") or "")


def deterministic(question: str, ro, pages: list[dict]) -> dict:
    """{'verdict': sufficient | insufficient | unclear, 'need': [...], 'missing': [...]}"""
    top = pages[:TOP_CHECK]
    need, missing = [], []
    codes = list(dict.fromkeys((ro.ent.get("items") or []) + (ro.ent.get("codes") or [])))
    keys = [alnum_key(c) for c in codes]
    with_code = [p for p in top if any(_page_has_code(p, k) for k in keys)] if keys else top
    for c, k in zip(codes, keys):
        need.append(c)
        if not any(_page_has_code(p, k) for p in top):
            missing.append(c)
    for sysname in ro.ent.get("systems") or []:
        need.append(sysname)
        if not any(sysname.lower() in norm_text((p.get("doc_title") or "") + " " + (p.get("plain") or p.get("text") or ""))
                   for p in top):
            missing.append(sysname)
    for name, q_re, ev_re in ATTRS:
        if q_re.search(question):
            need.append(name)
            if not any(ev_re.search(p.get("plain") or p.get("text") or "") for p in with_code):
                missing.append(name)
    verdict = "unclear" if not need else ("insufficient" if missing else "sufficient")
    return {"verdict": verdict, "need": need, "missing": missing}


def llm_check(question: str, pages: list[dict]) -> dict:
    """One apertus-v1-5-8b call (cached, temperature 0): do these passages answer the question?"""
    ctx = "\n\n".join(f"[{p.get('doc_title')} p.{p.get('page')}]\n{(p.get('plain') or p.get('text') or '')[:700]}"
                      for p in pages[:4])
    try:
        out, _ = llm.chat_json(
            [{"role": "system", "content": "You check retrieval for a product-documentation assistant. Decide whether the "
              "passages contain the information needed to answer the question (an explicit 'not documented' does not "
              "count as answering). Return JSON: answers (true/false) and missing (what information is missing, short, "
              "empty if nothing)."},
             {"role": "user", "content": f"Question: {question}\n\nPassages:\n{ctx}"}],
            _SUFF_SCHEMA, name="sufficiency", model=settings.llm_fast_name, max_tokens=120)
        return {"verdict": "sufficient" if out.get("answers") else "insufficient",
                "missing": [out["missing"]] if out.get("missing") else [], "by": "8B"}
    except Exception as e:  # noqa: BLE001  (gateway down / offline: do not block the answer)
        return {"verdict": "unclear", "missing": [], "by": "8B", "error": repr(e)[:120]}


def check(question: str, ro, pages: list[dict], allow_llm: bool = True) -> dict:
    d = deterministic(question, ro, pages)
    d["by"] = "rules"
    if d["verdict"] == "unclear" and allow_llm:
        r = llm_check(question, pages)
        r["need"] = d["need"]
        return r
    return d


def _rids(refs) -> list[str]:
    return [f"{d}#p{p}" for d, p in refs]


_ROW: dict[str, int] = {}


def dense_rank(queries: list[str], rids: list[str]) -> list[str]:
    """Rank candidate pages by BGE-M3 similarity to the query variants (vectors already in memory, ~50 ms)."""
    d = S._dense()
    if d is None or not rids:
        return []
    model, emb, all_rids = d
    if not _ROW:
        _ROW.update({r: i for i, r in enumerate(all_rids)})
    rows = [(_ROW[r], r) for r in rids if r in _ROW]
    if not rows:
        return []
    qv = S.query_vectors(queries)
    sims = (emb[[i for i, _ in rows]].astype("float32") @ qv.T.astype("float32")).max(axis=1)
    return [r for _, (_, r) in sorted(zip(sims.tolist(), rows), key=lambda x: -x[0]) if _ > 0.45]


def second_round(question: str, lang: str, ro, pages: list[dict], extra_q: list[str], missing: list[str],
                 k: int) -> tuple[list[dict], dict]:
    t0 = time.perf_counter()
    late = lambda: time.perf_counter() - t0 > ROUND_CAP_S  # noqa: E731
    lists: list[list[str]] = [[f"{p['doc_id']}#p{p['page']}" for p in pages]]
    used = []
    codes = list(dict.fromkeys((ro.ent.get("items") or []) + (ro.ent.get("codes") or [])))
    if codes:  # exact product-code search
        lists.append([r for r, _ in S.bm25(" ".join(codes), codes, 20)])
        used.append("code search")
    de = next((q for q in extra_q if q and q != question and re.search(r"\b(der|die|das|und|ich|welche|für)\b", q, re.I)),
              question if lang == "de" else None)
    if de and not late():  # catalogue language + what is missing
        miss = " ".join(m for m in missing if len(m) < 60)
        lists.append([r for r, _ in S.bm25(f"{de} {miss}".strip(), codes, 20)])
        used.append("DE query")
    if not late():  # within the top-2 documents, ranked by dense similarity (the reranker costs 2-4 s here)
        docs = list(dict.fromkeys(p["doc_id"] for p in pages[:4]))[:2]
        refs = []
        for d in docs:
            first = S.fetch([f"{d}#p1"]).get(f"{d}#p1")
            n = (first or {}).get("n_pages") or 0
            if n <= 12:
                refs += [(d, pg) for pg in range(1, n + 1)]
            else:
                for p in pages:
                    if p["doc_id"] == d:
                        refs += [(d, p["page"] - 1), (d, p["page"] + 1)]
        have = set(lists[0])
        cand = [r for r in _rids(dict.fromkeys(refs)) if r not in have]
        ranked = dense_rank([question] + list(extra_q or []), cand)  # same tuple as the first round: vectors cached
        if ranked:
            lists.append(ranked[:10])
            used.append(f"top documents ({len(cand)} pages)")
    if codes and not late():  # registry pages of the named products
        refs = []
        for c in codes:
            vs = T.variants_raw(c)
            if not vs:
                rc = T.resolve(c)["codes"]
                vs = T.variants_raw(rc[0]) if rc else []
            refs += [(v["src_doc"], v["src_page"]) for v in vs[:1]]
        lists.append(_rids(dict.fromkeys(refs)))
        used.append("registry pages")
    fused = S._rrf([[(r, 0.0) for r in lst] for lst in lists])
    order = sorted(fused, key=fused.get, reverse=True)
    refs, seen = [], set()
    for rid in order:
        d, _, pg = rid.partition("#p")
        if pg.isdigit() and (d, int(pg)) not in seen:
            seen.add((d, int(pg)))
            refs.append((d, int(pg)))
    new = S.page_evidence(refs[:k], lang)
    return new, {"sources": used, "t_s": round(time.perf_counter() - t0, 3),
                 "added": [f"{p['doc_title']} p.{p['page']}" for p in new
                           if (p["doc_id"], p["page"]) not in {(q["doc_id"], q["page"]) for q in pages}]}


def run(question: str, lang: str, ro, fb, pages: list[dict], extra_q: list[str], k: int = 8) -> tuple[list[dict], dict]:
    """Returns (pages, info). Adds a policy fact to fb when the evidence stays insufficient."""
    t0 = time.perf_counter()
    first = check(question, ro, pages)
    info = {"first": first, "second_round": False}
    if first["verdict"] == "insufficient":
        new, r2 = second_round(question, lang, ro, pages, extra_q, first.get("missing") or [], k)
        info["second_round"] = True
        info["round2"] = r2
        after = check(question, ro, new, allow_llm=first.get("by") == "8B")
        info["after"] = after
        if after["verdict"] != "insufficient" or len(r2["added"]) > 0:
            pages = new
        if after["verdict"] == "insufficient":
            miss = ", ".join(after.get("missing") or first.get("missing") or []) or "part of the requested information"
            fb.add(f"Retrieval check: the documents found may not contain {miss}. Answer only what the evidence "
                   "documents and state explicitly what is not documented; do not guess or estimate.", kind="policy")
            info["told_model"] = True
    for n, p in enumerate(pages, start=1):
        p["id"] = f"e{n}"
    info["t_s"] = round(time.perf_counter() - t0, 3)
    return pages, info
