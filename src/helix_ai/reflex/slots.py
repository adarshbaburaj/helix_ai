"""Reflex v3: deterministic slot extractor (no model, no eval items).

Built only from the registry's own lists (alias table → product codes / items, matno table → Mat.-/Art.-Nr.,
pullthrough table → membrane types and membrane product names, predrill boards) and from the slot vocabulary of the
template definitions (templates.MEM / THK / MM, eval.synth.SUB, registry SUBSTRATE_WORDS).

extract(question) -> Slots with:
  codes, items, matnos       registry product codes / items / known material or article numbers
  membrane                   PVC | TPO/FPO | EPDM | BITUMEN | product:<name> | None
  membrane_thickness_mm      a number ≤ 3 mm (membrane thicknesses in the templates are 1.2 to 2.0 mm)
  substrate                  timber | concrete | aerated_concrete | steel | None (DE / EN / FR / IT)
  buildup_mm                 a number ≥ 20 mm (build-up / insulation thickness; templates use 80 to 300 mm)
  board, systems

A membrane word that is part of a PRODUCT or ITEM name (e.g. the plate 'FI-P-6,8-PVC', whose suffix is the coating /
the membrane it is made for) is not the membrane the user is naming: tokens consumed by a registry code match are
masked before the membrane search, and a membrane word glued to a preceding '-' or alphanumeric is ignored.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache

from ..normalize import code_key, matnos_in, nfkc, norm_text

# membrane types (registry pullthrough.membrane_type) + their spelled-out names in DE / EN / FR / IT
MEMBRANE_WORDS: dict[str, list[str]] = {
    "PVC": ["pvc", "pvc-p", "polyvinylchlorid", "polyvinyl chloride", "polychlorure de vinyle", "cloruro di polivinile",
            "polivinilcloruro", "weich-pvc", "kunststoffbahn pvc"],
    "TPO/FPO": ["tpo", "fpo", "tpo/fpo", "fpo/tpo", "polyolefin", "polyolefine", "polyoléfine", "poliolefina",
                "poliolefine", "thermoplastische polyolefine", "thermoplastic polyolefin", "polyoléfine thermoplastique",
                "poliolefina termoplastica", "flexible polyolefin"],
    "EPDM": ["epdm", "ethylen-propylen-dien", "ethylene propylene diene", "caoutchouc epdm", "gomma epdm"],
    "BITUMEN": ["bitumen", "bitume", "bitumineux", "bituminös", "bituminose", "bituminosa", "bituminous",
                "bitumenbahn", "membrana bituminosa", "membrane bitumineuse"],
}
# substrates: registry SUBSTRATE_WORDS + the template phrasing (eval.synth.SUB) in DE / EN / FR / IT
SUBSTRATE_WORDS_V3: dict[str, list[str]] = {
    "aerated_concrete": ["porenbeton", "gasbeton", "aerated concrete", "béton cellulaire", "calcestruzzo cellulare",
                         "calcestruzzo aerato", "ytong"],
    "timber": ["holz", "wood", "timber", "bois", "legno", "holzschalung", "osb", "sperrholz", "plywood",
               "contreplaqué", "compensato"],
    "concrete": ["beton", "concrete", "béton", "calcestruzzo", "stahlbeton", "konstruktionsbeton", "structural concrete",
                 "cemento armato"],
    "steel": ["stahl", "steel", "acier", "acciaio", "trapezblech", "stahltrapez", "trapezoidal", "tôle", "lamiera",
              "steel deck", "stahltrapezblech", "tôle d'acier", "lamiera d'acciaio", "lamiera grecata", "bac acier"],
}
SYSTEMS = ["isofast", "isotak", "isoweld"]
MEMBRANE_MAX_MM = 3.0
BUILDUP_MIN_MM = 20.0

_MM = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*mm\b", re.I)


@dataclass
class Slots:
    codes: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    matnos: list[str] = field(default_factory=list)
    membrane: str | None = None
    membrane_thickness_mm: float | None = None
    substrate: str | None = None
    buildup_mm: float | None = None
    board: str | None = None
    systems: list[str] = field(default_factory=list)

    def has(self, slot: str) -> bool:
        """Is the v2 missing_slot label `slot` filled in the question?"""
        if slot == "product_code":
            # template definitions (ab_no_product_fit, ctr_fit_missing vs ctr_fit_given): a sleeve or plate alone
            # leaves the fastener unnamed, so the product_code slot is filled only by a fastener code (registry
            # family), a known Mat.-/Art.-Nr., or two different codes
            return bool(self.matnos) or len(self.codes) >= 2 or any(_family(c) == "fastener" for c in self.codes)
        if slot == "membrane":
            return self.membrane is not None
        if slot == "substrate":
            return self.substrate is not None
        if slot == "buildup_mm":
            return self.buildup_mm is not None
        return False

    def flags(self) -> list[float]:
        return [float(x) for x in (bool(self.codes or self.items), bool(self.matnos), self.membrane is not None,
                                   self.membrane_thickness_mm is not None, self.substrate is not None,
                                   self.buildup_mm is not None, self.board is not None, bool(self.systems))]

    def as_dict(self) -> dict:
        return asdict(self)


FLAG_NAMES = ["product_code", "matno", "membrane", "membrane_thickness", "substrate", "buildup_mm", "board", "system"]


# ------------------------------------------------------------------ registry lists (cached)

@lru_cache(maxsize=1)
def _registry():
    from ..registry import tools as T
    alias = T._alias_map()
    codes = T.product_codes()
    products = []
    for r in T.q("SELECT DISTINCT membrane_product FROM pullthrough WHERE membrane_product IS NOT NULL"):
        w = re.split(r"[\s,]", r["membrane_product"].strip())[0].lower()
        if len(w) >= 5 and w.isascii() and not re.search(r"\d", w):
            products.append(w)
    boards = dict(T.BOARDS)
    return alias, codes, sorted(set(products), key=len, reverse=True), boards


@lru_cache(maxsize=1)
def _families() -> dict[str, str]:
    from ..registry import tools as T
    fam = {r["code"]: r["family"] for r in T.q("SELECT code, family FROM product")}
    for r in T.q("SELECT DISTINCT fastener FROM system_matrix"):  # fasteners known only from the system matrix
        fam.setdefault(r["fastener"], "fastener")
    return fam


def _family(code: str) -> str | None:
    return _families().get(code)


def _tokens(question: str) -> list[str]:
    t = nfkc(question)
    t = re.sub(r"(?<=\d)\s*[xX\*×]\s*(?=\d)", "×", t)
    return [x.strip(".,;:!?()[]\"'«»‹›") for x in t.split()]


def _codes(question: str, alias, codes) -> tuple[list[str], list[str], set[int]]:
    """Registry codes / items in the question and the token indices they consumed (longest span first)."""
    from ..registry import tools as T
    toks = _tokens(question)
    found_c, found_i, used = [], [], set()
    i, n = 0, len(toks)
    while i < n:
        hit = None
        for span in (3, 2, 1):
            if i + span > n:
                continue
            k = code_key(" ".join(toks[i:i + span]))
            if k and k in alias:
                hit = (span, alias[k])
                break
            base = T._item_base(k) if k else None
            if base:
                hit = (span, (base, "code"))
                break
        if hit:
            span, (target, kind) = hit
            if kind == "item":
                found_i.append(target)
                c = T.q("SELECT code FROM variant WHERE item=?", target)
                if c:
                    found_c.append(c[0]["code"])
            else:
                found_c.append(target)
            used.update(range(i, i + span))
            i += span
            continue
        tok = toks[i]
        if re.fullmatch(r"[A-Z]{2,5}\d?", tok):  # bare family prefix ('TIA', 'DT') → unique product
            pref = [c for c in codes if code_key(c).startswith(code_key(tok)) and re.match(re.escape(tok) + r"(?:-|$|\d)", c)]
            if len(pref) == 1:
                found_c.append(pref[0])
                used.add(i)
        i += 1
    return list(dict.fromkeys(found_c)), list(dict.fromkeys(found_i)), used


def _masked(question: str, used: set[int]) -> str:
    toks = nfkc(question).split()
    toks2 = _tokens(question)
    if len(toks) != len(toks2):  # 'x' joins changed the count: fall back to the joined form
        toks = toks2
    return " ".join("‹code›" if k in used else t for k, t in enumerate(toks))


def _word_re(w: str) -> re.Pattern:
    # not glued to a preceding '-' / letter / digit (product suffix like '-PVC'), may be followed by '-Bahn' etc.
    return re.compile(r"(?<![\w\-/])" + re.escape(w) + r"(?![\w])", re.I)


def _membrane(text: str, products: list[str]) -> str | None:
    low = text.lower()
    best = None
    for typ, words in MEMBRANE_WORDS.items():
        for w in words:
            m = _word_re(w).search(low)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), typ)
    if best:
        return best[1]
    for p in products:
        if _word_re(p).search(low):
            return f"product:{p}"
    return None


def _substrate(low: str) -> str | None:
    for s, words in SUBSTRATE_WORDS_V3.items():  # aerated_concrete first: it contains 'beton' / 'concrete'
        if any(re.search(r"(?<![a-zäöüéèàùâêîôûç])" + re.escape(w), low) for w in words):
            return s
    return None


def extract(question: str) -> Slots:
    alias, codes, products, boards = _registry()
    c, it, used = _codes(question, alias, codes)
    masked = _masked(question, used)
    low = " " + norm_text(masked) + " "
    from ..registry import tools as T
    matnos = [m for m in matnos_in(question) if T.known_number(m)]
    mm = [float(x.replace(",", ".")) for x in _MM.findall(masked)]
    thk = next((v for v in mm if 0 < v <= MEMBRANE_MAX_MM), None)
    build = next((v for v in mm if v >= BUILDUP_MIN_MM), None)
    board = next((b for b, ws in boards.items() if any(w in low for w in ws)), None)
    return Slots(codes=c, items=it, matnos=matnos, membrane=_membrane(masked, products), membrane_thickness_mm=thk,
                 substrate=_substrate(low), buildup_mm=build, board=board,
                 systems=[s for s in SYSTEMS if s in low])
