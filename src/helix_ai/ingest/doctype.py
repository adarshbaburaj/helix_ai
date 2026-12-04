"""Classify a file by its path and name: doc_type, title, language, version, date, product code (SPEC §4.3)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

# Doc-type prior: multiplier on the rerank score (SPEC §4.3)
DOC_PRIOR = {
    "product_sheet": 1.0, "overview": 1.0, "tools_sheet": 0.95, "pullthrough_xlsx": 1.0, "predrill": 1.0,
    "dop": 0.9, "catalogue": 0.9, "eta": 0.8, "operating_instructions": 0.8, "fm_coc": 0.6, "epd": 0.6,
    "fr_info": 0.7, "video_transcript": 0.6, "word": 0.6, "ppt": 0.6, "excel": 0.7,
    "safety_factors": 0.7, "roof_calc": 0.5, "contact_sheet": 0.4, "warranty": 0.3, "image": 0.0, "other": 0.5,
}


@dataclass
class DocMeta:
    doc_id: str
    doc_type: str
    doc_title: str
    lang: str | None
    version: str | None
    date: str | None
    product_code: str | None
    fr_info_no: str | None  # e.g. '2022_003'
    year: int | None
    rel_path: str

    def as_dict(self) -> dict:
        return asdict(self)


def _slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    return s[:80]


def display_code(code_from_filename: str) -> str:
    """'BS-6.1' (file name) → 'BS-6,1' (document spelling): decimal comma between digits."""
    s = re.sub(r"(?<=\d)\.(?=\d)", ",", code_from_filename)
    return re.sub(r"(?<=\d)x(?=\d)", "×", s)


def classify(path: Path, root: Path) -> DocMeta:
    rel = path.relative_to(root).as_posix()
    parts = rel.split("/")
    name = path.name
    stem = path.stem
    ext = path.suffix.lower().lstrip(".")
    top = parts[0] if len(parts) > 1 else ""
    lang = version = date = code = fr_no = None
    year = None

    m = re.search(r"_V(\d+\.\d+)", stem)
    if m:
        version = f"V{m.group(1)}"
    m = re.search(r"_(EN|DE|FR|IT)(?:_|$)", stem)
    if m:
        lang = m.group(1)
    m = re.match(r"(\d{4})_(\d{2})_(\d{2})", stem)
    if m:
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    doc_type = "other"
    title = stem
    if ext in ("jpg", "jpeg", "png"):
        doc_type = "image"
    elif top == "Product Sheets":
        sub = parts[1] if len(parts) > 2 else ""
        if sub.startswith("01"):
            doc_type = "overview"
            title = "System and Product Overview_FR fastening systems"
        elif sub.startswith("05"):
            doc_type = "tools_sheet"
            title = "Tools and Accessories"
        else:
            doc_type = "product_sheet"
            raw_code = stem.split("_Product Sheet")[0].replace("Sarnafast_", "Sarnafast ")
            code = display_code(raw_code)
            title = f"Product Sheet {code}"
    elif top == "DoPs":
        doc_type = "dop"
        code = display_code(stem.split("_Declaration")[0])
        title = f"{code} Declaration of Performance"
    elif top == "Catalogues":
        doc_type = "catalogue"
        lang = parts[1] if len(parts) > 2 else lang
        title = {"DE": "Flachdach-Katalog 2025", "FR": "Catalogue étanchéité 2025",
                 "IT": "Catalogo 2025"}.get(lang or "", stem)
    elif top == "ETA":
        doc_type = "eta"
        m = re.match(r"(ETA \d+-\d+)", stem)
        title = m.group(1) if m else stem
    elif top == "FR Infos":
        for p in parts:
            m = re.match(r"(\d{4})_(\d{3})\b\s*(.*)", p)
            if m:
                fr_no = f"{m.group(1)}_{m.group(2)}"
                year = int(m.group(1))
                topic = m.group(3).strip()
                title = f"FR_Info {fr_no}" + (f" {topic}" if topic else "")
                break
        if year is None and len(parts) > 1 and parts[1].isdigit():
            year = int(parts[1])
        if ext in ("srt", "txt"):
            doc_type = "video_transcript"
            title = f"{title} (video: {stem})"
        elif ext == "pptx":
            doc_type = "ppt"
        elif ext == "docx":
            doc_type = "word"
        elif ext == "xlsx":
            doc_type = "excel"
        else:
            doc_type = "fr_info"
    elif top == "Warranties":
        doc_type = "warranty"
    elif top == "Hardboard recommendations":
        doc_type = "predrill"
        title = re.sub(r"^\d{4}_\d{2}_\d{2}\s*", "", stem)
    elif top == "isoweld Pull-through Values":
        doc_type = "pullthrough_xlsx"
        title = "isoweld Pull-through Values"
    elif top == "Operating instructions":
        doc_type = "operating_instructions"
    elif top == "EPDs":
        doc_type = "epd"
        title = re.sub(r"^\d{4}_\d{2}_\d{2}\s*", "", stem)
    elif top == "FM CoC documents":
        doc_type = "fm_coc"
    elif top.startswith("Partial safety"):
        doc_type = "safety_factors"
    elif top.startswith("Roof Calculator"):
        doc_type = "roof_calc"
    elif top.startswith("International contact"):
        doc_type = "contact_sheet"
    elif ext in ("srt",):
        doc_type = "video_transcript"
    elif ext == "xlsx":
        doc_type = "excel"
    elif ext == "pptx":
        doc_type = "ppt"
    elif ext == "docx":
        doc_type = "word"

    if year is None and date:
        year = int(date[:4])
    import hashlib
    doc_id = _slug(f"{doc_type}_{rel.rsplit('.', 1)[0]}")[:64] + "_" + hashlib.sha1(rel.encode()).hexdigest()[:6]
    return DocMeta(doc_id=doc_id, doc_type=doc_type, doc_title=title, lang=lang, version=version, date=date,
                   product_code=code, fr_info_no=fr_no, year=year, rel_path=rel)


def citation_string(title: str, lang: str | None, version: str | None, page: int | None, section: str | None,
                    ui_lang: str = "en", date: str | None = None) -> str:
    """SFS citation format: 'Product Sheet BS-6,1 | EN | V3.01, p. 2 (Product Range)'."""
    head = " | ".join(x for x in (title, lang, version) if x)
    if date and not version:
        y, m, d = date.split("-")
        head = f"{head}, {d}.{m}.{y}"
    pg = {"de": "S.", "en": "p.", "fr": "p.", "it": "p."}.get(ui_lang, "p.")
    out = head
    if page:
        out += f", {pg} {page}"
    if section:
        out += f" ({section})"
    return out
