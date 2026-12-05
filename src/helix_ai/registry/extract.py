"""Build the product registry from parsed pages (SPEC §5, P4).

uv run python -m helix_ai.registry.extract

Deterministic parsers (no LLM): the product sheets are regular enough that regex + column positions
beat model extraction, and nothing can be hallucinated. Every value keeps src_doc + src_page;
registry/validate.py then checks every value against its source page text.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from ..config import settings
from ..normalize import code_key, norm_text
from .validate import validate

SCHEMA = Path(__file__).with_name("schema.sql")

SUBSTRATES = [("Structural concrete", "concrete"), ("Aerated concrete", "aerated_concrete"),
              ("Critical substrate", "critical"), ("Steel", "steel"), ("Timber", "timber"), ("Concrete", "concrete")]
OVERVIEW_SUBSTRATE = {"aerated": "aerated_concrete", "aerated_concrete": "aerated_concrete",
                      "structural_concrete": "concrete"}
FOLDER_FAMILY = {"02": "fastener", "03": "sleeve", "04": "stress_plate", "05": "tool", "01": "system"}
NUM = r"\d+(?:[.,]\d+)?"


def _f(x: str | None) -> float | None:
    if x is None or x == "":
        return None
    x = x.replace("*", "").replace(",", ".")
    try:
        return float(x)
    except ValueError:
        return None


def load_pages() -> list[dict]:
    return [json.loads(l) for l in (settings.parsed_dir / "pages.jsonl").open()]


# ------------------------------------------------------------------ product sheets

def _family(rec: dict) -> str:
    m = re.search(r"Product Sheets/(\d\d)", rec["rel_path"])
    fam = FOLDER_FAMILY.get(m.group(1), "other") if m else "other"
    if m and m.group(1) == "06":  # Sika private label: infer
        c = rec["product_code"] or ""
        if "Tube" in c:
            fam = "sleeve"
        elif re.search(r"\d+x\d+|\d+×\d+", c) or "-70" in c:
            fam = "stress_plate"
        else:
            fam = "fastener"
    return fam


def _block(lines: list[str], start_pat: str, stop: set[str]) -> list[str]:
    out, on = [], False
    for ln in lines:
        s = ln.strip()
        if re.match(start_pat, s):
            on = True
            continue
        if on and s in stop:
            break
        if on:
            out.append(s)
    return out


HEADINGS = {"Application", "Description", "Material", "Approvals", "Product Range", "Features and Benefits",
            "Products to combine with", "Tools and Accessories", "Recommendations for Installation",
            "Combination table", "Pre-assembled"}


def parse_application(rec: dict) -> tuple[list[str], dict]:
    subs, extra = [], {}
    for ln in rec["text"].splitlines():
        s = ln.strip()
        if re.match(r"^Substrate(?! (quality|thickness))\s+\S", s):
            rest = s[len("Substrate"):].strip()
            for name, key in SUBSTRATES:
                if name in rest:
                    subs.append(key)
                    rest = rest.replace(name, " ")
    lines = rec["text"].splitlines()
    desc = " ".join(_block(lines, r"^Description$", HEADINGS)).strip()
    mat_lines = _block(lines, r"^Material$", HEADINGS)
    mat = next((l.split(":", 1)[1].strip() for l in mat_lines if l.startswith("Material:")), None)
    if mat and mat.endswith(","):
        i = next(k for k, l in enumerate(mat_lines) if l.startswith("Material:"))
        if i + 1 < len(mat_lines) and ":" not in mat_lines[i + 1]:
            mat = f"{mat} {mat_lines[i + 1]}".strip()
    coat = next((l.split(":", 1)[1].strip() for l in mat_lines if l.startswith("Corrosion protection:")), None)
    extra.update(description=desc or None, material=mat, coating=coat)
    return list(dict.fromkeys(subs)), extra


_HDR_LABELS = ["Material no.", "PU", "TL mm", "L mm", "CL min. mm", "CL ma×. mm", "CL max. mm", "min.", "max.",
               "Sleeve length", "Fastener length", "Description", "Colour"]
_ITEM_RE = re.compile(r"^([A-Z][A-Za-z0-9¼\"\-,×/.]*(?:\s?[×x]\s?\d+[A-Za-z]*)?\*?)")
_MATNO_TAIL = re.compile(r"(?<!\d)(\d{5,7})\s*$")


def _header_cols(line: str) -> list[tuple[str, int, int]]:
    cols = []
    taken = [False] * len(line)
    for lab in _HDR_LABELS:
        for m in re.finditer(re.escape(lab), line):
            if not any(taken[m.start():m.end()]):
                cols.append((lab, m.start(), m.end()))
                for k in range(m.start(), m.end()):
                    taken[k] = True
    for canon, pat in (("L mm", r"(?<![A-Za-z])L(?![A-Za-z])"), ("TL mm", r"(?<![A-Za-z])TL(?![A-Za-z])")):
        if any(c[0] == canon for c in cols):
            continue
        for m in re.finditer(pat, line):
            if not any(taken[m.start():m.end()]):
                cols.append((canon, m.start(), m.end()))
                for k in range(m.start(), m.end()):
                    taken[k] = True
                break
    return sorted(cols, key=lambda c: c[1])


_LEGEND = re.compile(r"^\s*\*(?!\*)\s*(\S.{2,160})$")


def star_legend(pages: list[dict]) -> str | None:
    """The sheet's own legend for a single '*' ('*Discontinued, availability depending on stock situation' in
    FI-P-16,0 / FI-P-6,8 / BSA-N-4,8, but '* With hexagon inner shaft' in RP50n)."""
    for p in pages:
        for ln in (p.get("text") or "").splitlines():
            m = _LEGEND.match(ln)
            if m:
                return m.group(1).strip()
    return None


def parse_range_tables(rec: dict, code: str, legend: str | None = None) -> list[dict]:
    """legend: the sheet's '*' legend. A starred row is discontinued only when the legend says so; any other legend
    (e.g. 'With hexagon inner shaft') is kept as the row's description."""
    star_is_disc = bool(legend and re.search(r"discontinu|auslauf|abgekündigt", legend, re.I))
    lay = rec["layout"].splitlines()
    text_lines = [l.strip() for l in rec["text"].splitlines()]
    out = []
    i = 0
    title = None
    while i < len(lay):
        ln = lay[i]
        st = ln.strip()
        if st.startswith("Product Range"):
            title = st
        if re.match(r"^\s*Product [Cc]ode\b", ln) and "Material no." in ln:
            cols = _header_cols(ln)
            # two-line headers ('Clamping length CL' above 'min. max.') – fine, min./max. are on this line
            pu = None
            i += 1
            while i < len(lay):
                row = lay[i]
                rs = row.strip()
                if not rs or re.fullmatch(r"(mm\s*)+|Clamping length CL", rs):
                    i += 1
                    continue
                m_item = _ITEM_RE.match(rs)
                m_mat = _MATNO_TAIL.search(row)
                if not m_item or not m_mat:
                    break
                item = m_item.group(1).strip()
                star = item.endswith("*")
                item = item.rstrip("*")
                vals: dict[str, str] = {}
                # tokens with their end positions (right-aligned numbers)
                lead = len(row) - len(row.lstrip())
                body_start = lead + len(m_item.group(1))
                for t in re.finditer(r"\S+(?: \S+)*", row[body_start:]):
                    tok, s0, e0 = t.group(0), body_start + t.start(), body_start + t.end()
                    if re.fullmatch(r"\d{5,7}", tok) and e0 >= len(row.rstrip()) - 1:
                        vals["Material no."] = tok
                        continue
                    # split multi-word tokens when they contain numbers separated by single spaces
                    parts = list(re.finditer(r"\S+", tok))
                    for p in parts:
                        ptok, ps, pe = p.group(0), s0 + p.start(), s0 + p.end()
                        if re.fullmatch(r"\d{5,7}", ptok) and "Material no." not in vals and pe >= len(row.rstrip()) - 1:
                            vals["Material no."] = ptok
                            continue
                        if re.fullmatch(r"[\d.,]+\*?", ptok):
                            best = min(cols, key=lambda c: abs(c[2] - pe))
                            vals.setdefault(best[0], ptok)
                        else:
                            # text columns: Description / Colour — assign by left edge
                            best = min(cols, key=lambda c: abs(c[1] - ps))
                            vals[best[0]] = (vals.get(best[0], "") + " " + ptok).strip()
                if "PU" in vals:
                    pu = int(_f(vals["PU"]) or 0) or pu
                length = _f(vals.get("L mm"))
                if length is None:
                    m_len = re.search(r"[×x](\d+)", item)
                    length = float(m_len.group(1)) if m_len else None
                plain = next((t for t in text_lines if t.startswith(item) and m_mat.group(1) in t), rs)
                out.append({
                    "item": item, "code": code, "length_mm": length, "tl_mm": _f(vals.get("TL mm")),
                    "cl_min_mm": _f(vals.get("CL min. mm") or vals.get("min.")),
                    "cl_max_mm": _f(vals.get("CL ma×. mm") or vals.get("CL max. mm") or vals.get("max.")),
                    "sleeve_length_mm": _f(vals.get("Sleeve length")),
                    "fastener_length_mm": _f(vals.get("Fastener length")),
                    "colour": vals.get("Colour"),
                    "description": (vals.get("Description") if not (star and legend and not star_is_disc) else
                                    "; ".join(x for x in (vals.get("Description"), legend) if x)),
                    "mat_no": m_mat.group(1), "packing_unit": pu, "discontinued": int(star and star_is_disc),
                    "table_title": title or "Product Range", "row_text": plain,
                    "src_doc": rec["doc_id"], "src_page": rec["page"],
                })
                i += 1
            continue
        i += 1
    return out


def parse_install(rec: dict, code: str, substrates: list[str]) -> list[dict]:
    t = rec["text"]
    if "Recommendations for Installation" not in t:
        return []
    block = t[t.index("Recommendations for Installation"):]
    rows = []

    def add(sub, param, value, unit, raw):
        rows.append({"code": code, "substrate": sub, "param": param, "value": value, "unit": unit, "raw": raw,
                     "src_doc": rec["doc_id"], "src_page": rec["page"]})

    flat = re.sub(r"\s*\n\s*", " ", block)
    seen = set()
    for m in re.finditer(r"((?:Steel|Timber|Concrete|Timber and Concrete|Steel and Timber)\s*:\s*)?(\d{3,4})\s*[–-]\s*(\d{3,4})\s*rpm", flat):
        subj = (m.group(1) or "").strip(" :")
        subs = [s.strip().lower() for s in re.split(r"\s+and\s+", subj)] if subj else (substrates or ["any"])
        for s in subs:
            s = {"concrete": "concrete"}.get(s, s)
            key = (s, m.group(2), m.group(3))
            if key in seen:
                continue
            seen.add(key)
            add(s, "rpm_range", f"{m.group(2)}–{m.group(3)}", "rpm", m.group(0))
    for m in re.finditer(r"Min\.\s*(\d+)\s*W\b", flat):
        add("any", "tool_min_W", m.group(1), "W", m.group(0))
    for m in re.finditer(r"Min\.\s*(\d+)\s*V\b", flat):
        add("any", "battery_min_V", m.group(1), "V", m.group(0))
    for m in re.finditer(r"min\.\s*(\d+(?:,\d+)?)\s*Ah", flat):
        add("any", "battery_min_Ah", m.group(1), "Ah", m.group(0))
    if re.search(r"Do not use an impact (tool|driver)", flat):
        add("any", "no_impact_tool", "true", None, re.search(r"Do not use an impact (tool|driver)\.?", flat).group(0))
    for m in re.finditer(r"(Hammer drill[^•]*?impact energy\s*≤\s*\d+(?:,\d+)?\s*J)", flat):
        add("any", "predrill_tool", m.group(1).strip(), None, m.group(1).strip())
    return rows


def parse_combine_with(rec: dict, code: str) -> list[dict]:
    lay = rec["layout"].splitlines()
    out, section = [], None
    cur = None
    for ln in lay:
        st = ln.strip()
        if st in ("Products to combine with", "Tools and Accessories"):
            section = st
            continue
        if st in HEADINGS or st.startswith("All information") or st.startswith("Recommendations"):
            section = None if st not in ("Products to combine with", "Tools and Accessories") else st
            continue
        if not section or st.startswith("Product code") or st.startswith("Product Code"):
            continue
        m = re.match(r"^(\S+(?: \+ \S+)?(?: \S+)?)(\s{2,}(.*))?$", ln)
        if ln and not ln[0].isspace() and m and re.match(r"^[A-Z0-9][A-Za-z0-9¼⅜\"\-,×/.+ ]*$", m.group(1)):
            cur = {"code": code, "other": m.group(1).strip(), "description": (m.group(3) or "").strip(),
                   "section": section, "src_doc": rec["doc_id"], "src_page": rec["page"]}
            out.append(cur)
        elif cur is not None and st:
            cur["description"] = (cur["description"] + " " + st).strip()
    return out


def parse_combination_table(rec: dict) -> list[dict]:
    t = rec["text"]
    if "Combination table" not in t or "Sleeve length" not in t:
        return []
    lines = [l.strip() for l in t.splitlines()]
    items = []
    for l in lines:
        m = re.fullmatch(r"([A-Z][A-Za-z0-9\-,]+×\d+)", l)
        if m and m.group(1) not in items:
            items.append(m.group(1))
    out, sleeve_type, started = [], None, False
    for l in lines:
        if l.startswith("Sleeve type"):
            started = True
            continue
        if not started:
            continue
        m = re.fullmatch(r"([A-Za-z][A-Za-z0-9\-, ]*?[A-Za-z0-9])?\s*((?:\d+\s+)+\d+)", l)
        if not m:
            if l.startswith("All measures") or l.startswith("Products to"):
                break
            continue
        if m.group(1):
            sleeve_type = m.group(1).strip()
        nums = [float(x) for x in m.group(2).split()]
        if len(nums) != 1 + 2 * len(items):
            continue
        sl = nums[0]
        for k, it in enumerate(items):
            out.append({"fastener_item": it, "sleeve_type": sleeve_type, "sleeve_length_mm": sl,
                        "clamp_min_mm": nums[1 + 2 * k], "clamp_max_mm": nums[2 + 2 * k], "row_text": l,
                        "src_doc": rec["doc_id"], "src_page": rec["page"]})
    return out


# ------------------------------------------------------------------ overview matrix (coordinates)

def parse_overview(raw_root: Path, rec: dict) -> list[dict]:
    import pypdfium2 as pdfium
    from ..ingest.parse import page_words
    pdf = pdfium.PdfDocument(str(raw_root / rec["rel_path"]))
    W = page_words(pdf[0].get_textpage())
    pdf.close()

    def yc(w):
        return (w[2] + w[4]) / 2

    dots = [w for w in W if w[0] == "•"]
    # header line: the line with the most product-like words above the first dot row
    top_dot = max(yc(d) for d in dots)
    cand = [w for w in W if yc(w) > top_dot + 30 and re.match(r"^[A-Z][A-Za-z0-9\-,×/]+", w[0])]
    by_y = defaultdict(list)
    for w in cand:
        by_y[round(yc(w) / 4)].append(w)
    hy = max(by_y, key=lambda k: len(by_y[k]))
    hdr_y = sum(yc(w) for w in by_y[hy]) / len(by_y[hy])
    hdr_words = sorted([w for w in W if abs(yc(w) - hdr_y) < 4], key=lambda w: w[1])
    cols: list[dict] = []
    join = False
    for w in hdr_words:
        tok = w[0]
        if tok == "+":
            join = True
            continue
        m_fn = re.fullmatch(r"(\d)\)", tok)
        if m_fn:
            if cols:
                cols[-1]["fn"] = m_fn.group(1)
            continue
        m_glued = re.fullmatch(r"(.+?)(\d)\)", tok)
        fn = None
        if m_glued and not re.search(r"\d\)$", m_glued.group(1)):
            tok, fn = m_glued.group(1), m_glued.group(2)
        if join and cols:
            cols[-1]["label"] += f" + {tok}"
            cols[-1]["codes"].append(tok)
            join = False
        else:
            cols.append({"label": tok, "codes": [tok], "x": w[1], "fn": fn})
        if fn:
            cols[-1]["fn"] = fn
    # system / subsystem / component-type bands above the header
    bands = defaultdict(list)
    for w in W:
        if yc(w) > hdr_y + 8:
            bands[round(yc(w) / 6)].append(w)

    def band_label(x, ymin, ymax, merge_gap=60):
        best = None
        ws = sorted([w for w in W if ymin < yc(w) < ymax], key=lambda w: w[1])
        groups, cur = [], []
        for w in ws:
            if cur and w[1] - cur[-1][3] > merge_gap:
                groups.append(cur)
                cur = []
            cur.append(w)
        if cur:
            groups.append(cur)
        for g in groups:
            if g[0][1] <= x + 2:
                best = " ".join(w[0] for w in g)
        return best

    for c in cols:
        c["system"] = (band_label(c["x"], hdr_y + 85, hdr_y + 110) or "").replace("®", "")
        c["system_type"] = band_label(c["x"], hdr_y + 70, hdr_y + 85)
        c["subsystem"] = band_label(c["x"], hdr_y + 40, hdr_y + 60)
        c["component_type"] = band_label(c["x"], hdr_y + 12, hdr_y + 30, merge_gap=30)
    purpose = {"1": "membrane and insulation securement", "2": "insulation securement", "3": "membrane securement"}
    xs = [c["x"] for c in cols]

    def col_of(x):
        k = max((i for i, cx in enumerate(xs) if cx <= x + 2), default=0)
        return cols[k]

    # row labels: fastener codes in the 'Fastener' column
    fx = next(w for w in W if w[0] == "Fastener" and abs(yc(w) - max(yc(v) for v in W if v[0] == "Fastener")) < 1 and w[1] > 300)[1]
    row_words = sorted([w for w in W if abs(w[1] - fx) < 8 and yc(w) < hdr_y - 20 and re.match(r"^[A-Z]", w[0])],
                       key=lambda w: -yc(w))
    sub_words = sorted([w for w in W if w[1] < 60 and yc(w) < hdr_y - 20], key=lambda w: -yc(w))
    mat_words = sorted([w for w in W if 190 < w[1] < 300 and yc(w) < hdr_y - 20], key=lambda w: -yc(w))

    def label_at(words, y):
        # words on the same line group into a label; pick the closest label at or above y (+3pt tolerance)
        lines = defaultdict(list)
        for w in words:
            lines[round(yc(w))].append(w)
        cand = [(ly, " ".join(x[0] for x in sorted(ws, key=lambda w: w[1]))) for ly, ws in lines.items() if ly >= y - 3]
        return min(cand, key=lambda c: c[0] - y)[1] if cand else None

    out = []
    for d in dots:
        dy = yc(d)
        row = min(row_words, key=lambda w: abs((yc(w) - 7) - dy))
        if abs((yc(row) - 7) - dy) > 10:
            continue
        sub = label_at(sub_words, yc(row)) or ""
        sub = sub.replace("Critcal", "Critical")
        mat = label_at(mat_words, yc(row))
        c = col_of((d[1] + d[3]) / 2)
        for fast in row[0].split("/"):
            skey = sub.replace(" substrate", "").strip().lower().replace(" ", "_")
            skey = OVERVIEW_SUBSTRATE.get(skey, skey)  # same keys as the product sheets
            out.append({"fastener": fast, "substrate": skey,
                        "fastener_material": mat, "component": c["label"], "component_codes": json.dumps(c["codes"]),
                        "system": c["system"], "system_type": c["system_type"], "subsystem": c["subsystem"],
                        "component_type": c["component_type"], "purpose": purpose.get(c.get("fn") or "", None),
                        "src_doc": rec["doc_id"], "src_page": rec["page"]})
    return out


# ------------------------------------------------------------------ pull-through workbook

def parse_pullthrough(rec: dict) -> list[dict]:
    out = []
    for ln in rec["text"].splitlines():
        m = re.match(r"^R(\d+): (PVC|TPO|FPO|EPDM|FPO/TPO|TPO/FPO) \| (.*)$", ln)
        if not m:
            continue
        cells = [c.strip() for c in m.group(3).split(" | ")]
        if len(cells) < 11:
            continue
        name, oem, thick = cells[0], cells[1], _f(cells[2])
        out.append({"system": "isoweld", "membrane_type": m.group(2), "membrane_product": name, "oem": oem,
                    "thickness_mm": thick, "char_value_n": _f(cells[7]), "design_value_n": _f(cells[10]),
                    "limited_value_n": _f(cells[11]) if len(cells) > 11 else None,
                    "comment": cells[12] if len(cells) > 12 else None,
                    "src_doc": rec["doc_id"], "src_sheet": "Values", "src_cell": f"row {m.group(1)}"})
    return out


# ------------------------------------------------------------------ build

# ------------------------------------------------------------------ catalogue article numbers (Art.-Nr.)

_CAT_ROW = re.compile(r"^(?P<lead>.+?)\s+(?P<mid>(?:\d+(?:[.,]\d+)?\s+)*)(?P<no>\d{7})\s*$")


def _resolve_item(lead: str, al: dict) -> tuple[str, str, float | None] | None:
    """Catalogue row lead → (item as printed, product code, length) using the registry aliases; None if unknown."""
    toks = re.sub(r"(?<=\d)\s*[xX×]\s*(?=\d)", "×", lead).split()
    for span in (3, 2, 1):
        if len(toks) < span:
            continue
        cand = " ".join(toks[:span])
        k = code_key(cand)
        if k in al and al[k][2] == "item":
            return al[k][1], None, None
        m = re.fullmatch(r"(.+?)×(\d+)([a-z]?)", k)
        if m:
            for base in (code_key(m.group(1)), code_key(m.group(1) + m.group(3)) if m.group(3) else None):
                if base and base in al and al[base][2] == "code":
                    return cand, al[base][1], float(m.group(2))
        if k in al and al[k][2] == "code" and span > 1:
            return cand, al[k][1], None
    return None


def parse_catalogue_numbers(pages: list[dict], al: dict) -> list[dict]:
    """Catalogue product-range rows '<item> <L> <TL> <PU> <Art.-Nr.>' (DE/FR/IT catalogues use their own numbers)."""
    out = []
    for p in pages:
        if p["doc_type"] != "catalogue":
            continue
        for line in p["text"].splitlines():
            m = _CAT_ROW.match(line.strip())
            if not m:
                continue
            r = _resolve_item(m.group("lead"), al)
            if not r:
                continue
            item, code, length = r
            out.append({"number": m.group("no"), "kind": "catalogue_artno", "item": item, "code": code, "length_mm": length,
                        "packing_unit": None, "catalogue": p["doc_title"], "lang": p["lang"], "row_text": line.strip(),
                        "src_doc": p["doc_id"], "src_page": p["page"]})
    return out


def aliases_for(code: str) -> set[str]:
    a = {code, code.replace(",", "."), code.replace(",", ""), code.replace("-", " "), code.replace("-", ""),
         code.replace("×", "x"), code.replace(",", ".").replace("×", "x")}
    return {code_key(x) for x in a}


def build() -> dict:
    pages = load_pages()
    db_path = settings.registry_path
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA.read_text())
    docs = {}
    for p in pages:
        docs.setdefault(p["doc_id"], (p["doc_id"], p["doc_title"], p["doc_type"], p["lang"], p.get("version"),
                                      p.get("date"), p["rel_path"], p["n_pages"]))
    con.executemany("INSERT INTO doc VALUES (?,?,?,?,?,?,?,?)", docs.values())

    by_doc = defaultdict(list)
    for p in pages:
        by_doc[p["doc_id"]].append(p)
    stats = defaultdict(int)
    products, variants, subs, inst, cw, combos = {}, [], [], [], [], []
    for doc_id, ps in by_doc.items():
        ps.sort(key=lambda r: r["page"])
        d0 = ps[0]
        if d0["doc_type"] not in ("product_sheet",):
            continue
        code = d0["product_code"]
        code = re.sub(r"^Sarnafast[ _]|^Sarnabar ", "", code) if code else code
        fam = _family(d0)
        substrates, extra = parse_application(ps[0])
        products[code] = {"code": code, "family": fam,
                          "private_label": "Sika" if "Sika" in d0["rel_path"] else None,
                          "material": extra["material"], "coating": extra["coating"],
                          "description": extra["description"], "src_doc": doc_id, "src_page": 1}
        for s in substrates:
            subs.append({"code": code, "substrate": s, "status": "documented", "note": None, "source": "product_sheet",
                         "src_doc": doc_id, "src_page": 1})
        legend = star_legend(ps)
        for p in ps:
            variants += parse_range_tables(p, code, legend)
            inst += parse_install(p, code, substrates)
            cw += parse_combine_with(p, code)
            combos += parse_combination_table(p)

    # overview matrix
    ov = next((p for p in pages if p["doc_type"] == "overview"), None)
    matrix = parse_overview(settings.raw_dir / "SFS_HackApertus_Basel_2026", ov) if ov else []
    for r in matrix:
        subs.append({"code": r["fastener"], "substrate": r["substrate"], "status": "documented", "note": "overview matrix",
                     "source": "overview", "src_doc": r["src_doc"], "src_page": r["src_page"]})
    # flat-roof catalogue product index (p.12): fasteners per substrate, incl. ones not in the overview (TI-6,3)
    from . import catalogue_index
    cat_doc = next((d[0] for d in docs.values() if str(d[6]).endswith(catalogue_index.REL.split("/")[-1])), None)
    try:
        subs += catalogue_index.rows_with_doc(did=cat_doc) if cat_doc else []
    except Exception as e:  # noqa: BLE001  (layout change: keep the rest of the registry)
        stats["catalogue_index_error"] = repr(e)[:200]
    from .predrill import parse_doc as parse_predrill
    root = settings.raw_dir / "SFS_HackApertus_Basel_2026"
    pdr = []
    for d in docs.values():
        if d[2] == "predrill" and str(d[6]).lower().endswith(".pdf") and (root / d[6]).exists():
            pdr += parse_predrill(root / d[6], d[0], d[1])
    pt = []
    for p in pages:
        if p["doc_type"] == "pullthrough_xlsx" and p["page"] == 1:
            pt += parse_pullthrough(p)

    # validate every value against its source text; drop failures
    page_text = {(p["doc_id"], p["page"]): p["text"] + "\n" + p.get("layout", "") for p in pages}
    variants, rej_v = validate("variant", variants, page_text)
    inst, rej_i = validate("install_param", inst, page_text)
    combos, rej_c = validate("combo", combos, page_text)

    seen_items = set()
    for v in variants:
        if v["item"] in seen_items:
            stats["dup_items"] += 1
            continue
        seen_items.add(v["item"])
        con.execute("INSERT INTO variant VALUES (:item,:code,:length_mm,:tl_mm,:cl_min_mm,:cl_max_mm,:sleeve_length_mm,"
                    ":fastener_length_mm,:colour,:description,:mat_no,:packing_unit,:discontinued,:table_title,:row_text,"
                    ":src_doc,:src_page)", v)
    con.executemany("INSERT INTO product VALUES (:code,:family,:private_label,:material,:coating,:description,:src_doc,:src_page)",
                    products.values())
    con.executemany("INSERT INTO substrate_support VALUES (:code,:substrate,:status,:note,:source,:src_doc,:src_page)",
                    list({(s["code"], s["substrate"], s["source"]): s for s in subs}.values()))
    con.executemany("INSERT INTO install_param VALUES (:code,:substrate,:param,:value,:unit,:raw,:src_doc,:src_page)", inst)
    con.executemany("INSERT INTO combo VALUES (:fastener_item,:sleeve_type,:sleeve_length_mm,:clamp_min_mm,:clamp_max_mm,"
                    ":row_text,:src_doc,:src_page)", combos)
    con.executemany("INSERT INTO system_matrix VALUES (:fastener,:substrate,:fastener_material,:component,:component_codes,"
                    ":system,:system_type,:subsystem,:component_type,:purpose,:src_doc,:src_page)", matrix)
    con.executemany("INSERT INTO combine_with VALUES (:code,:other,:description,:section,:src_doc,:src_page)", cw)
    con.executemany("INSERT INTO predrill VALUES (:board,:system,:system_type,:membrane,:fastener_material,:cover_board,"
                    ":roof_board,:value,:note,:src_doc,:src_page)", pdr)
    con.executemany("INSERT INTO pullthrough VALUES (:system,:membrane_type,:membrane_product,:oem,:thickness_mm,"
                    ":char_value_n,:design_value_n,:limited_value_n,:comment,:src_doc,:src_sheet,:src_cell)", pt)
    # aliases: product codes (+ overview fasteners) and items
    al = {}
    all_codes = set(products) | {r["fastener"] for r in matrix}
    for c in all_codes:
        for k in aliases_for(c):
            al.setdefault(k, (k, c, "code"))
    for it in seen_items:
        for k in aliases_for(it):
            al[k] = (k, it, "item")
    con.executemany("INSERT OR REPLACE INTO alias VALUES (?,?,?)", al.values())
    # material numbers: product-sheet Mat.-Nr. (primary) + catalogue Art.-Nr., each with its type and source
    var_by_item = {r[0]: r for r in con.execute("SELECT item, code, length_mm, packing_unit, mat_no, row_text, src_doc, src_page FROM variant")}
    for it, (item, code, ln, pu, mn, rt, sd, sp) in var_by_item.items():
        if mn:
            con.execute("INSERT INTO matno VALUES (?,?,?,?,?,?,?,?,?,?,?)", (mn, "sheet_matno", item, code, ln, pu, None, None, rt, sd, sp))
    cat = parse_catalogue_numbers(pages, al)
    page_text = {(p["doc_id"], p["page"]): p["text"] for p in pages}
    seen_cat = set()
    for c in cat:
        v = var_by_item.get(c["item"])
        if v:
            c["code"], c["length_mm"] = v[1], v[2]
            c["item"] = v[0]
        if c["number"] not in page_text[(c["src_doc"], c["src_page"])] or (c["number"], c["src_doc"]) in seen_cat:
            continue
        if v and v[4] == c["number"]:
            stats["catalogue_same_as_sheet"] += 1
        seen_cat.add((c["number"], c["src_doc"]))
        con.execute("INSERT INTO matno VALUES (:number,:kind,:item,:code,:length_mm,:packing_unit,:catalogue,:lang,:row_text,"
                    ":src_doc,:src_page)", c)
    stats["catalogue_artno"] = len(seen_cat)
    con.commit()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
              ("doc", "product", "variant", "substrate_support", "install_param", "combo", "system_matrix",
               "combine_with", "pullthrough", "predrill", "alias", "matno")}
    con.close()
    counts["rejected"] = len(rej_v) + len(rej_i) + len(rej_c)
    counts.update(stats)
    return counts


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
