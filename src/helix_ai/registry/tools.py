"""System 0: deterministic registry tools (SPEC §5.3). Every tool returns {"data": ..., "citations": [...]}.

A citation is {"doc_id", "page", "quote"} — quote is the literal source text the value came from.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from functools import lru_cache

from rapidfuzz import fuzz, process

from ..config import settings
from ..normalize import code_key, matnos_in, nfkc, norm_text

_local = threading.local()


def db() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = sqlite3.connect(f"file:{settings.registry_path}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        _local.con = con
    return con


def q(sql: str, *args) -> list[dict]:
    return [dict(r) for r in db().execute(sql, args).fetchall()]


def cite(doc_id: str, page: int, quote: str | None = None) -> dict:
    return {"doc_id": doc_id, "page": int(page) if page is not None else None, "quote": quote}


@lru_cache(maxsize=1)
def _alias_map() -> dict[str, tuple[str, str]]:
    return {r["alias_key"]: (r["target"], r["kind"]) for r in q("SELECT * FROM alias")}


@lru_cache(maxsize=1)
def product_codes() -> list[str]:
    return [r["code"] for r in q("SELECT code FROM product")] + \
        sorted({r["fastener"] for r in q("SELECT DISTINCT fastener FROM system_matrix")} - {r["code"] for r in q("SELECT code FROM product")})


# ------------------------------------------------------------------ entity resolution

SUBSTRATE_WORDS = {
    "timber": ["holz", "wood", "timber", "bois", "legno", "holzschalung", "osb", "sperrholz", "plywood"],
    "concrete": ["beton", "concrete", "béton", "calcestruzzo", "stahlbeton", "konstruktionsbeton", "structural concrete"],
    "aerated_concrete": ["porenbeton", "gasbeton", "aerated concrete", "béton cellulaire", "calcestruzzo cellulare", "ytong"],
    "steel": ["stahl", "steel", "acier", "acciaio", "trapezblech", "stahltrapez", "trapezoidal", "tôle", "lamiera"],
}
MEMBRANES = ["PVC", "TPO", "FPO", "EPDM", "bitumen", "Bitumen", "bitume"]
SYSTEMS = ["isofast", "isotak", "isoweld"]


def _item_base(k: str) -> str | None:
    """'bs-6,1×330' → 'BS-6,1'; suffix naming 'tpa50×250n' → 'TPA50n'. None if the prefix is not a product code."""
    m = re.fullmatch(r"(.+?)×(\d+)([a-z]?)", k)
    if not m:
        return None
    am = _alias_map()
    for cand in (code_key(m.group(1)), code_key(m.group(1) + m.group(3)) if m.group(3) else None):
        if cand and cand in am and am[cand][1] == "code":
            return am[cand][0]
    return None


def _tokens(question: str) -> list[str]:
    t = nfkc(question)
    t = re.sub(r"(?<=\d)\s*[xX\*×]\s*(?=\d)", "×", t)
    return [x.strip(".,;:!?()[]\"'«»") for x in t.split()]


def resolve(question: str) -> dict:
    """Find product codes, items, requested-but-missing items, material numbers, substrate, membrane, thickness."""
    am = _alias_map()
    toks = _tokens(question)
    codes, items, missing, seen = [], [], [], set()
    n = len(toks)
    i = 0
    while i < n:
        hit = None
        for span in (3, 2, 1):
            if i + span > n:
                continue
            cand = " ".join(toks[i:i + span])
            k = code_key(cand)
            if k in am:
                hit = (span, cand, am[k])
                break
            base = _item_base(k)
            if base:
                hit = (span, cand, ("__missing__", base, re.fullmatch(r"(.+?)×(\d+)([a-z]?)", k).group(2)))
                break
        if hit:
            span, cand, tgt = hit
            if tgt[0] == "__missing__":
                base = tgt[1]
                # item may exist under the sleeve naming 'FI-R-20×70n'
                alt = [v for v in variants_raw(base) if v["length_mm"] == float(tgt[2])]
                if alt:
                    items.append(alt[0]["item"])
                else:
                    missing.append({"code": base, "length_mm": float(tgt[2]), "asked": cand})
                codes.append(base)
            elif tgt[1] == "item":
                items.append(tgt[0])
                codes.append(q("SELECT code FROM variant WHERE item=?", tgt[0])[0]["code"])
            else:
                codes.append(tgt[0])
            i += span
            continue
        tok = toks[i]
        # bare family prefixes like 'TIA', 'DT' → unique product
        if re.fullmatch(r"[A-Z]{2,5}\d?", tok):
            pref = [c for c in product_codes() if code_key(c).startswith(code_key(tok)) and
                    re.match(re.escape(tok) + r"(?:-|$|\d)", c)]
            if len(pref) == 1:
                codes.append(pref[0])
        i += 1
    matnos = [m for m in matnos_in(question) if known_number(m)]
    unknown_matnos = [m for m in matnos_in(question) if m not in matnos and len(m) >= 6]
    low = " " + norm_text(question) + " "
    substrate = next((s for s, words in SUBSTRATE_WORDS.items() if any(re.search(r"(?<![a-zäöü])" + re.escape(w), low) for w in words)), None)
    # 'aerated concrete' contains 'concrete': prefer the more specific
    if substrate == "concrete" and any(w in low for w in SUBSTRATE_WORDS["aerated_concrete"]):
        substrate = "aerated_concrete"
    membrane = next((m.upper() if m.lower() != "bitumen" and m.lower() != "bitume" else "BITUMEN" for m in MEMBRANES
                     if re.search(r"\b" + m + r"\b", question, re.I)), None)
    systems = [s for s in SYSTEMS if s in low]
    mm = [float(x.replace(",", ".")) for x in re.findall(r"(\d+(?:[.,]\d+)?)\s*mm\b", question)]
    return {"codes": list(dict.fromkeys(codes)), "items": list(dict.fromkeys(items)), "missing_items": missing,
            "matnos": matnos, "unknown_matnos": unknown_matnos, "substrate": substrate, "membrane": membrane,
            "systems": systems, "mm_values": mm}


# ------------------------------------------------------------------ tools

def variants_raw(code: str) -> list[dict]:
    return q("SELECT * FROM variant WHERE code=? ORDER BY length_mm, item", code)


def variants(code: str) -> dict:
    rows = variants_raw(code)
    return {"data": rows, "citations": [cite(r["src_doc"], r["src_page"], r["row_text"]) for r in rows]}


def exists(item: str) -> dict:
    k = code_key(item)
    am = _alias_map()
    if k in am and am[k][1] == "item":
        r = q("SELECT * FROM variant WHERE item=?", am[k][0])[0]
        return {"data": {"exists": True, "item": r["item"], "variant": r}, "citations": [cite(r["src_doc"], r["src_page"], r["row_text"])]}
    m = re.fullmatch(r"(.+?)×(\d+)([a-z]?)", k)
    code = _item_base(k)
    if not m or not code:
        return {"data": {"exists": False, "item": item, "code": None}, "citations": []}
    rows = variants_raw(code)
    want = float(m.group(2))
    lens = [r for r in rows if r["length_mm"] is not None]
    if any(r["length_mm"] == want for r in lens):
        r = next(r for r in lens if r["length_mm"] == want)
        return {"data": {"exists": True, "item": r["item"], "variant": r}, "citations": [cite(r["src_doc"], r["src_page"], r["row_text"])]}
    longest = max(lens, key=lambda r: r["length_mm"]) if lens else None
    shortest = min(lens, key=lambda r: r["length_mm"]) if lens else None
    nearest = sorted(lens, key=lambda r: abs(r["length_mm"] - want))[:2]
    keep = {id(x): x for x in [longest, shortest, *nearest] if x}
    return {"data": {"exists": False, "item": item, "code": code, "requested_length_mm": want,
                     "longest": longest, "shortest": shortest, "nearest": nearest,
                     "available_lengths_mm": [r["length_mm"] for r in lens]},
            "citations": [cite(r["src_doc"], r["src_page"], r["row_text"]) for r in keep.values()]}


def length_alternatives(code: str, want: float) -> tuple[str, list[dict]]:
    """What to offer for a length that does not exist: ('above', [longest]) | ('below', [shortest]) |
    ('inside', [nearest]) | ('tie', [shorter, longer]) (both neighbours equally near)."""
    rows = [r for r in variants_raw(code) if r.get("length_mm") is not None]
    if not rows:
        return "none", []
    hi = max(rows, key=lambda r: r["length_mm"])
    lo = min(rows, key=lambda r: r["length_mm"])
    if want > hi["length_mm"]:
        return "above", [hi]
    if want < lo["length_mm"]:
        return "below", [lo]
    below = max((r for r in rows if r["length_mm"] < want), key=lambda r: r["length_mm"])
    above = min((r for r in rows if r["length_mm"] > want), key=lambda r: r["length_mm"])
    db, da = want - below["length_mm"], above["length_mm"] - want
    if db == da:
        return "tie", [below, above]
    return "inside", [below if db < da else above]


def lookup_matno(matno: str) -> dict:
    """Search product-sheet Mat.-Nr. and catalogue Art.-Nr. Each hit: the variant row (if the item is in a product sheet)
    plus 'kind' (sheet_matno | catalogue_artno), 'catalogue', and the number's own source row."""
    hits = q("SELECT * FROM matno WHERE number=? ORDER BY kind DESC, src_doc", str(matno))  # sheet_matno first
    out, seen = [], set()
    for h in hits:
        if (h["item"], h["kind"]) in seen:
            continue
        seen.add((h["item"], h["kind"]))
        v = q("SELECT * FROM variant WHERE item=?", h["item"])
        base = dict(v[0]) if v else {"item": h["item"], "code": h["code"], "length_mm": h["length_mm"], "packing_unit": None,
                                     "mat_no": None, "row_text": h["row_text"], "src_doc": h["src_doc"], "src_page": h["src_page"]}
        base.update({"kind": h["kind"], "number": h["number"], "catalogue": h["catalogue"], "num_row_text": h["row_text"],
                     "num_doc": h["src_doc"], "num_page": h["src_page"]})
        out.append(base)
    return {"data": out, "citations": [cite(r["num_doc"], r["num_page"], r["num_row_text"]) for r in out]}


def catalogue_numbers(item: str) -> list[dict]:
    """Catalogue Art.-Nr. rows for an item (one per catalogue), e.g. BS-6,1×90 → 1747710 (Flachdach-Katalog 2025, p. 39)."""
    rows = q("SELECT * FROM matno WHERE item=? AND kind='catalogue_artno' ORDER BY lang='DE' DESC, src_page", item)
    return list({r["catalogue"]: r for r in reversed(rows)}.values())[::-1]


@lru_cache(maxsize=1)
def _all_numbers() -> tuple[str, ...]:
    return tuple(r["number"] for r in q("SELECT DISTINCT number FROM matno"))


def near_numbers(n: str, max_dist: int = 1) -> list[dict]:
    """Registry numbers within edit distance max_dist of a (mis)read number, e.g. OCR '2158413' → 2156413 (BS-6,1×300).
    Exact matches are excluded; each hit carries the item and the number type."""
    from rapidfuzz.distance import Levenshtein
    out = []
    for cand in _all_numbers():
        if cand != n and abs(len(cand) - len(n)) <= max_dist and Levenshtein.distance(cand, n, score_cutoff=max_dist) <= max_dist:
            for h in lookup_matno(cand)["data"]:
                out.append({"number": cand, "item": h["item"], "code": h["code"], "kind": h["kind"],
                            "catalogue": h.get("catalogue"), "src_doc": h["num_doc"], "src_page": h["num_page"],
                            "row_text": h["num_row_text"]})
    seen, uniq = set(), []
    for o in out:
        if (o["number"], o["item"]) not in seen:
            seen.add((o["number"], o["item"]))
            uniq.append(o)
    return uniq


def known_number(n: str) -> bool:
    return bool(q("SELECT 1 FROM matno WHERE number=? LIMIT 1", n))


def lookup_code(code: str) -> dict:
    p = q("SELECT * FROM product WHERE code=?", code)
    subs = q("SELECT DISTINCT substrate, source, src_doc, src_page FROM substrate_support WHERE code=?", code)
    vs = variants_raw(code)
    cits = []
    if p:
        cits.append(cite(p[0]["src_doc"], 1, p[0]["material"]))
    cits += [cite(s["src_doc"], s["src_page"]) for s in subs]
    if vs:
        cits.append(cite(vs[0]["src_doc"], vs[0]["src_page"], vs[-1]["row_text"]))
    return {"data": {"product": p[0] if p else None, "substrates": sorted({s["substrate"] for s in subs}),
                     "n_variants": len(vs),
                     "length_range_mm": [vs[0]["length_mm"], vs[-1]["length_mm"]] if vs and vs[0]["length_mm"] else None,
                     "variants": vs}, "citations": cits}


def by_substrate(substrate: str, family: str = "fastener") -> dict:
    rows = q("SELECT DISTINCT s.code, s.source, s.src_doc, s.src_page, p.family, p.private_label FROM substrate_support s "
             "LEFT JOIN product p ON p.code = s.code WHERE s.substrate=?", substrate)
    rows = [r for r in rows if (r["family"] in (family, None)) and r["private_label"] is None]
    codes = sorted({r["code"] for r in rows})
    cits = {}
    for r in rows:
        cits.setdefault((r["src_doc"], r["src_page"]), cite(r["src_doc"], r["src_page"], r["code"]))
    return {"data": {"substrate": substrate, "codes": codes,
                     "by_source": {src: sorted({r["code"] for r in rows if r["source"] == src}) for src in ("overview", "catalogue", "product_sheet")}},
            "citations": list(cits.values())}


def not_intended(code: str, substrate: str) -> dict:
    subs = q("SELECT DISTINCT substrate, src_doc, src_page, source FROM substrate_support WHERE code=?", code)
    documented = sorted({s["substrate"] for s in subs})
    if not documented:
        return {"data": {"code": code, "substrate": substrate, "status": "unknown"}, "citations": []}
    status = "documented" if substrate in documented else "not_documented"
    alt = by_substrate(substrate) if status == "not_documented" else {"data": {"codes": []}, "citations": []}
    return {"data": {"code": code, "substrate": substrate, "status": status, "documented_substrates": documented,
                     "alternatives": alt["data"]["codes"]},
            "citations": [cite(s["src_doc"], s["src_page"]) for s in subs] + alt["citations"][:3]}


def install_params(code: str, substrate: str | None = None) -> dict:
    rows = q("SELECT * FROM install_param WHERE code=?", code)
    if substrate:
        rows = [r for r in rows if r["substrate"] in (substrate, "any")] or rows
    return {"data": rows, "citations": list({(r["src_doc"], r["src_page"]): cite(r["src_doc"], r["src_page"], r["raw"]) for r in rows}.values())}


def same_material(code: str) -> dict:
    p = q("SELECT * FROM product WHERE code=?", code)
    if not p or not p[0]["material"]:
        return {"data": {"code": code, "material": None, "codes": []}, "citations": []}
    m, c = p[0]["material"], p[0]["coating"]
    rows = q("SELECT code, family, src_doc FROM product WHERE material=? AND IFNULL(coating,'')=IFNULL(?,'') AND code<>?", m, c, code)
    return {"data": {"code": code, "material": m, "coating": c, "codes": [r["code"] for r in rows],
                     "families": {r["code"]: r["family"] for r in rows}},
            "citations": [cite(p[0]["src_doc"], 1, f"Material: {m}")] + [cite(r["src_doc"], 1, f"Material: {m}") for r in rows[:6]]}


def combinations(code: str) -> dict:
    """What goes with this product: overview matrix (recommended combinations) + 'Products to combine with'."""
    mx = q("SELECT * FROM system_matrix WHERE fastener=? OR component_codes LIKE ?", code, f'%"{code}"%')
    cw = q("SELECT * FROM combine_with WHERE (code=? OR other LIKE ?) AND section='Products to combine with'", code, f"%{code}%")
    cits = {}
    for r in mx + cw:
        cits.setdefault((r["src_doc"], r["src_page"]), cite(r["src_doc"], r["src_page"]))
    return {"data": {"matrix": mx, "combine_with": cw}, "citations": list(cits.values())}


def select_for_buildup(substrate: str | None, buildup_mm: float, sleeve: str | None = None,
                       fastener_code: str | None = None, margin_mm: float = 5.0) -> dict:
    """Pick fastener + sleeve whose clamping range contains the build-up (CL), away from the range edges.
    Ranking: preferred sleeve group → shortest fastener → shortest sleeve."""
    rows = q("SELECT c.*, v.code AS fcode, v.mat_no AS f_matno, v.packing_unit AS f_pu, v.row_text AS f_row, "
             "v.src_doc AS f_doc, v.src_page AS f_page FROM combo c LEFT JOIN variant v ON v.item = c.fastener_item")
    if fastener_code:
        rows = [r for r in rows if r["fcode"] == fastener_code]
    if substrate:
        ok_codes = {r["code"] for r in q("SELECT code FROM substrate_support WHERE substrate=?", substrate)}
        rows = [r for r in rows if r["fcode"] in ok_codes]
    fits = [r for r in rows if r["clamp_min_mm"] <= buildup_mm <= r["clamp_max_mm"]]
    good = [r for r in fits if buildup_mm - r["clamp_min_mm"] >= margin_mm and r["clamp_max_mm"] - buildup_mm >= margin_mm]
    groups = list(dict.fromkeys(r["sleeve_type"] for r in rows))
    pref = (lambda r: 0 if sleeve and sleeve.lower() in (r["sleeve_type"] or "").lower() else 1 + groups.index(r["sleeve_type"]))
    ranked = sorted(good or fits, key=lambda r: (pref(r), r["fastener_item"] and float(re.search(r"×(\d+)", r["fastener_item"]).group(1)), r["sleeve_length_mm"]))
    best = ranked[0] if ranked else None
    sleeve_items = []
    if best:
        for st in re.split(r",\s*", best["sleeve_type"] or ""):
            st = st.strip()
            v = [x for x in variants_raw(st) if x["length_mm"] == best["sleeve_length_mm"]]
            sleeve_items += v
    cits = []
    if best:
        cits.append(cite(best["src_doc"], best["src_page"], best["row_text"]))
        cits.append(cite(best["f_doc"], best["f_page"], best["f_row"]))
        cits += [cite(v["src_doc"], v["src_page"], v["row_text"]) for v in sleeve_items]
    # pre-assembled systems with explicit CL ranges (ASTL, TPR …)
    pre = q("SELECT * FROM variant WHERE cl_min_mm IS NOT NULL AND cl_max_mm IS NOT NULL AND ? BETWEEN cl_min_mm AND cl_max_mm", buildup_mm)
    if substrate:
        ok_codes = {r["code"] for r in q("SELECT code FROM substrate_support WHERE substrate=?", substrate)}
        pre = [p for p in pre if p["code"] in ok_codes]
    return {"data": {"substrate": substrate, "buildup_mm": buildup_mm, "best": best, "sleeve_items": sleeve_items,
                     "alternatives": ranked[1:6], "preassembled": pre, "n_fitting": len(fits)},
            "citations": cits + [cite(p["src_doc"], p["src_page"], p["row_text"]) for p in pre[:3]]}


def pullthrough(membrane_type: str, thickness_mm: float | None = None, system: str = "isoweld") -> dict:
    rows = q("SELECT * FROM pullthrough WHERE system=? AND membrane_type=?", system, membrane_type.upper())
    tested = sorted({r["thickness_mm"] for r in rows if r["thickness_mm"] is not None})
    hit = [r for r in rows if thickness_mm is not None and r["thickness_mm"] == thickness_mm]
    doc = q("SELECT doc_id FROM doc WHERE doc_type='pullthrough_xlsx'")
    did = doc[0]["doc_id"] if doc else None
    return {"data": {"system": system, "membrane_type": membrane_type.upper(), "thickness_mm": thickness_mm,
                     "tested": bool(hit), "tested_thicknesses_mm": tested, "rows": hit or rows[:0],
                     "n_membranes": len(rows)},
            "citations": [cite(did, 1, f"{r['membrane_product']}") for r in (hit[:5] if hit else rows[:1])]}


def doc_meta(doc_id: str) -> dict | None:
    r = q("SELECT * FROM doc WHERE doc_id=?", doc_id)
    return r[0] if r else None


# ------------------------------------------------------------------ hardboard pre-drilling

BOARDS = {"Knauf Aquapanel": ["aquapanel"], "Georgia Pacific DensDeck": ["densdeck", "dens deck", "dens-deck"],
          "Fermacell PowerPanel H2O": ["fermacell", "powerpanel", "power panel"],
          "Rockwool Solarrock": ["solarrock", "solar rock", "rockwool"]}


def board_in(question: str) -> str | None:
    low = question.lower()
    return next((b for b, ws in BOARDS.items() if any(w in low for w in ws)), None)


def _thk_match(cell: str | None, mm: float) -> bool:
    if not cell:
        return False
    vals = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:,\d+)?", cell)]
    return any(abs(v - mm) < 0.05 for v in vals)


def predrill(board: str, system: str | None = None, thickness_mm: float | None = None, roof_board: bool = False) -> dict:
    """Pre-drilling requirement for a hardboard (cover board / roof board) per fastening system, membrane, fastener material."""
    rows = q("SELECT * FROM predrill WHERE board=?", board)
    if system:
        rows = [r for r in rows if r["system"] == system] or rows
    thicknesses = sorted({c for r in rows for c in (r["cover_board"], r["roof_board"]) if c and c != "-"})
    hit = rows
    if thickness_mm is not None:
        col = "roof_board" if roof_board else "cover_board"
        hit = [r for r in rows if _thk_match(r[col], thickness_mm)]
    cits = list({(r["src_doc"], r["src_page"]): cite(r["src_doc"], r["src_page"], "Requirement for pre-drilling") for r in rows}.values())
    return {"data": {"board": board, "system": system, "thickness_mm": thickness_mm, "rows": hit, "all_rows": rows,
                     "documented_thicknesses": thicknesses, "matched": bool(hit)}, "citations": cits}
