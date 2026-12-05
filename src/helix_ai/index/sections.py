"""Catalogue section records (retrieval only).

A catalogue page usually holds a system header (substrate + fastener + stress plate + sleeve) and several tables
("Auswahl Befestiger", "Auswahl Lastverteilteller", ...) or a product description ("Anwendung", "Materialeigenschaften").
As one page record the header has no words saying what it is, and an English question never matches the German table.
Each section becomes its own search record: a generated context heading (system / product, with English field words)
+ the section title + the section body. A section record points back to its page: evidence and citations stay the page.
"""
from __future__ import annotations

import re

from ..engine.verify import CODE_RE

HEAD_RE = re.compile(
    r"^(Auswahl\b.*|Anwendung\b.*|Produktpalette\b.*|Kombinierbare\b.*|Merkmale\b.*|Materialeigenschaften\b.*|"
    r"Zulassungen\b.*|Systembeschreibung\b.*|Systemvorteile\b.*|Vorteile\b.*|"
    r"Application\b.*|Caractéristiques\b.*|Tableau\b.*|Gamme\b.*|Avantages\b.*|Produits\b.*|"
    r"Applicazione\b.*|Gamma\b.*|Prodotti\b.*|Caratteristiche\b.*|Vantaggi\b.*)$")
SYSTEM_HDR = re.compile(r"^Befestigungsuntergrund\s+Befestiger\s+Lastverteilteller\s+Tülle")
FOOTER = re.compile(r"(Mechanische Flachdachbefestigung 20\d\d|SFS \| |CL = Klemmlänge|Weitere Hinweise Seite"
                    r"|I dati riportati|essere verificati|revisione\. Con riserva)")

# field words → English (and the other catalogue languages where the documents differ)
GLOSS = {
    "befestigungsuntergrund": "substrate", "befestiger": "fastener screw", "lastverteilteller": "stress plate washer",
    "tülle": "sleeve", "tüllen": "sleeves", "beton": "concrete", "holz": "timber wood", "stahlprofiltafeln": "steel deck",
    "stahltrapezprofil": "steel deck", "porenbeton": "aerated concrete", "bimsbeton": "pumice concrete lightweight concrete",
    "harten untergründen": "hard substrates rigid boards", "dachabdichtung": "roof membrane waterproofing",
    "dachabdichtungsbahnen": "roofing membranes", "wärmedämmung": "insulation", "lose": "loose",
    "vormontiert": "pre-assembled", "konvex": "convex", "saumbefestigung": "seam fastening",
    "fpo-basierte": "FPO TPO membranes", "pvc-basierte": "PVC membranes", "epdm-basierte": "EPDM membranes",
    "bitumen": "bitumen", "klemmlänge": "clamping length", "zubehör": "accessories", "werkzeuge": "tools",
    "support": "substrate", "fixation": "fastener", "plaquette": "stress plate", "douille": "sleeve", "béton": "concrete",
    "bois": "timber", "acier": "steel", "isolant": "insulation", "supporto": "substrate", "fissaggio": "fastener",
    "rondella": "stress plate", "tassello": "sleeve", "calcestruzzo": "concrete", "legno": "timber",
    "acciaio": "steel", "isolante": "insulation",
}


def _gloss(text: str) -> str:
    low = text.lower()
    return " ".join(dict.fromkeys(v for k, v in GLOSS.items() if k in low))


def _context(lines: list[str], codes: list[str]) -> str:
    for i, l in enumerate(lines):
        if SYSTEM_HDR.search(l) and i + 1 < len(lines):
            row = lines[i + 1]
            m = CODE_RE.search(row)
            sub = row[:m.start()].strip() if m else ""
            rest = row[m.start():].split() if m else []
            parts = [p for p in rest[:3]] + ["", "", ""]
            fast, plate, sleeve = parts[0], parts[1], parts[2] if parts[2] not in ("–", "-") else ""
            s = f"System: Untergrund {sub}; Befestiger {fast}; Lastverteilteller {plate}"
            return s + (f"; Tülle {sleeve}" if sleeve else "; ohne Tülle")
    if codes:
        return "Produkt: " + ", ".join(codes[:3])
    return ""


def catalogue_sections(rec: dict) -> list[dict]:
    """[{title, text}] for one catalogue page record; [] when the page has no recognisable section."""
    if rec.get("doc_type") != "catalogue":
        return []
    lines = [l.strip() for l in (rec.get("text") or "").splitlines() if l.strip() and not FOOTER.search(l)]
    codes = list(dict.fromkeys(rec.get("product_codes") or [m.group(0) for m in CODE_RE.finditer(rec.get("text") or "")]))
    ctx = _context(lines, codes)
    secs: list[tuple[str, list[str]]] = []
    for l in lines:
        if HEAD_RE.match(l) and len(l) < 80:
            secs.append((l, []))
        elif secs:
            secs[-1][1].append(l)
    out = []
    for title, body in secs:
        b = "\n".join(body).strip()
        if len(b) < 30:
            continue
        head = f"{ctx} | {title}" if ctx else title
        text = f"{head}\n{b}"
        g = _gloss(head + " " + b[:600])
        out.append({"title": head, "text": text + (f"\n[{g}]" if g else "")})
    return out
