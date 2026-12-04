"""Official SFS product/system renders (FR Images/Product- and system images) matched to a selection by file name.

File names encode the combination: PSI_<substrate>[_<Thick|Thin> insu]_<sleeve or plate>_<fastener>.jpg, e.g.
PSI_Concrete_Thick insu_R50_TIA-T25-6,3.jpg. A render is shown only when substrate, fastener and sleeve/plate all
match; otherwise none (never a near miss). The Thick/Thin insulation variants show the same parts: thick is
picked for build-ups from 160 mm (presentation choice only, the panel says "schematic, not to scale").
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from ..config import settings
from ..index.build import alnum_key

SUBSTRATE_FILE = {"concrete": "concrete", "steel": "steel", "timber": "timber", "aerated_concrete": "aerated concrete",
                  "critical": "critical deck"}
THICK_FROM_MM = 160


@lru_cache(maxsize=1)
def index() -> dict[str, Path]:
    """name → path; the root folder wins over the 'New folder' duplicates."""
    out: dict[str, Path] = {}
    for p in sorted(settings.raw_dir.glob("**/Product- and system images/**/PSI_*.jp*g"), key=lambda p: len(p.parts), reverse=True):
        out[p.name] = p
    return out


def _parse(name: str) -> dict:
    stem = re.sub(r"\.jpe?g$", "", name, flags=re.I)[4:]  # drop PSI_
    parts = stem.split("_")
    head = parts[0]
    m = re.match(r"(Concrete|Steel|Timber)\s+(.+)", head)  # 'Concrete ID-70x70' (missing underscore)
    if m:
        parts = [m.group(1), m.group(2)] + parts[1:]
    sub = parts[0].lower()
    insu = None
    if len(parts) > 1 and "insu" in parts[1].lower():
        insu = "thick" if "thick" in parts[1].lower() else "thin"
        parts = [parts[0]] + parts[2:]
    fast = parts[-1]
    fasteners = {alnum_key(fast.replace("(S-)", "")), alnum_key(fast.replace("(S-)", "S-"))}
    others = {alnum_key(x) for x in parts[1:-1]}
    if "IF" in parts[1:-1] and "IG-C-82x40" in parts:  # 'IF_IG-C-82x40' = IF/IG-C-82×40
        others.add(alnum_key("IF/IG-C-82x40"))
    return {"substrate": sub, "insu": insu, "fasteners": fasteners, "others": others}


def _sleeve_keys(sleeve: str | None) -> set[str]:
    keys: set[str] = set()
    for one in re.split(r"\s*[,/]\s*|\s+or\s+", sleeve or ""):  # combination tables list 'RP50n, RP75n'
        if not one:
            continue
        k = alnum_key(one)
        keys |= {k, k.rstrip("n")}
        m = re.match(r"rp(\d+)n?$", k)
        if m:  # the renders write RP50n as R50 or RP50
            keys |= {f"r{m.group(1)}", f"rp{m.group(1)}"}
    return keys


def match(substrate: str | None, fastener_item: str | None, sleeve: str | None, buildup_mm: float | None = None) -> dict | None:
    if not (substrate and fastener_item):
        return None
    fk = alnum_key(re.split(r"[×x]\d", fastener_item)[0])
    sk = _sleeve_keys(sleeve)
    want_sub = SUBSTRATE_FILE.get(substrate, substrate)
    best = None
    for name in index():
        p = _parse(name)
        if p["substrate"] != want_sub or fk not in p["fasteners"] or not (sk & p["others"]):
            continue
        score = 0
        if p["insu"] and buildup_mm is not None:
            score = 1 if (p["insu"] == "thick") == (buildup_mm >= THICK_FROM_MM) else 0
        if best is None or score > best[0]:
            best = (score, name, p)
    if not best:
        return None
    name, p = best[1], best[2]
    fcode = re.split(r"[×x]\d", fastener_item)[0]
    return {"name": name, "url": f"/api/fr_image/{name}",
            "caption": f"{sleeve} + {fcode} · {want_sub}" + (f" · {p['insu']} insulation" if p["insu"] else ""),
            "label": "official SFS render · schematic, not to scale"}
