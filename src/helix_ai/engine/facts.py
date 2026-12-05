"""Deterministic, cited facts per intent (System 0 + policies, SPEC §5.3, §6.3).

Each fact item: {"id": "r1", "kind": "registry"|"policy", "text": <English fact statement>, "quote": <literal source text>,
                 "doc_id", "page"}. Facts never come from a model; Apertus only words them in the user's language.
"""
from __future__ import annotations

import json
import re

from ..registry import tools as T

POLICY_FACTS = {
    "policy:price": [
        "Prices are not contained in the SFS technical document set (product sheets, catalogues, declarations of performance). "
        "The catalogues contain no prices and there is no price list in the documents.",
        "Prices and price lists are available via the SFS web shop, SAP or the SFS internal sales team (Innendienst / sales organisation).",
        "Do not state, estimate or derive any price, and do not invent a price-list file name or link.",
    ],
    "policy:ean": [
        "The documents list SFS material numbers (Material no.) but contain no EAN or GTIN codes.",
        "EAN/GTIN codes are available via the SFS web shop or SAP.",
        "Never output an EAN or GTIN.",
    ],
    "policy:design": [
        "Wind-load (wind suction) design and fastener-density calculations are not part of the technical document set.",
        "Wind-load design is done with the SFS Roof Calculator or the SFS wind-load calculation service.",
        "Do not give any load value, kN/m² value, or number of fasteners per m².",
    ],
    "policy:commercial": [
        "Delivery times, stock levels and availability are not contained in the technical documents.",
        "They are available via the SFS web shop, SAP or the SFS sales team.",
    ],
    "out_of_scope": [
        "This question is outside the scope of the SFS flat-roof fastening documentation.",
        "The documented SFS flat-roof range covers fasteners, sleeves, stress plates and installation tools/accessories; "
        "insulation boards and waterproofing membranes are not part of the documented SFS range.",
        "Do not recommend or name any non-SFS product or brand.",
    ],
}

MISSING_LABELS = {
    "sleeve_code": "the product code of the sleeve (e.g. RP50n, FI-R-20n)",
    "fastener_code": "the product code of the fastener (e.g. BS-4,8, TIA-T25-6,3)",
    "product_code": "the product code or material number (printed on the box label)",
    "buildup_mm": "the build-up thickness / clamping length in mm",
    "substrate": "the substrate (steel, timber, concrete, aerated concrete)",
}

SUBSTRATE_EN = {"steel": "steel", "timber": "timber", "concrete": "structural concrete", "aerated_concrete": "aerated concrete",
                "critical": "critical substrates (aluminium/magnesium)", "any": "all substrates"}


PREDRILL_TXT = {"Yes": "pre-drilling of the cover board required", "Yes*": "pre-drilling recommended (*)",
                "No": "no pre-drilling required", "No*": "no pre-drilling required (*)",
                "N/A": "not applicable (possible incompatibility between board and fastening system)"}


CATALOGUE_Q = re.compile(r"(katalog|catalog|catalogue|catalogo)", re.I)
SHEET_Q = re.compile(r"(material\s*-?\s*n|mat\.?\s*-?\s*n|materiale|matériel|produktdatenblatt|product ?sheet|fiche produit|scheda prodotto)", re.I)


def number_type_asked(question: str) -> str:
    """'catalogue' (Art.-Nr. from a catalogue), 'sheet' (product-sheet Mat.-Nr.) or 'unclear' (→ sheet + mention catalogue)."""
    if CATALOGUE_Q.search(question):
        return "catalogue"
    if SHEET_Q.search(question):
        return "sheet"
    return "unclear"


def catalogue_facts(fb: "FactBook", v: dict, asked: str) -> None:
    """Catalogue Art.-Nr. of an item, when it differs from the product-sheet Mat.-Nr. (or the catalogue was asked for)."""
    if asked == "sheet":
        return
    for c in T.catalogue_numbers(v["item"]):
        if c["number"] == v.get("mat_no") and asked != "catalogue":
            continue
        same = " (same as the product-sheet material no.)" if c["number"] == v.get("mat_no") else \
            f" (the product-sheet material no. is {v['mat_no']})" if v.get("mat_no") else ""
        fb.add(f"In the catalogue {c['catalogue']} (p. {c['src_page']}) {v['item']} is listed under article no. (Art.-Nr.) "
               f"{c['number']}{same}.", {"doc_id": c["src_doc"], "page": c["src_page"], "quote": c["row_text"]})
        fb.data.setdefault("catalogue_numbers", []).append({k: c[k] for k in ("number", "item", "catalogue", "src_doc", "src_page")})
        if asked != "catalogue":
            break  # one mention is enough


def same_number_catalogue(number: str, item: str, lang: str | None) -> dict | None:
    """The catalogue row that lists `item` under `number` (same as its product-sheet Mat.-Nr.), preferring the
    catalogue in the question's language, else the German one."""
    rows = [c for c in T.q("SELECT * FROM matno WHERE item=? AND number=? AND kind='catalogue_artno' ORDER BY src_page",
                           item, str(number))]
    if not rows:
        return None
    want = (lang or "").upper()
    return next((r for r in rows if r["lang"] == want), None) or next((r for r in rows if r["lang"] == "DE"), rows[0])


def question_l(route) -> str:
    return (route.ent.get("_question") or "").lower()


class FactBook:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.viz: dict = {"type": "none"}
        self.outcome: str | None = None  # fixed outcome for deterministic intents
        self.data: dict = {}

    def add(self, text: str, cit: dict | None = None, kind: str = "registry") -> str:
        fid = f"r{len(self.items) + 1}"
        self.items.append({"id": fid, "kind": kind, "text": text, "quote": (cit or {}).get("quote"),
                           "doc_id": (cit or {}).get("doc_id"), "page": (cit or {}).get("page")})
        return fid


def _fmt_len(x: float | None) -> str:
    if x is None:
        return "?"
    return str(int(x)) if float(x).is_integer() else str(x).replace(".", ",")


def _pu_groups(rows: list[dict]) -> list[tuple[float, float, int]]:
    groups = []
    for r in rows:
        if r["length_mm"] is None or r["packing_unit"] is None:
            continue
        if groups and groups[-1][2] == r["packing_unit"]:
            groups[-1] = (groups[-1][0], r["length_mm"], r["packing_unit"])
        else:
            groups.append((r["length_mm"], r["length_mm"], r["packing_unit"]))
    return groups


def range_facts(fb: FactBook, code: str, highlight: list[str] | None = None, wanted_mm: list[float] | None = None,
                asked: str = "unclear") -> None:
    vs = T.variants_raw(code)
    if not vs:
        return
    c0 = {"doc_id": vs[0]["src_doc"], "page": vs[0]["src_page"], "quote": vs[0]["row_text"]}
    lens = [v for v in vs if v["length_mm"] is not None]
    if lens:
        lo, hi = lens[0], lens[-1]
        fb.add(f"{code} is documented in {len(lens)} lengths from {_fmt_len(lo['length_mm'])} mm ({lo['item']}) "
               f"to {_fmt_len(hi['length_mm'])} mm ({hi['item']}). Shortest: {lo['item']}, material no. {lo['mat_no']}. "
               f"Longest: {hi['item']}, material no. {hi['mat_no']}, packing unit {hi['packing_unit']} pieces.",
               {"doc_id": hi["src_doc"], "page": hi["src_page"], "quote": hi["row_text"]})
        groups = _pu_groups(lens)
        if len(groups) > 1 or groups:
            txt = "; ".join(f"{g[2]} pieces for {_fmt_len(g[0])}–{_fmt_len(g[1])} mm" if g[0] != g[1]
                            else f"{g[2]} pieces for {_fmt_len(g[0])} mm" for g in groups)
            fb.add(f"Packing units (PU) of {code}: {txt}.", c0)
        fb.add(f"Complete range of {code} (item: material no., PU): " +
               "; ".join(f"{v['item']}: {v['mat_no']}, PU {v['packing_unit']}" for v in lens), c0, kind="table")
    else:
        fb.add(f"Items of {code}: " + "; ".join(
            f"{v['item']}: material no. {v['mat_no']}, PU {v['packing_unit']}" +
            (f", {v['description']}" if v.get("description") else "") + (f", colour {v['colour']}" if v.get("colour") else "") +
            (" (discontinued)" if v.get("discontinued") else "") for v in vs), c0, kind="table")
    for it in highlight or []:
        v = next((x for x in vs if x["item"] == it), None)
        if v:
            fb.add(f"{v['item']}: material no. {v['mat_no']}"
                   + (f", length {_fmt_len(v['length_mm'])} mm" if v["length_mm"] is not None else "")
                   + f", packing unit {v['packing_unit']} pieces"
                   + (" (discontinued)" if v.get("discontinued") else "") + ".",
                   {"doc_id": v["src_doc"], "page": v["src_page"], "quote": v["row_text"]})
            catalogue_facts(fb, v, asked)
    for mm in wanted_mm or []:
        v = next((x for x in lens if x["length_mm"] == mm), None)
        if v and v["item"] not in (highlight or []):
            fb.add(f"{v['item']} ({_fmt_len(mm)} mm): material no. {v['mat_no']}, packing unit {v['packing_unit']} pieces.",
                   {"doc_id": v["src_doc"], "page": v["src_page"], "quote": v["row_text"]})
            catalogue_facts(fb, v, asked)
    fb.viz = {"type": "product_table", "keys": [code], "highlight": list(highlight or []) +
              [v["item"] for v in lens if v["length_mm"] in (wanted_mm or [])]}
    fb.data["variants"] = vs


FLAT_ROOF = re.compile(r"flachdach|flat[- ]?roof|toit[- ]plat|toiture[- ]plate|tetto piano|copertura piana", re.I)


def build(route) -> FactBook:
    fb = FactBook()
    e = route.ent
    intent = route.intent
    codes = e["codes"]

    if intent in POLICY_FACTS:
        for t in POLICY_FACTS[intent]:
            fb.add(t, kind="policy")
        fb.outcome = "no_answer"
        fb.viz = {"type": "not_documented", "policy": intent}
        if intent == "out_of_scope":  # the scope statement comes from the System and Product Overview, so cite it
            ov = T.q("SELECT DISTINCT src_doc, src_page FROM system_matrix ORDER BY src_page LIMIT 1")
            if ov:
                fb.add("The System and Product Overview lists the SFS system components: fasteners, sleeves and stress plates.",
                       {"doc_id": ov[0]["src_doc"], "page": ov[0]["src_page"], "quote": "Stress plate"})
        if intent in ("policy:price", "policy:ean", "policy:commercial"):
            for it in e["items"]:
                v = T.exists(it)["data"].get("variant")
                if v:
                    fb.add(f"{v['item']} has material no. {v['mat_no']} (packing unit {v['packing_unit']} pieces); "
                           f"this material number can be used to look it up in the web shop/SAP.",
                           {"doc_id": v["src_doc"], "page": v["src_page"], "quote": v["row_text"]})
                    fb.viz["item"] = v["item"]
        return fb

    if intent == "clarify":
        fb.outcome = "clarify"
        need = [MISSING_LABELS.get(m, m) for m in route.missing]
        fb.add("The question cannot be answered reliably without: " + "; ".join(need) +
               ". Ask for exactly this information; do not guess a product or a combination.", kind="policy")
        if "sleeve_code" in route.missing and "fastener_code" in route.missing:
            fb.add("Compatibility between a sleeve and a fastener is documented per product in the combination tables "
                   "and 'Products to combine with' sections of the product sheets.", kind="policy")
        fb.viz = {"type": "checklist", "missing": route.missing}
        return fb

    if intent == "false_premise":
        fb.outcome = "no_answer"
        for m in e["missing_items"]:
            ex = T.exists(m["asked"])
            d = ex["data"]
            if not d.get("code"):
                continue
            lo, hi = d.get("shortest"), d.get("longest")
            fb.add(f"{m['asked']} does not exist: {_fmt_len(m['length_mm'])} mm is not a documented length of {d['code']}. "
                   f"Documented lengths: {', '.join(_fmt_len(x) for x in d['available_lengths_mm'])} mm.",
                   {"doc_id": hi["src_doc"], "page": hi["src_page"], "quote": hi["row_text"]} if hi else None)
            case, alts = T.length_alternatives(d["code"], m["length_mm"])
            label = {"above": "The longest documented item (nearest to the asked length) is",
                     "below": "The shortest documented item (nearest to the asked length) is",
                     "inside": "The nearest documented length is", "tie": "Equally near documented length:"}
            for n in alts:
                fb.add(f"{label[case]} {n['item']}, material no. {n['mat_no']} (packing unit {n['packing_unit']} pieces).",
                       {"doc_id": n["src_doc"], "page": n["src_page"], "quote": n["row_text"]})
            if hi and case != "above":
                fb.add(f"The longest documented item is {hi['item']}, material no. {hi['mat_no']}.",
                       {"doc_id": hi["src_doc"], "page": hi["src_page"], "quote": hi["row_text"]})
            fb.add("Do not give a material number for the non-existent item.", kind="policy")
            fb.viz = {"type": "product_table", "keys": [d["code"]], "ghost": m["asked"], "ghost_length": m["length_mm"],
                      "highlight": [hi["item"]] if hi else []}
            fb.data["variants"] = T.variants_raw(d["code"])
        for mn in e.get("unknown_matnos", []):
            fb.add(f"Material number {mn} does not appear in any product range table of the documents.", kind="policy")
            fb.viz = {"type": "not_documented", "policy": "unknown_matno"}
        return fb

    if intent == "predrill":
        board = e["board"]
        system = e["systems"][0] if e["systems"] else None
        roof = bool(re.search(r"dachplatte|roof ?board|panneau de toiture|pannello di copertura|unterkonstruktion", question_l(route)))
        thk = next((v for v in e["mm_values"] if v < 40), None)
        d = T.predrill(board, system, thk, roof_board=roof)["data"]
        rows = d["rows"] if d["matched"] else d["all_rows"]
        if thk is not None and not d["matched"]:
            fb.add(f"{_fmt_len(thk)} mm is not a documented board thickness for {board}; documented: "
                   f"{', '.join(d['documented_thicknesses'])}.", kind="registry")
        groups: dict = {}
        for r in rows:
            k = (r["system"], r["system_type"], r["cover_board"], r["roof_board"], r["membrane"], r["src_doc"], r["src_page"])
            groups.setdefault(k, {}).setdefault(r["value"], []).append(r["fastener_material"])
            if r["note"]:
                fb.data.setdefault("predrill_notes", set()).add(r["note"])
        for (sysn, stype, cov, roofb, mem, doc, page), vals in groups.items():
            parts = [f"{PREDRILL_TXT.get(v, v)} ({' and '.join(sorted(set(m)))} fasteners)" for v, m in vals.items()] \
                if len(vals) > 1 else [PREDRILL_TXT.get(next(iter(vals)), next(iter(vals)))]
            fb.add(f"{board}, cover board {cov}, roof board {roofb if roofb and roofb != '-' else 'none'}, "
                   f"{sysn}® {stype}, {mem} membrane: " + "; ".join(parts) + ".",
                   {"doc_id": doc, "page": page, "quote": "Requirement for pre-drilling"})
        for n in sorted(fb.data.get("predrill_notes", [])):
            fb.add(f"Note marked * in the table: {n}", kind="registry")
        if not system:
            fb.add("The requirement differs per fastening system (isofast, isotak, isoweld); name the system if it is not given.",
                   kind="policy")
        fb.data.pop("predrill_notes", None)
        fb.viz = {"type": "predrill_table", "board": board, "system": system, "thickness": thk, "matched": d["matched"]}
        fb.data["predrill_rows"] = rows
        fb.outcome = "answer"
        return fb

    if intent == "lookup_matno":
        for mn in e["matnos"]:
            hits = T.lookup_matno(mn)["data"]
            for v in hits:
                p = T.q("SELECT family FROM product WHERE code=?", v["code"])
                fam = (p[0]["family"] if p else "").replace("_", " ")
                desc = (f"{v['item']} ({fam} {v['code']}" + (f", length {_fmt_len(v['length_mm'])} mm" if v.get("length_mm") else "")
                        + (f", packing unit {v['packing_unit']} pieces" if v.get("packing_unit") else "") + ")")
                if v["kind"] == "sheet_matno":
                    fb.add(f"Material no. {mn} (product-sheet Mat.-Nr.) is {desc}.",
                           {"doc_id": v["src_doc"], "page": v["src_page"], "quote": v["row_text"]})
                elif any(h["kind"] == "sheet_matno" and h["item"] == v["item"] for h in hits):
                    # the catalogue uses the same number: name the catalogue row too, so it can be cited (dev FS-X06:
                    # the reviewer cites the catalogue page); one catalogue, the question's language first
                    if any(f["text"].startswith(f"The catalogue") and v["item"] in f["text"] for f in fb.items):
                        continue
                    cat = same_number_catalogue(mn, v["item"], route.lang)
                    if cat:
                        fb.add(f"The catalogue {cat['catalogue']} (p. {cat['src_page']}) lists {v['item']} under the same "
                               f"number {mn} (Art.-Nr.); catalogue row: {cat['row_text']}.",
                               {"doc_id": cat["src_doc"], "page": cat["src_page"], "quote": cat["row_text"]})
                    continue
                else:
                    fb.add(f"{mn} is the catalogue article no. (Art.-Nr.) of {desc} in {v['catalogue']} (p. {v['num_page']})"
                           + (f"; the product-sheet material no. of {v['item']} is {v['mat_no']}" if v.get("mat_no") else "") + ".",
                           {"doc_id": v["num_doc"], "page": v["num_page"], "quote": v["num_row_text"]})
                fb.viz = {"type": "product_table", "keys": [v["code"]], "highlight": [v["item"]]}
                fb.data["variants"] = T.variants_raw(v["code"])
                fb.data.setdefault("matno_hits", []).append({k: v.get(k) for k in ("number", "kind", "item", "code", "catalogue")})
        fb.outcome = "answer"
        return fb

    if intent == "lookup":
        for c in codes[:2]:
            range_facts(fb, c, e["items"], [m for m in e["mm_values"] if m >= 10], number_type_asked(question_l(route)))
        fb.outcome = "answer"
        return fb

    if intent == "install":
        c = codes[0]
        sub = e["substrate"]
        rows = T.install_params(c, sub)["data"]
        subs = T.lookup_code(c)["data"]["substrates"]
        for r in rows:
            label = {"rpm_range": f"Setting speed in {SUBSTRATE_EN.get(r['substrate'], r['substrate'])}: {r['value']} rpm",
                     "tool_min_W": f"Cable (corded) screwdriver: min. {r['value']} W",
                     "battery_min_V": f"Battery screwdriver: min. {r['value']} V",
                     "battery_min_Ah": f"Battery: min. {r['value']} Ah",
                     "no_impact_tool": "Do not use an impact tool (impact driver)",
                     "predrill_tool": f"Pre-drilling: {r['value']}"}.get(r["param"], f"{r['param']}: {r['value']}")
            fb.add(f"{c}: {label}.", {"doc_id": r["src_doc"], "page": r["src_page"], "quote": r["raw"]})
        if sub and subs and sub not in subs:
            fb.add(f"{c} is documented for {', '.join(SUBSTRATE_EN.get(s, s) for s in subs)} only, not for {SUBSTRATE_EN.get(sub, sub)}.",
                   kind="registry")
        fb.viz = {"type": "range_chart", "metric": "rpm", "keys": [c], "highlight_substrate": sub}
        fb.data["install"] = T.install_params(c)["data"]
        fb.outcome = "answer" if rows else None
        return fb

    if intent == "not_intended":
        c, sub = codes[0], e["substrate"]
        d = T.not_intended(c, sub)
        dd = d["data"]
        src = T.q("SELECT src_doc, src_page FROM substrate_support WHERE code=? AND source='product_sheet' LIMIT 1", c)
        cit = {"doc_id": src[0]["src_doc"], "page": src[0]["src_page"], "quote": "Substrate"} if src else None
        fb.add(f"{c} is not intended for {SUBSTRATE_EN.get(sub, sub)}: its documented substrates are "
               f"{' and '.join(SUBSTRATE_EN.get(s, s) for s in dd['documented_substrates'])}.", cit)
        ov = T.q("SELECT DISTINCT src_doc, src_page FROM system_matrix LIMIT 1")
        alts = [a for a in dd["alternatives"] if T.q("SELECT 1 FROM system_matrix WHERE fastener=? AND substrate=?", a, sub)] or dd["alternatives"]
        fb.add(f"Fasteners documented for {SUBSTRATE_EN.get(sub, sub)} in the System and Product Overview: {', '.join(alts)}.",
               {"doc_id": ov[0]["src_doc"], "page": ov[0]["src_page"], "quote": alts[0] if alts else None} if ov else None)
        fb.add(f"No values (e.g. pull-out / tensile values) for {c} in {SUBSTRATE_EN.get(sub, sub)} are documented; do not give any.",
               kind="policy")
        fb.outcome = "no_answer"
        fb.viz = {"type": "compat_matrix", "keys": [c] + alts, "substrates": ["steel", "timber", "concrete", "aerated_concrete"],
                  "highlight": {"code": c, "substrate": sub}}
        return fb

    if intent == "select":
        sub = e["substrate"]
        mm = max(v for v in e["mm_values"] if v >= 20)
        fcode = codes[0] if codes and T.q("SELECT 1 FROM combo c JOIN variant v ON v.item=c.fastener_item WHERE v.code=?", codes[0]) else None
        sleeve = next((c for c in codes if T.q("SELECT family FROM product WHERE code=? AND family='sleeve'", c)), None)
        sel = T.select_for_buildup(sub, mm, sleeve=sleeve, fastener_code=fcode)
        d = sel["data"]
        b = d["best"]
        if b:
            fb.add(f"For a build-up (clamping length) of {_fmt_len(mm)} mm on {SUBSTRATE_EN.get(sub, sub)}: fastener {b['fastener_item']} "
                   f"with sleeve {b['sleeve_type']} of length {_fmt_len(b['sleeve_length_mm'])} mm covers a clamping length of "
                   f"{_fmt_len(b['clamp_min_mm'])}–{_fmt_len(b['clamp_max_mm'])} mm.",
                   {"doc_id": b["src_doc"], "page": b["src_page"], "quote": b["row_text"]})
            fb.add(f"{b['fastener_item']}: material no. {b['f_matno']}, packing unit {b['f_pu']} pieces.",
                   {"doc_id": b["f_doc"], "page": b["f_page"], "quote": b["f_row"]})
            for v in d["sleeve_items"]:
                fb.add(f"Sleeve {v['item']}: material no. {v['mat_no']}, packing unit {v['packing_unit']} pieces.",
                       {"doc_id": v["src_doc"], "page": v["src_page"], "quote": v["row_text"]})
            alts = [a for a in d["alternatives"] if a["fastener_item"] != b["fastener_item"] or a["sleeve_type"] != b["sleeve_type"]][:2]
            for a in alts:
                fb.add(f"Alternative: {a['fastener_item']} with sleeve {a['sleeve_type']} {_fmt_len(a['sleeve_length_mm'])} mm "
                       f"(clamping length {_fmt_len(a['clamp_min_mm'])}–{_fmt_len(a['clamp_max_mm'])} mm).",
                       {"doc_id": a["src_doc"], "page": a["src_page"], "quote": a["row_text"]})
            fb.outcome = "answer"
        else:
            fb.add(f"No documented fastener/sleeve combination table covers {_fmt_len(mm)} mm on {SUBSTRATE_EN.get(sub, sub)}.", kind="policy")
        for p in d["preassembled"][:3]:
            fb.add(f"Pre-assembled option {p['item']}: clamping length {_fmt_len(p['cl_min_mm'])}–{_fmt_len(p['cl_max_mm'])} mm, "
                   f"material no. {p['mat_no']}.", {"doc_id": p["src_doc"], "page": p["src_page"], "quote": p["row_text"]})
        fb.viz = {"type": "selection", "substrate": sub, "buildup_mm": mm}
        fb.data["selection"] = d
        return fb

    if intent == "pullthrough":
        mt = e["membrane"] or "PVC"
        th = next((v for v in e["mm_values"] if v < 10), None)
        pt = T.pullthrough(mt, th)
        d = pt["data"]
        did = T.q("SELECT doc_id FROM doc WHERE doc_type='pullthrough_xlsx'")[0]["doc_id"]
        if d["tested"]:
            rows = d["rows"]
            fb.add(f"isoweld pull-through values for {mt} {_fmt_len(th)} mm membranes are documented for {len(rows)} products: " +
                   "; ".join(f"{r['membrane_product']} ({r['oem']}): design value {round(r['design_value_n'])} N, "
                             f"limited design value {round(r['limited_value_n'])} N" for r in rows[:6]),
                   {"doc_id": did, "page": 1, "quote": rows[0]["membrane_product"]})
            fb.add("The design values in the Roof Calculator can differ from this table; the Roof Calculator values are the ones to be used for design.",
                   {"doc_id": did, "page": 1, "quote": "The design values in the Roof Calculator can differ"})
            fb.outcome = "answer"
        else:
            fb.add(f"The isoweld pull-through table contains no {mt} membrane of {_fmt_len(th)} mm thickness. "
                   f"{mt} membranes were tested in thicknesses of {', '.join(_fmt_len(x) for x in d['tested_thicknesses_mm'])} mm only.",
                   {"doc_id": did, "page": 1, "quote": "Membrane Thickness"})
            fb.add("Do not extrapolate a value. A pull-through test for the specific membrane can be requested from SFS.", kind="policy")
            fb.outcome = "no_answer"
        fb.viz = {"type": "range_chart", "metric": "pullthrough", "membrane": mt, "thickness": th,
                  "tested": d["tested_thicknesses_mm"]}
        fb.data["pullthrough"] = T.q("SELECT membrane_type, thickness_mm, membrane_product, design_value_n, limited_value_n "
                                     "FROM pullthrough WHERE membrane_type=?", mt)
        return fb

    if intent == "same_material":
        c = codes[0]
        d = T.same_material(c)
        dd = d["data"]
        if dd["material"]:
            fb.add(f"{c} material: {dd['material']}" + (f", corrosion protection {dd['coating']}" if dd["coating"] else "") + ".",
                   d["citations"][0])
            fb.add(f"Products with the same material{' and corrosion protection' if dd['coating'] else ''}: {', '.join(dd['codes'])}.",
                   d["citations"][1] if len(d["citations"]) > 1 else d["citations"][0])
            fb.outcome = "answer"
        fb.viz = {"type": "comparison", "keys": [c] + dd["codes"][:8], "attr": "material"}
        return fb

    if intent == "by_substrate":
        sub = e["substrate"]
        d = T.by_substrate(sub)
        ov = d["data"]["by_source"]["overview"]
        cat = [c for c in d["data"]["by_source"].get("catalogue", []) if c not in ov]
        ps = [c for c in d["data"]["by_source"]["product_sheet"] if c not in ov and c not in cat]
        if FLAT_ROOF.search(e.get("_question") or "") and (ov or cat):
            ps = []  # a flat-roof question: only what the overview / flat-roof catalogue lists (dev FS-X07: DT-14-4,8)
        ovd = T.q("SELECT DISTINCT src_doc, src_page FROM system_matrix LIMIT 1")
        if ov:
            fb.add(f"Fasteners documented for {SUBSTRATE_EN.get(sub, sub)} in the System and Product Overview: {', '.join(ov)}.",
                   {"doc_id": ovd[0]["src_doc"], "page": ovd[0]["src_page"], "quote": ov[0]} if ovd else None)
        if cat:
            cd = T.q("SELECT DISTINCT src_doc, src_page FROM substrate_support WHERE source='catalogue' AND substrate=? LIMIT 1", sub)
            fb.add(f"Further fasteners listed for {SUBSTRATE_EN.get(sub, sub)} in the Flachdach-Katalog 2025 product index: {', '.join(cat)}.",
                   {"doc_id": cd[0]["src_doc"], "page": cd[0]["src_page"], "quote": cat[0]} if cd else None)
        for c in ps:  # each product-sheet-only product cites its own sheet
            r = T.q("SELECT src_doc, src_page FROM substrate_support WHERE code=? AND substrate=? AND source='product_sheet' LIMIT 1", c, sub)
            fb.add(f"The product sheet of {c} lists {SUBSTRATE_EN.get(sub, sub)} as substrate.",
                   {"doc_id": r[0]["src_doc"], "page": r[0]["src_page"], "quote": c} if r else None)
        fb.add("The list covers the product sheets, the overview and the catalogue in the document set and may not be the complete sales range.",
               kind="policy")
        fb.outcome = "answer"
        fb.viz = {"type": "compat_matrix", "keys": ov + cat + ps, "substrates": ["steel", "timber", "concrete", "aerated_concrete"],
                  "highlight": {"substrate": sub}}
        return fb

    if intent == "compare" and e["systems"]:
        mx = T.q("SELECT DISTINCT system, system_type, subsystem, component_type, component, src_doc, src_page FROM system_matrix")
        for s in e["systems"]:
            rows = [r for r in mx if r["system"] == s]
            if not rows:
                continue
            subs = {}
            for r in rows:
                subs.setdefault(r["subsystem"], []).append(f"{r['component_type']}: {r['component']}")
            desc = "; ".join(f"{k} ({', '.join(dict.fromkeys(v))})" for k, v in subs.items())
            fb.add(f"{s}® is a {rows[0]['system_type'].lower()} — {desc}.",
                   {"doc_id": rows[0]["src_doc"], "page": rows[0]["src_page"], "quote": rows[0]["system_type"]})
        fb.viz = {"type": "comparison", "systems": e["systems"]}
        fb.outcome = None  # let the model decide; facts + retrieved pages
        return fb

    if intent == "combinations" and codes:
        c = codes[0]
        cm = T.combinations(c)["data"]
        cw = [r for r in cm["combine_with"] if r["code"] == c]
        if cw:
            fb.add(f"Products to combine with {c} (product sheet): {', '.join(dict.fromkeys(r['other'] for r in cw))}.",
                   {"doc_id": cw[0]["src_doc"], "page": cw[0]["src_page"], "quote": cw[0]["other"]})
        mx = [r for r in cm["matrix"] if r["fastener"] == c]
        if mx:
            fb.add(f"Recommended combinations for {c} in the System and Product Overview: " +
                   "; ".join(f"{r['component']} ({r['system']}, {r['substrate']})" for r in mx[:12]) + ".",
                   {"doc_id": mx[0]["src_doc"], "page": mx[0]["src_page"], "quote": c})
        fb.viz = {"type": "compat_matrix", "keys": [c], "mode": "combinations"}
        return fb

    # open question / lookup of a product without specific ask: product summary facts
    for c in codes[:2]:
        d = T.lookup_code(c)["data"]
        p = d["product"]
        if p:
            fb.add(f"{c}: {p['family'].replace('_', ' ')}"
                   + (f", material {p['material']}" if p["material"] else "")
                   + (f", corrosion protection {p['coating']}" if p["coating"] else "")
                   + (f"; documented substrates: {', '.join(SUBSTRATE_EN.get(s, s) for s in d['substrates'])}" if d["substrates"] else "")
                   + (f"; lengths {_fmt_len(d['length_range_mm'][0])}–{_fmt_len(d['length_range_mm'][1])} mm" if d["length_range_mm"] else "")
                   + ".", {"doc_id": p["src_doc"], "page": 1, "quote": c})
        if fb.viz["type"] == "none" and T.variants_raw(c):
            fb.viz = {"type": "product_table", "keys": [c], "highlight": e["items"]}
            fb.data["variants"] = T.variants_raw(c)
    return fb


def catalogue_rows_from_evidence(fb: FactBook, pages: list[dict], lang: str | None, max_pages: int = 3,
                                 max_facts: int = 3) -> int:
    """Open questions (dev FS-X05 type): when a top evidence page is about one to three specific items (e.g. a
    catalogue product page for IF/IG-C-82×40), add each item's catalogue row (Art.-Nr., VPE, page) as a registry fact,
    so the answer can state them and the catalogue page is a citation candidate. Returns the number of facts added."""
    from .auditor import _catalogue_pu
    from .verify import CODE_RE
    added = 0
    have = " ".join(f["text"] for f in fb.items)
    for p in pages[:max_pages]:
        if p.get("doc_type") not in ("catalogue", "product_sheet"):
            continue  # FR Infos / manuals mention items in passing
        items = list(dict.fromkeys(m.group(0) for m in CODE_RE.finditer(p.get("plain") or p.get("text") or "")
                                   if "×" in m.group(0) or "x" in m.group(0)))
        rows = [c for it in items for c in T.catalogue_numbers(it.replace("x", "×"))]
        if not rows or len({r["item"] for r in rows}) > 3:
            continue  # a selection table with many items: not about one product
        want = (lang or "").upper()
        for item in dict.fromkeys(r["item"] for r in rows):
            if item in have or added >= max_facts:
                continue
            cands = [r for r in rows if r["item"] == item]
            r = next((c for c in cands if c["lang"] == want), None) or next((c for c in cands if c["lang"] == "DE"), cands[0])
            pu = _catalogue_pu(r["row_text"], r["number"], (r["lang"] or "").lower())
            fb.add(f"In the catalogue {r['catalogue']} (p. {r['src_page']}) {item} is listed under article no. (Art.-Nr.) "
                   f"{r['number']}" + (f", packing unit (VPE) {pu} pieces" if pu else "") + ".",
                   {"doc_id": r["src_doc"], "page": r["src_page"], "quote": r["row_text"]})
            have += " " + item
            added += 1
    return added
