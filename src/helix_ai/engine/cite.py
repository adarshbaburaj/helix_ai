"""Deterministic citation assignment.

The cited document and page come from where the answer's supporting values were actually found in the evidence,
not from the evidence id the model chose (dev FS-X05: the model's pick and the reviewer's page differed).

Strong values (each one places a citation): product codes, material numbers, verified claim quotes.
Weak values (only break ties): other numbers in the answer.
For each strong value, among the candidate pages that contain it:
  1. product sheet / tools sheet > overview > catalogue > other. A product sheet counts as a product sheet only for
     its own product codes (a sheet that merely lists a code under "products to combine with" ranks as other).
  2. then the page with the most matches of all answer values,
  3. then non-index pages before index / ToC pages (these are never excluded: a DoP language list or a catalogue
     index is still cited when it is the only page holding the value),
  4. then evidence order.
"""
from __future__ import annotations

import json
import re

from ..index import search as S
from ..index.build import alnum_key
from ..normalize import matnos_in, norm_text, numbers_in
from .verify import CODE_RE, TRIVIAL

TYPE_RANK = {"product_sheet": 0, "tools_sheet": 0, "overview": 1, "catalogue": 2}
_INDEX_LINE = re.compile(r"(\.{4,}|…{2,})\s*\d{1,3}\s*$")  # "DE - Leistungserklärung......4"


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", norm_text(s or "")).strip()


def is_index_page(text: str) -> bool:
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if len(lines) < 4:
        return False
    hits = sum(1 for l in lines if _INDEX_LINE.search(l))
    return hits / len(lines) > 0.45


def answer_values(answer: str, claims: list[dict], question: str = "") -> tuple[list[tuple[str, str]], set[str]]:
    """[(kind, value)] strong values in answer order, and the set of weak numbers. Codes, material numbers and
    numbers the question already names carry no information about where the answer came from: they don't count."""
    strong: list[tuple[str, str]] = []
    for m in CODE_RE.finditer(answer or ""):
        strong.append(("code", m.group(0)))
    for m in sorted(matnos_in(answer or ""), key=lambda x: (answer or "").find(x)):
        strong.append(("matno", m))
    for c in claims or []:
        q = (c.get("quote") or "").strip()
        if len(q) >= 12:
            strong.append(("quote", q))
    seen, out = set(), []
    for k, v in strong:
        key = (k, _ws(v))
        if key not in seen:
            seen.add(key)
            out.append((k, v))
    qn = _ws(question)
    out = [(k, v) for k, v in out if k == "quote" or (_ws(v) not in qn and _ws(v.replace("×", "x")) not in qn)]
    mats = {m for k, m in out if k == "matno"}
    weak = {n for n in numbers_in(answer or "") if n not in TRIVIAL and n not in mats} - numbers_in(question or "")
    return out, weak


def _candidates(facts: list[dict], pages: list[dict]) -> list[dict]:
    refs: list[tuple[str, int]] = []
    for p in pages:
        refs.append((p["doc_id"], p["page"]))
    for f in facts:
        if f.get("doc_id") and f.get("page"):
            refs.append((f["doc_id"], f["page"]))
        if f.get("num_doc") and f.get("num_page"):
            refs.append((f["num_doc"], f["num_page"]))
    out, seen = [], set()
    for order, (d, pg) in enumerate(refs):
        if (d, pg) in seen:
            continue
        seen.add((d, pg))
        rec = S.get_page(d, pg)
        if not rec:
            continue
        txt = (rec.get("text") or "") + "\n" + (rec.get("layout") or "")
        codes = {alnum_key(c) for c in json.loads(rec.get("product_codes") or "[]")}
        out.append({"rec": rec, "norm": _ws(txt), "nums": numbers_in(txt), "codes": codes, "order": order,
                    "index": is_index_page(rec.get("text") or "")})
    return out


def _contains(c: dict, kind: str, value: str) -> bool:
    v = _ws(value)
    if v in c["norm"] or _ws(value.replace("×", "x")) in c["norm"] or _ws(value.replace("x", "×")) in c["norm"]:
        return True
    return kind == "code" and alnum_key(value) in c["codes"]


def _rank(c: dict, kind: str, value: str, n_match: int) -> tuple:
    t = c["rec"]["doc_type"]
    r = TYPE_RANK.get(t, 3)
    if t in ("product_sheet", "tools_sheet") and kind == "code":
        r = 0 if alnum_key(value) in c["codes"] else 3
    return (r, -n_match, c["index"], c["order"])


def assign(answer: str, claims: list[dict], facts: list[dict], pages: list[dict], lang: str,
           max_n: int = 4, question: str = "") -> list[dict]:
    """Citations for an answer, or [] when no strong value is found in any evidence page (caller falls back)."""
    strong, weak = answer_values(answer, claims, question)
    if not strong:
        return []
    cands = _candidates(facts, pages)
    if not cands:
        return []
    found = {id(c): [(k, v) for k, v in strong if _contains(c, k, v)] for c in cands}
    n_match = {id(c): len(found[id(c)]) + len(weak & c["nums"]) for c in cands}
    chosen: dict[tuple, dict] = {}
    for k, v in strong:
        have = [c for c in cands if (k, v) in found[id(c)]]
        if not have:
            continue
        best = min(have, key=lambda c: _rank(c, k, v, n_match[id(c)]))
        key = (best["rec"]["doc_id"], best["rec"]["page"])
        slot = chosen.setdefault(key, {"c": best, "values": [], "first": len(chosen)})
        slot["values"].append(v)
    # keep the pages that carry the most values when there are more than max_n
    keep = sorted(chosen.values(), key=lambda s: (-len(s["values"]), s["first"]))[:max_n]
    keep.sort(key=lambda s: s["first"])
    out = []
    for s in keep:
        rec = s["c"]["rec"]
        quote = next((v for v in s["values"] if len(v) >= 12), None)
        cit = S.make_citation(rec, lang, quote)
        out.append({**cit, "quote": quote, "supports": s["values"], "assigned": "deterministic"})
    return out
