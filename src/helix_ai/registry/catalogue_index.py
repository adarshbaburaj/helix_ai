"""Flachdach-Katalog 2025, p.12 "Produktindex Flachdach – Befestiger": which fastener the catalogue lists for which
substrate. The marks are red dots drawn as graphics (no text), so they are found in the rendered page: a column is
marked for a row when its cell contains enough red pixels. Rows and columns come from the text layer.

Needed because the catalogue lists fasteners that are not in the overview matrix (TI-6,3 on concrete, dev FS-X07).
Run once on an existing registry: uv run python -m helix_ai.registry.catalogue_index
"""
from __future__ import annotations

import re
from pathlib import Path

from ..config import settings

REL = "Catalogues/DE/SFS_Flachdach_Katalog_2025_DE_WEB.pdf"
PAGE = 12
# header word -> substrate key ("Kritische Untergründe" has no registry substrate)
COLS = {"Stahlprofil": "steel", "Beton": "concrete", "Holz": "timber", "Poren": "aerated_concrete", "Bims": None}  # Bims-beton: column bound only
CODE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+,\d$")


def parse(raw_root: Path | None = None) -> list[dict]:
    import numpy as np
    import pypdfium2 as pdfium

    from ..ingest.parse import page_words
    pdf = pdfium.PdfDocument(str((raw_root or settings.raw_dir / "SFS_HackApertus_Basel_2026") / REL))
    try:
        p = pdf[PAGE - 1]
        W = page_words(p.get_textpage())
        _, H = p.get_size()
        scale = 2.0
        img = np.asarray(p.render(scale=scale).to_pil().convert("RGB")).astype(int)
    finally:
        pdf.close()
    hdr = [w for w in W if w[0] in COLS]
    seite = next(w for w in W if w[0] == "Seite")
    hdr_y = min(w[2] for w in hdr)
    hdr.sort(key=lambda w: w[1])
    # column x-range: from its header word's left edge to the next header's left edge (last: up to "Kritische")
    nxt = [w[1] for w in hdr[1:]] + [next(w[1] for w in W if w[0] == "Kritische")]
    cols = [(COLS[w[0]], w[1] - 6, x1 - 6) for w, x1 in zip(hdr, nxt)]
    rows = sorted([w for w in W if CODE.match(w[0]) and w[1] < 60 and w[4] < hdr_y], key=lambda w: -w[4])
    red = (img[:, :, 0] > 200) & (img[:, :, 1] < 110) & (img[:, :, 2] < 90)
    out = []
    for i, r in enumerate(rows):
        top = r[4] + 3
        bot = rows[i + 1][4] + 3 if i + 1 < len(rows) else r[2] - 25
        y0, y1 = int((H - top) * scale), int((H - bot) * scale)
        for sub, x0, x1 in cols:
            if sub and red[y0:y1, int(x0 * scale):int(x1 * scale)].sum() > 40:
                out.append({"code": r[0], "substrate": sub, "status": "documented", "note": "catalogue product index",
                            "source": "catalogue", "src_doc": None, "src_page": PAGE})
    assert seite  # layout sanity: the page is the product index
    return out


def doc_id() -> str | None:
    from . import tools as T
    r = T.q("SELECT doc_id FROM doc WHERE doc_id LIKE '%flachdach_katalog_2025_de%' LIMIT 1")
    return r[0]["doc_id"] if r else None


def rows_with_doc(raw_root: Path | None = None, did: str | None = None) -> list[dict]:
    did = did or doc_id()
    return [{**r, "src_doc": did} for r in parse(raw_root)] if did else []


if __name__ == "__main__":
    import sqlite3
    rows = rows_with_doc()
    con = sqlite3.connect(settings.registry_path)
    con.execute("DELETE FROM substrate_support WHERE source='catalogue'")
    con.executemany("INSERT INTO substrate_support VALUES (:code,:substrate,:status,:note,:source,:src_doc,:src_page)", rows)
    con.commit()
    con.close()
    for r in rows:
        print(r["code"], r["substrate"])
    print(len(rows), "rows")
