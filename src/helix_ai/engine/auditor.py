"""Knowledge auditor: places where the source documents disagree or use different conventions.

Every finding carries its provenance (document + page per value) and is labelled for review. Nothing is resolved
automatically: the answering pipeline keeps citing what it cites, the auditor only shows the evidence side by side.

Finding kinds
- numbering:  the catalogue Art.-Nr. differs from the product-sheet Mat.-Nr. of the same item
              → "different numbering convention, needs review"
- number_collision: one number is assigned to different items in different documents (e.g. IT catalogue RP48 rows
              carry the RP50 numbers 1814915 / 1814916) → "possible conflict, needs review"
- packing_unit: the catalogue row and the product sheet give different packing units → "possible conflict"
- fr_info_change: an FR Info announces a pruning / replacement / renaming / new version of a product that current
              (2025) documents still list → "possibly superseded information, needs review"
"""
from __future__ import annotations

import re
from functools import lru_cache

from ..index import search as S
from ..registry import tools as T

LABEL_CONFLICT = "possible conflict, needs review"
LABEL_CONVENTION = "different numbering convention, needs review"
LABEL_SUPERSEDED = "possibly superseded information, needs review"

CHANGE_RE = re.compile(r"\b(pruning|phase out|replacement|renaming|new code|new generation|new name|updated?|"
                       r"new [\w-]+ (?:sleeve )?version)\b", re.I)
TITLE_CODE_RE = re.compile(r"\b([A-Z]{1,5}\d?(?:-[A-Z0-9]+)*-\d+(?:,\d+)?|[A-Z]{1,3}\d{2}(?:x\d+)?|SOL-F|SPIKE twister)\b")


def _src(doc_id: str | None, page, label: str, value) -> dict:
    title = None
    if doc_id:
        d = T.q("SELECT doc_title FROM doc WHERE doc_id=?", doc_id)
        title = d[0]["doc_title"] if d else None
    return {"label": label, "value": value, "doc_id": doc_id, "doc_title": title, "page": page}


def _catalogue_pu(row_text: str, number: str, lang: str | None) -> int | None:
    """Packing unit in a catalogue row. Column order per catalogue: DE / IT 'item L TL PU Art.-Nr.'
    ('BS-4,8×60 60 55 500 1746728'), FR 'item PU L TL Art.-Nr.' ('BS-4,8X50 1000 50 45 1746712')."""
    toks = (row_text or "").split()
    if number not in toks or len(toks) < 3:
        return None
    i = 1 if lang == "fr" else toks.index(number) - 1
    if i < 1 or i >= len(toks) or toks[i] == number:
        return None
    t = toks[i].replace(".", "").replace("'", "")
    return int(t) if t.isdigit() and 10 <= int(t) <= 100000 else None


def numbering() -> list[dict]:
    rows = T.q("SELECT m.item, m.code, m.number, m.catalogue, m.src_doc AS c_doc, m.src_page AS c_page, v.mat_no, "
               "v.src_doc AS s_doc, v.src_page AS s_page FROM matno m JOIN variant v ON v.item = m.item "
               "WHERE m.kind = 'catalogue_artno' AND v.mat_no IS NOT NULL AND m.number != v.mat_no ORDER BY m.code, m.item")
    out = []
    for r in rows:
        out.append({"kind": "numbering", "label": LABEL_CONVENTION, "item": r["item"], "code": r["code"],
                    "summary": f"{r['item']}: Mat.-Nr. {r['mat_no']} (product sheet) vs Art.-Nr. {r['number']} ({r['catalogue']})",
                    "evidence": [_src(r["s_doc"], r["s_page"], "product sheet Mat.-Nr.", r["mat_no"]),
                                 _src(r["c_doc"], r["c_page"], f"{r['catalogue']} Art.-Nr.", r["number"])]})
    return out


def collisions() -> list[dict]:
    rows = T.q("SELECT number, item, kind, catalogue, src_doc, src_page FROM matno WHERE number IN "
               "(SELECT number FROM matno GROUP BY number HAVING COUNT(DISTINCT item) > 1) ORDER BY number, item")
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["number"], []).append(r)
    out = []
    for n, rs in by.items():
        items = sorted({r["item"] for r in rs})
        out.append({"kind": "number_collision", "label": LABEL_CONFLICT, "item": " / ".join(items), "code": None,
                    "summary": f"{n} is assigned to {' and '.join(items)} in different documents",
                    "evidence": [_src(r["src_doc"], r["src_page"],
                                      f"{r['catalogue'] or 'product sheet'} ({r['kind'].replace('_', ' ')})", f"{n} = {r['item']}")
                                 for r in rs]})
    return out


def packing_units() -> list[dict]:
    rows = T.q("SELECT m.item, m.code, m.number, m.catalogue, m.lang, m.row_text, m.src_doc AS c_doc, m.src_page AS c_page, "
               "v.packing_unit, v.row_text AS s_row, v.src_doc AS s_doc, v.src_page AS s_page FROM matno m JOIN variant v ON v.item = m.item "
               "WHERE m.kind = 'catalogue_artno' AND v.packing_unit IS NOT NULL")
    out = []
    for r in rows:
        cpu = _catalogue_pu(r["row_text"], r["number"], (r["lang"] or "").lower())
        if cpu is None or cpu == r["packing_unit"]:
            continue
        # product sheets merge the PU cell over several rows (the registry fills it down): compare only rows that
        # print the packing unit themselves
        sheet_tokens = {t.replace(".", "").replace("'", "") for t in (r["s_row"] or "").split()}
        if str(r["packing_unit"]) not in sheet_tokens:
            continue
        out.append({"kind": "packing_unit", "label": LABEL_CONFLICT, "item": r["item"], "code": r["code"],
                    "summary": f"{r['item']}: packing unit {r['packing_unit']} (product sheet) vs {cpu} ({r['catalogue']})",
                    "evidence": [_src(r["s_doc"], r["s_page"], "product sheet packing unit", r["packing_unit"]),
                                 _src(r["c_doc"], r["c_page"], f"{r['catalogue']} packing unit", cpu)]})
    return out


RETIRE_RE = [  # (title pattern, which code group is retired)
    re.compile(r"(?:product )?pruning\s+(?P<old>.+)", re.I),
    re.compile(r"phase out of\s+(?P<old>.+)", re.I),
    re.compile(r"replacement\s+(?P<old>\S+)\s+with", re.I),
    re.compile(r"renaming\s+(?P<old>\S+)\s+into", re.I),
]
STOP = {"fr", "info", "new", "update", "updated", "version", "the", "and", "for", "of", "with", "in", "on", "a", "to"}


def _title_words(t: str) -> set[str]:
    t = t.replace("_", " ")
    t = re.sub(r"\d{4}[_-]\d{2}[_-]\d{2}|\b20\d\d\b|[_-]?\d{3}\b", " ", t)
    return {w for w in re.findall(r"[a-z][a-z0-9-]{2,}", t.lower()) if w not in STOP and not w.startswith("fr-")}


def fr_info_changes(max_hits: int = 3) -> list[dict]:
    """(a) a retired product (pruning / phase out / replaced / renamed) that current 2025 documents still list;
    (b) an older FR Info on the same topic as a newer FR Info that announces an update."""
    docs = T.q("SELECT doc_id, doc_title FROM doc WHERE doc_type = 'fr_info' ORDER BY doc_title")
    uniq: dict[str, dict] = {}
    for d in docs:
        uniq.setdefault(d["doc_title"], d)
    cur_ids = [r["doc_id"] for r in S.db().execute(
        "SELECT DISTINCT doc_id FROM pages WHERE (doc_type = 'catalogue' AND doc_title LIKE '%2025%') "
        "OR doc_type IN ('product_sheet', 'overview')").fetchall()]
    qm = ",".join("?" * len(cur_ids))
    out = []
    for t, d in uniq.items():
        for rx in RETIRE_RE:
            m = rx.search(t)
            if not m:
                continue
            for code in dict.fromkeys(TITLE_CODE_RE.findall(m.group("old"))):
                needle = code.replace("x", "×") if re.match(r"[A-Z]{1,3}\d{2}x\d+", code) else code
                hits = S.db().execute(f"SELECT doc_id, doc_title, page FROM pages WHERE doc_id IN ({qm}) AND "
                                      f"(text LIKE ? OR text LIKE ?) ORDER BY doc_title, page LIMIT ?",
                                      [*cur_ids, f"%{needle}%", f"%{code}%", max_hits]).fetchall()
                if hits:
                    out.append({"kind": "fr_info_change", "label": LABEL_SUPERSEDED, "item": code, "code": code,
                                "summary": f"'{t}' retires {code}, but current documents still list {code}",
                                "evidence": [_src(d["doc_id"], 1, "FR Info (change notice)", t)] +
                                            [_src(h["doc_id"], h["page"], "still listed in", code) for h in hits]})
            break
    # older circular superseded by a newer one on the same topic
    yr = lambda t: int(m.group(1)) if (m := re.search(r"(20\d\d)", t)) else None  # noqa: E731
    items = [(t, d, yr(t), _title_words(t)) for t, d in uniq.items() if yr(t)]
    for t_new, d_new, y_new, w_new in items:
        if not re.search(r"\bupdated?\b|new generation|new .* version|revised", t_new.replace("_", " "), re.I):
            continue
        for t_old, d_old, y_old, w_old in items:
            if y_old >= y_new or t_old == t_new:
                continue
            common = w_new & w_old
            if common and (len(common) >= 2 or len(w_old) == 1) and len(common) / len(w_old) >= 0.5:
                out.append({"kind": "fr_info_change", "label": LABEL_SUPERSEDED, "item": ", ".join(sorted(common)), "code": None,
                            "summary": f"'{t_old}' ({y_old}) may be superseded by '{t_new}' ({y_new}) on the same topic",
                            "evidence": [_src(d_old["doc_id"], 1, f"older FR Info ({y_old})", t_old),
                                         _src(d_new["doc_id"], 1, f"newer FR Info ({y_new})", t_new)]})
    return out


@lru_cache(maxsize=1)
def findings() -> dict:
    groups = {"number_collision": collisions(), "packing_unit": packing_units(), "fr_info_change": fr_info_changes(),
              "numbering": numbering()}
    allf = [f for g in groups.values() for f in g]
    for i, f in enumerate(allf, 1):
        f["id"] = f"A{i:03d}"
        f["resolution"] = "not resolved (review by SFS)"
    return {"findings": allf, "counts": {k: len(v) for k, v in groups.items()},
            "note": "Findings are shown side by side with their sources. Nothing is resolved automatically; "
                    "the assistant keeps citing the documents as they are."}
