"""Hardboard pre-drilling recommendations (Aquapanel, DensDeck, Fermacell, Solarrock): coordinate table parser.

The page text of these tables is scrambled (headers below rows, merged cells), which made Apertus mix up the
isofast / isotak columns. This parser rebuilds the grid from word boxes:
  columns  = header rows '<Cover board|Roof board|Hard top layer>, thickness  <cell> …' (cells kept as text)
  rows     = fastening system → membrane (without / with) → fastener material (carbon / stainless steel)
  cells    = Yes | Yes* | No | N/A ; one token in a row = merged cell spanning all columns,
             a token not aligned with a material line = spans both materials, not aligned with a membrane line = both.
Output rows are validated by construction (every value is a literal token on the page).
"""
from __future__ import annotations

import re
from pathlib import Path

VALUES = {"Yes", "Yes*", "No", "No*", "N/A"}


def _yc(w) -> float:
    return (w[2] + w[4]) / 2


def _xc(w) -> float:
    return (w[1] + w[3]) / 2


def _line(words, y, x0, x1, tol=3.0) -> str:
    return " ".join(w[0] for w in sorted((w for w in words if abs(_yc(w) - y) <= tol and x0 <= w[1] < x1), key=lambda w: w[1]))


def _pick(labels: list, y: float, key) -> list:
    """Nearest label, or both nearest when the value sits (almost) halfway between two (merged cell)."""
    if not labels:
        return []
    ls = sorted(labels, key=lambda w: abs(_yc(w) - y))
    if len(ls) > 1 and abs(abs(_yc(ls[0]) - y) - abs(_yc(ls[1]) - y)) < 2.5 and ls[0][0] != ls[1][0]:
        return [key(ls[0]), key(ls[1])]
    return [key(ls[0])]


def parse_page(words: list, board: str) -> tuple[list[dict], str | None]:
    req = next((w for w in words if w[0] == "Requirement"), None)
    if not req:
        return [], None
    # header rows: '<label>, thickness  <cell> <cell> …' above the 'Requirement for pre-drilling' line
    th = [w for w in words if w[0] == "thickness" and _yc(w) > _yc(req) + 5]
    if not th:
        return [], None
    x_vals = max(w[3] for w in th) + 10
    headers = []
    for t in sorted(th, key=lambda w: -_yc(w)):
        label = _line(words, _yc(t), 0, t[1], tol=3).rstrip(",")
        toks = sorted((w for w in words if abs(_yc(w) - _yc(t)) < 3 and w[1] > x_vals), key=lambda w: w[1])
        cells, cur = [], []
        for w in toks:  # '10,0 mm / 12,5 mm' → one cell; '-' alone is a cell
            if cur and w[1] - cur[-1][3] > 12:
                cells.append(cur)
                cur = []
            cur.append(w)
        if cur:
            cells.append(cur)
        headers.append((label, [(sum(_xc(w) for w in c) / len(c), " ".join(w[0] for w in c)) for c in cells]))
    n = len(headers[0][1])
    if n == 0 or any(len(h[1]) != n for h in headers):
        return [], None
    cols = []
    for i in range(n):
        c = {"x": headers[0][1][i][0], "cover_board": None, "roof_board": None}
        for label, cells in headers:
            c["roof_board" if label.lower().startswith("roof") else "cover_board"] = cells[i][1]
        cols.append(c)

    y_top = _yc(req) + 3
    star = [w for w in words if w[0] == "*" and w[1] < 60 and _yc(w) < y_top]
    y_bot = max(_yc(w) for w in star) + 2 if star else 0
    body = [w for w in words if y_bot < _yc(w) < y_top]
    sys_lbl = [w for w in body if re.match(r"(isofast|isotak|isoweld)", w[0]) and w[1] < 60]
    mem_lbl = [w for w in body if w[0] in ("with", "without") and 200 < w[1] < 300]
    mat_lbl = [w for w in body if w[0] in ("Carbon", "Stainless") and 300 < w[1] < x_vals]
    vals = [w for w in body if w[0] in VALUES and w[1] > x_vals - 20]
    if not (sys_lbl and mem_lbl and vals):
        return [], None

    systems = []
    for s_ in sys_lbl:
        name = _line(body, _yc(s_), 0, 200, tol=3.5)
        fam = re.match(r"(isofast|isotak|isoweld)", name).group(1)
        stype = "sleeve system" if "sleeve" in name else "full metallic system" if "metallic" in name else ""
        systems.append({"y": _yc(s_), "system": fam, "system_type": stype})
    rows: dict[float, list] = {}
    for v in sorted(vals, key=_yc):
        key = next((k for k in rows if abs(k - _yc(v)) < 2.5), _yc(v))
        rows.setdefault(key, []).append(v)

    out = []
    for y, toks in rows.items():
        membranes = _pick(mem_lbl, y, lambda w: w[0])
        m_y = min((_yc(w) for w in mem_lbl), key=lambda my: abs(my - y))
        sysd = min(systems, key=lambda e: abs(e["y"] - (y if len(membranes) > 1 else m_y)))
        materials = _pick(mat_lbl, y, lambda w: "carbon steel" if w[0] == "Carbon" else "stainless steel")
        toks = sorted(toks, key=lambda w: w[1])
        if len(toks) == 1 and len(cols) > 1:
            assign = [(c, toks[0][0]) for c in cols]
        else:
            assign = [(min(cols, key=lambda c: abs(c["x"] - _xc(t))), t[0]) for t in toks]
        for c, val in assign:
            for mem in membranes:
                for mat in materials:
                    out.append({"board": board, "system": sysd["system"], "system_type": sysd["system_type"],
                                "membrane": mem, "fastener_material": mat, "cover_board": c["cover_board"],
                                "roof_board": c["roof_board"], "value": val})
    note = None
    if star:
        y = _yc(star[0])
        note = _line(words, y, 30, 900, tol=3.5).lstrip("* ").strip()
    return out, note


def parse_doc(pdf_path: Path, doc_id: str, doc_title: str) -> list[dict]:
    import pypdfium2 as pdfium

    from ..ingest.parse import page_words
    board = re.sub(r"^Hardboard pre-drilling recommendations_", "", doc_title).rsplit("_", 1)[0].replace("_", " ")
    pdf = pdfium.PdfDocument(str(pdf_path))
    out = []
    for i in range(len(pdf)):
        words = page_words(pdf[i].get_textpage())
        rows, note = parse_page(words, board)
        for r in rows:
            r.update({"note": note if r["value"].endswith("*") else None, "src_doc": doc_id, "src_page": i + 1})
        out += rows
    return out
