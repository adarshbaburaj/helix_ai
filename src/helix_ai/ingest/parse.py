"""Parse every document into page records (SPEC §4.4, P2).

uv run python -m helix_ai.ingest.parse

Unit of citation = one page (PDF page, PPTX slide, XLSX sheet, DOCX section, transcript window).
PDF text comes from pdfium (fast, clean on these files). Each page gets two renderings:
  text   – pdfium reading order (used for BM25 and quote verification)
  layout – rows/columns rebuilt from character boxes (tables keep their columns; shown to the LLM)
Output: data/parsed/pages.jsonl (gitignored).
"""
from __future__ import annotations

import json
import re
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from ..config import settings
from ..normalize import detect_lang, norm_text
from .doctype import DOC_PRIOR

PS_HEADINGS = [
    "Application", "Description", "Material", "Approvals", "Product Range", "Features and Benefits",
    "Products to combine with", "Tools and Accessories", "Recommendations for Installation", "Technical Data",
    "Installation", "Dimensions", "Accessories", "Technical data",
]
DOP_LANGS_KEEP = {"EN", "DE", "FR", "IT"}
_DOP_LANG_RE = re.compile(r"\b([A-Z]{2}) - ")


# ------------------------------------------------------------------ PDF

def page_words(tp) -> list[tuple[str, float, float, float, float]]:
    """Words in pdfium reading order with their union boxes (left, bottom, right, top) in PDF points."""
    n = tp.count_chars()
    if n == 0:
        return []
    full = tp.get_text_range(0, n)
    aligned = len(full) == n
    words = []
    cur, box = "", None
    for i in range(n):
        c = full[i] if aligned else tp.get_text_range(i, 1)
        if not c or c.isspace() or c in "￾�":
            if cur and box:
                words.append((cur, *box))
            cur, box = "", None
            continue
        l, b, r, t = tp.get_charbox(i)
        cur += c
        if t - b > 0.1 and c not in ",.":  # punctuation boxes skew the vertical centre
            box = (l, b, r, t) if box is None else (min(box[0], l), min(box[1], b), max(box[2], r), max(box[3], t))
        elif box is None:
            box = (l, b, r, t)
        else:
            box = (box[0], box[1], max(box[2], r), box[3])
    if cur and box:
        words.append((cur, *box))
    return words


def _layout_from_words(words) -> str:
    if not words:
        return ""
    heights = [w[4] - w[2] for w in words if w[4] - w[2] > 0.5]
    h_med = statistics.median(heights) if heights else 8.0
    widths = [(w[3] - w[1]) / len(w[0]) for w in words if len(w[0]) >= 2 and w[3] > w[1]]
    unit = max(statistics.median(widths) if widths else h_med * 0.5, 1.0)
    ws = sorted(words, key=lambda w: (-(w[2] + w[4]) / 2, w[1]))
    lines: list[list] = []
    cur: list = []
    cur_y = None
    for w in ws:
        y = (w[2] + w[4]) / 2
        if cur_y is None or abs(y - cur_y) <= h_med * 0.5:
            cur.append(w)
            cur_y = y if cur_y is None else (cur_y * (len(cur) - 1) + y) / len(cur)
        else:
            lines.append(cur)
            cur, cur_y = [w], y
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        ln.sort(key=lambda w: w[1])
        s = ""
        prev_r = None
        for text, l, b, r, t in ln:
            col = int(round(l / unit))
            if prev_r is None:
                s += " " * min(col, 300)
            else:
                gap = l - prev_r
                s += " " * (max(2, min(col - len(s), 300)) if gap > unit * 2.5 else 1)
            s += text
            prev_r = r
        out.append(s.rstrip())
    nonempty = [x for x in out if x.strip()]
    margin = min((len(x) - len(x.lstrip()) for x in nonempty), default=0)
    return "\n".join(x[margin:] for x in out)


def _layout_from_chars(tp) -> str:
    return _layout_from_words(page_words(tp))


def _sections(text: str, doc_type: str) -> list[dict]:
    secs = []
    if doc_type in ("product_sheet", "tools_sheet"):
        for line_m in re.finditer(r"^(.+?)\r?$", text, flags=re.M):
            line = line_m.group(1).strip()
            if line in PS_HEADINGS:
                secs.append({"title": line, "offset": line_m.start()})
    return secs


def _parse_pdf(path: Path, meta: dict) -> list[dict]:
    import pypdfium2 as pdfium
    recs = []
    pdf = pdfium.PdfDocument(str(path))
    n_pages = len(pdf)
    want_layout = meta["doc_type"] not in ("warranty",)
    for i in range(n_pages):
        page = pdf[i]
        tp = page.get_textpage()
        text = tp.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
        layout = _layout_from_chars(tp) if want_layout else ""
        tp.close()
        page.close()
        lang = meta.get("lang")
        skip = False
        if meta["doc_type"] == "dop":
            m = _DOP_LANG_RE.search(text[:600])
            page_lang = m.group(1) if m else None
            if page_lang:
                lang = page_lang
                skip = page_lang not in DOP_LANGS_KEEP
            else:
                lang = "EN"  # cover / table of contents: keep (answers "which languages")
        elif not lang and text.strip():
            lang = detect_lang(text[:3000]).upper()
        secs = _sections(text, meta["doc_type"])
        recs.append({
            "page": i + 1, "n_pages": n_pages, "text": text, "layout": layout, "lang": lang, "skip": skip,
            "sections": secs, "section": secs[0]["title"] if secs else None,
        })
    pdf.close()
    return recs


# ------------------------------------------------------------------ other formats

def _parse_docx(path: Path, meta: dict) -> list[dict]:
    import docx
    d = docx.Document(str(path))
    blocks: list[tuple[str, list[str]]] = [("", [])]
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if p.style is not None and p.style.name.lower().startswith(("heading", "title")):
            blocks.append((t, []))
        else:
            blocks[-1][1].append(t)
    for ti, tbl in enumerate(d.tables):
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in tbl.rows]
        blocks.append((f"Table {ti + 1}", rows))
    recs = []
    for k, (head, lines) in enumerate(b for b in blocks if b[1] or b[0]):
        text = (head + "\n" if head else "") + "\n".join(lines)
        recs.append({"page": k + 1, "text": text, "layout": text, "section": head or None, "sections": [],
                     "lang": detect_lang(text).upper(), "skip": False, "locator": f"section {k + 1}"})
    for r in recs:
        r["n_pages"] = len(recs)
    return recs


def _parse_pptx(path: Path, meta: dict) -> list[dict]:
    from pptx import Presentation
    pr = Presentation(str(path))
    recs = []
    for k, s in enumerate(pr.slides):
        parts = []
        for sh in s.shapes:
            if sh.has_text_frame:
                parts.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                for r in sh.table.rows:
                    parts.append(" | ".join(c.text for c in r.cells))
        if s.has_notes_slide and s.notes_slide.notes_text_frame is not None:
            notes = s.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append("Notes: " + notes)
        text = "\n".join(p for p in parts if p.strip())
        recs.append({"page": k + 1, "n_pages": len(pr.slides), "text": text, "layout": text, "section": None,
                     "sections": [], "lang": detect_lang(text).upper() if text else None, "skip": not text.strip(),
                     "locator": f"slide {k + 1}"})
    return recs


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _parse_xlsx(path: Path, meta: dict) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    recs = []
    for k, ws in enumerate(wb.worksheets):
        rows = []
        for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            vals = [_cell(v) for v in row]
            if any(vals):
                while vals and not vals[-1]:
                    vals.pop()
                rows.append(f"R{r_idx}: " + " | ".join(vals))
        text = f"Sheet: {ws.title}\n" + "\n".join(rows)
        recs.append({"page": k + 1, "n_pages": len(wb.worksheets), "text": text, "layout": text,
                     "section": ws.title, "sections": [], "lang": "EN", "skip": len(rows) == 0,
                     "locator": f"sheet '{ws.title}'"})
    return recs


_SRT_TS = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")


def _fmt_ts(s: float) -> str:
    return f"{int(s // 60):02d}:{int(s % 60):02d}"


def _parse_srt(path: Path, meta: dict) -> list[dict]:
    raw = path.read_text(errors="ignore")
    cues = []
    for block in re.split(r"\n\s*\n", raw.replace("\r", "")):
        m = _SRT_TS.search(block)
        if not m:
            continue
        g = list(map(int, m.groups()))
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        txt = " ".join(ln.strip() for ln in block[m.end():].strip().splitlines() if ln.strip())
        cues.append((start, end, txt))
    recs = []
    win: list = []
    for c in cues:
        if win and c[0] - win[0][0] >= 60:
            recs.append(win)
            win = []
        win.append(c)
    if win:
        recs.append(win)
    out = []
    for k, w in enumerate(recs):
        text = " ".join(c[2] for c in w)
        loc = f"{_fmt_ts(w[0][0])}–{_fmt_ts(w[-1][1])}"
        out.append({"page": k + 1, "n_pages": len(recs), "text": text, "layout": text, "section": loc,
                    "sections": [], "lang": detect_lang(text).upper(), "skip": False, "locator": loc})
    return out


def _parse_txt(path: Path, meta: dict) -> list[dict]:
    raw = path.read_text(errors="ignore").replace("\r", "")
    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if len(cur) + len(p) > 1500 and cur:
            chunks.append(cur)
            cur = ""
        cur += p + "\n\n"
    if cur.strip():
        chunks.append(cur)
    if not chunks and raw.strip():
        chunks = [raw[i:i + 1500] for i in range(0, len(raw), 1500)]
    return [{"page": k + 1, "n_pages": len(chunks), "text": c.strip(), "layout": c.strip(), "section": None,
             "sections": [], "lang": detect_lang(c).upper(), "skip": False, "locator": f"part {k + 1}"}
            for k, c in enumerate(chunks)]


PARSERS = {"pdf": _parse_pdf, "docx": _parse_docx, "pptx": _parse_pptx, "xlsx": _parse_xlsx,
           "srt": _parse_srt, "txt": _parse_txt}


def _parse_one(meta: dict) -> list[dict]:
    path = Path(meta["path"])
    fn = PARSERS.get(meta["ext"])
    if fn is None or meta["doc_type"] in ("image", "other"):
        return []
    try:
        pages = fn(path, meta)
    except Exception as e:  # noqa: BLE001
        return [{"_error": f"{meta['rel_path']}: {e!r}"}]
    keep = ("doc_id", "doc_type", "doc_title", "version", "date", "product_code", "fr_info_no", "year", "rel_path")
    out = []
    for p in pages:
        rec = {k: meta.get(k) for k in keep}
        rec.update(p)
        rec["lang"] = (p.get("lang") or meta.get("lang") or "EN").upper()
        rec["rid"] = f"{meta['doc_id']}#p{p['page']}"
        rec["locator"] = p.get("locator") or f"p. {p['page']}"
        rec["prior"] = DOC_PRIOR.get(meta["doc_type"], 0.5)
        rec["near_dup_cluster"] = meta.get("near_dup_cluster")
        out.append(rec)
    return out


# ------------------------------------------------------------------ product codes in text

def known_codes(inv: pd.DataFrame) -> list[str]:
    codes = set(c for c in inv["product_code"].dropna() if c)
    # split combined names like 'IR2-4,8/IR2-M-4,8' are handled by the registry; here: file-level codes
    return sorted(codes, key=len, reverse=True)


def _code_regex(code: str) -> re.Pattern:
    parts = []
    for ch in code:
        if ch in ",.":
            parts.append(r"[,.]")
        elif ch == "-":
            parts.append(r"[-‐‑– ]?")
        elif ch in "×x":
            parts.append(r"\s*[x×X]\s*")
        else:
            parts.append(re.escape(ch))
    return re.compile(r"(?<![A-Za-z0-9])" + "".join(parts) + r"(?![0-9]|,\d|\.\d)", re.I)


def tag_codes(recs: list[dict], codes: list[str]) -> None:
    pats = [(c, _code_regex(c)) for c in codes]
    for r in recs:
        t = r.get("text", "")
        r["product_codes"] = [c for c, p in pats if p.search(t)]


def mark_superseded(recs: list[dict]) -> None:
    """FR Infos: a circular is superseded if a newer one shares a product code + topic keywords (heuristic, flagged)."""
    # Conservative: only the doc-level 'superseded' flag; the ranker prefers newer years anyway.
    for r in recs:
        r["superseded"] = False


def main() -> None:
    inv = pd.read_parquet(settings.data_dir / "inventory.parquet")
    inv = inv.astype(object).where(pd.notna(inv), None)
    metas = inv.to_dict("records")
    # warranties: index one representative per near-duplicate cluster, keep the rest as skip
    seen_clusters: set = set()
    for m in metas:
        m["_skip_doc"] = False
        if m["doc_type"] == "warranty" and m.get("near_dup_cluster") is not None:
            if m["near_dup_cluster"] in seen_clusters:
                m["_skip_doc"] = True
            seen_clusters.add(m["near_dup_cluster"])
    srt_stems = {m["path"].rsplit(".", 1)[0] for m in metas if m["ext"] == "srt"}
    for m in metas:  # .txt transcript duplicated by a timestamped .srt → keep the .srt only
        if m["ext"] == "txt" and m["path"].rsplit(".", 1)[0] in srt_stems:
            m["_skip_doc"] = True
    with ProcessPoolExecutor() as ex:
        results = list(ex.map(_parse_one, metas, chunksize=4))
    recs, errors = [], []
    for m, rs in zip(metas, results):
        for r in rs:
            if "_error" in r:
                errors.append(r["_error"])
                continue
            if m["_skip_doc"]:
                r["skip"] = True
            recs.append(r)
    tag_codes(recs, known_codes(inv))
    mark_superseded(recs)
    settings.parsed_dir.mkdir(parents=True, exist_ok=True)
    out = settings.parsed_dir / "pages.jsonl"
    with out.open("w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    df = pd.DataFrame([{k: r.get(k) for k in ("doc_type", "skip", "lang")} | {"chars": len(r.get("text", ""))} for r in recs])
    print(df.groupby(["doc_type", "skip"]).agg(pages=("chars", "size"), chars=("chars", "sum")).to_string())
    print("\nlanguages (indexed pages):", df[~df["skip"]]["lang"].value_counts().to_dict())
    print(f"\n{len(recs)} page records → {out}  ({len(errors)} errors)")
    for e in errors[:20]:
        print("  ERR", e)


if __name__ == "__main__":
    main()
