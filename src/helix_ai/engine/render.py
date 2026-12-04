"""Render (SPEC §6.7): SFS reviewed-answer text format, voice line, and visualisation data (registry values only)."""
from __future__ import annotations

import json
import re

from ..normalize import swiss_spelling
from ..registry import tools as T
from . import fr_images as FRI

LABELS = {
    "de": {"src": "Quellen", "conf": "KI Konfidenz", "high": "Hoch", "medium": "Mittel", "low": "Niedrig", "dash": "Details auf dem Dashboard."},
    "en": {"src": "Sources", "conf": "AI Confidence", "high": "High", "medium": "Medium", "low": "Low", "dash": "Details on the dashboard."},
    "fr": {"src": "Sources", "conf": "Confiance IA", "high": "élevée", "medium": "moyenne", "low": "faible", "dash": "Détails sur le tableau de bord."},
    "it": {"src": "Fonti", "conf": "Confidenza IA", "high": "alta", "medium": "media", "low": "bassa", "dash": "Dettagli sulla dashboard."},
}


def confidence_label(conf: str, lang: str) -> str:
    L = LABELS.get(lang, LABELS["en"])
    sep = " : " if lang == "fr" else ": "
    return f"{L['conf']}{sep}{L.get(conf, conf)}"


def sfs_text(answer: str, citations: list[dict], follow_up: str | None, conf: str, lang: str) -> str:
    L = LABELS.get(lang, LABELS["en"])
    parts = [answer.strip()]
    if citations:
        parts.append("")
        parts.append(f"{L['src']}: " + "; ".join(dict.fromkeys(c["citation"] for c in citations)))
    if follow_up:
        parts.append(follow_up.strip())
    parts.append(confidence_label(conf, lang))
    t = "\n".join(parts)
    return swiss_spelling(t) if lang == "de" else t


def voice_line(answer: str, lang: str) -> str:
    s = re.split(r"(?<=[.!?])\s+", answer.strip())
    line = " ".join(s[:2])
    line = re.sub(r"\s*\([^)]*\)", "", line)  # no citations / parentheticals in speech
    return f"{line} {LABELS.get(lang, LABELS['en'])['dash']}".strip()


# ------------------------------------------------------------------ visualisation data (registry only)

def _src(r: dict) -> dict:
    return {"doc_id": r.get("src_doc"), "page": r.get("src_page")}


ASK_BACK = {  # the checklist's ask-back questions, in the user's language
    "sleeve_code": {"de": "Welche Tülle (Produktcode) verwenden Sie?", "en": "Which sleeve (product code) do you use?",
                    "fr": "Quelle douille (code produit) utilisez-vous ?", "it": "Quale bussola (codice prodotto) utilizza?"},
    "fastener_code": {"de": "Welche Schraube (Produktcode) verwenden Sie?", "en": "Which fastener (product code) do you use?",
                      "fr": "Quelle vis (code produit) utilisez-vous ?", "it": "Quale vite (codice prodotto) utilizza?"},
    "product_code": {"de": "Welcher Produktcode oder welche Materialnummer steht auf dem Etikett?",
                     "en": "Which product code or material number is on the box label?",
                     "fr": "Quel code produit ou numéro d'article figure sur l'étiquette ?",
                     "it": "Quale codice prodotto o numero di materiale è sull'etichetta?"},
    "buildup_mm": {"de": "Wie dick ist der Dachaufbau (Klemmlänge) in mm?", "en": "How thick is the roof build-up (clamping length) in mm?",
                   "fr": "Quelle est l'épaisseur du complexe (longueur de serrage) en mm ?",
                   "it": "Qual è lo spessore del pacchetto (lunghezza di serraggio) in mm?"},
    "substrate": {"de": "Auf welchem Untergrund wird befestigt?", "en": "Which substrate do you fasten into?",
                  "fr": "Sur quel support fixez-vous ?", "it": "Su quale supporto si fissa?"},
    "membrane": {"de": "Welche Dachbahn (Typ und Dicke)?", "en": "Which membrane (type and thickness)?",
                 "fr": "Quelle membrane (type et épaisseur) ?", "it": "Quale membrana (tipo e spessore)?"},
}


def viz_data(viz: dict, fb_data: dict, route) -> dict:
    t = viz.get("type")
    if t == "product_table":
        rows = fb_data.get("variants") or (T.variants_raw(viz["keys"][0]) if viz.get("keys") else [])
        items = [r["item"] for r in rows]
        art: dict[str, list] = {}
        if items:  # catalogue Art.-Nr. per item, each with its own catalogue page (may differ from the sheet Mat.-Nr.)
            qm = ",".join("?" * len(items))
            for a in T.q(f"SELECT item, number, catalogue, src_doc, src_page FROM matno WHERE kind='catalogue_artno' "
                         f"AND item IN ({qm}) ORDER BY catalogue", *items):
                if all((x["number"], x["catalogue"]) != (a["number"], a["catalogue"]) for x in art.get(a["item"], [])):
                    art.setdefault(a["item"], []).append({"number": a["number"], "catalogue": a["catalogue"], **_src(a)})
        out = [{"item": r["item"], "length_mm": r["length_mm"], "tl_mm": r.get("tl_mm"), "packing_unit": r["packing_unit"],
                "mat_no": r["mat_no"], "art_nos": art.get(r["item"], []), "cl_min_mm": r.get("cl_min_mm"),
                "cl_max_mm": r.get("cl_max_mm"), "description": r.get("description"), "colour": r.get("colour"),
                "discontinued": bool(r.get("discontinued")), **_src(r)} for r in rows]
        asked = [h["number"] for h in fb_data.get("matno_hits", [])] + list(getattr(route, "ent", {}).get("matnos", []) if route else [])
        return {"code": (viz.get("keys") or [None])[0], "rows": out, "highlight": viz.get("highlight", []),
                "ghost": viz.get("ghost"), "ghost_length": viz.get("ghost_length"),
                "asked_numbers": list(dict.fromkeys(asked)),
                "has_clamp": any(r["cl_min_mm"] is not None and r["cl_max_mm"] is not None for r in out)}
    if t == "compat_matrix" and viz.get("mode") == "combinations":
        c = (viz.get("keys") or [None])[0]
        cm = T.combinations(c)["data"] if c else {"combine_with": [], "matrix": []}
        mx = [r for r in cm["matrix"] if r["fastener"] == c]
        subs = list(dict.fromkeys(r["substrate"] for r in mx))
        comps = list(dict.fromkeys(r["component"] for r in mx))
        cells = [{"code": k, "substrate": s_, "status": "documented" if hit else "not_documented", **(_src(hit[0]) if hit else {"doc_id": None, "page": None})}
                 for k in comps for s_ in subs for hit in [[r for r in mx if r["component"] == k and r["substrate"] == s_]]]
        return {"mode": "combinations", "fastener": c, "codes": comps, "substrates": subs, "cells": cells,
                "combine_with": [{"code": r["other"], "description": r.get("description"), **_src(r)}
                                 for r in cm["combine_with"] if r["code"] == c]}
    if t == "compat_matrix":
        keys = viz.get("keys") or []
        subs = viz.get("substrates") or ["steel", "timber", "concrete", "aerated_concrete"]
        cells = []
        for k in keys:
            ss = T.q("SELECT substrate, source, src_doc, src_page FROM substrate_support WHERE code=?", k)
            sheet = [x for x in ss if x["source"] == "product_sheet"]
            for s_ in subs:
                hit = [x for x in ss if x["substrate"] == s_]
                if hit:  # prefer the product sheet as the cell's source
                    hit.sort(key=lambda x: x["source"] != "product_sheet")
                    cells.append({"code": k, "substrate": s_, "status": "documented", "via": hit[0]["source"], **_src(hit[0])})
                elif sheet:  # the product sheet lists its substrates and this one is not among them
                    cells.append({"code": k, "substrate": s_, "status": "not_intended", "via": "product_sheet",
                                  **_src(sheet[0])})
                else:
                    cells.append({"code": k, "substrate": s_, "status": "not_documented", "doc_id": None, "page": None})
        return {"mode": "substrates", "codes": keys, "substrates": subs, "cells": cells, "highlight": viz.get("highlight")}
    if t == "selection":
        d = fb_data.get("selection") or {}
        b = d.get("best")
        pick = lambda r: {k: r.get(k) for k in ("fastener_item", "sleeve_type", "sleeve_length_mm", "clamp_min_mm",  # noqa: E731
                                                "clamp_max_mm", "src_doc", "src_page", "f_matno", "f_pu", "f_doc", "f_page")}
        return {"substrate": d.get("substrate"), "buildup_mm": d.get("buildup_mm"), "best": pick(b) if b else None,
                "sleeve_items": [{"item": v["item"], "mat_no": v["mat_no"], "packing_unit": v["packing_unit"], **_src(v)}
                                 for v in d.get("sleeve_items", [])],
                "alternatives": [pick(a) for a in d.get("alternatives", [])],
                "preassembled": [{"item": p["item"], "cl_min_mm": p["cl_min_mm"], "cl_max_mm": p["cl_max_mm"],
                                  "mat_no": p["mat_no"], **_src(p)} for p in d.get("preassembled", [])],
                "schematic": True,
                "image": FRI.match(d.get("substrate"), b["fastener_item"], b["sleeve_type"], d.get("buildup_mm")) if b else None}
    if t == "range_chart" and viz.get("metric") == "rpm":
        rows = fb_data.get("install") or []
        bars = []
        for r in rows:
            if r["param"] == "rpm_range":
                lo, hi = [int(x) for x in re.findall(r"\d+", r["value"])[:2]]
                bars.append({"label": r["substrate"], "min": lo, "max": hi, "unit": "rpm", **_src(r)})
        extra = [{"param": r["param"], "value": r["value"], "unit": r["unit"], **_src(r)} for r in rows if r["param"] != "rpm_range"]
        return {"bars": bars, "requirements": extra, "highlight": viz.get("highlight_substrate"), "code": (viz.get("keys") or [None])[0]}
    if t == "range_chart" and viz.get("metric") == "pullthrough":
        mt = viz.get("membrane")
        rows = T.q("SELECT membrane_product, oem, thickness_mm, design_value_n, limited_value_n, src_doc, src_sheet, src_cell "
                   "FROM pullthrough WHERE membrane_type=? ORDER BY thickness_mm, design_value_n", mt) if mt else []
        by: dict = {}
        for r in rows:
            by.setdefault(r["thickness_mm"], []).append(r)
        pts = [{"thickness_mm": k, "n_membranes": len(v),
                "min_n": min(x["limited_value_n"] or x["design_value_n"] for x in v),
                "max_n": max(x["limited_value_n"] or x["design_value_n"] for x in v),
                "products": [{"product": x["membrane_product"], "oem": x["oem"], "design_n": x["design_value_n"],
                              "limited_n": x["limited_value_n"], "doc_id": x["src_doc"], "page": 1,
                              "cell": f"{x['src_sheet']}!{x['src_cell']}" if x.get("src_cell") else x.get("src_sheet")} for x in v]}
               for k, v in sorted(by.items())]
        did = T.q("SELECT doc_id FROM doc WHERE doc_type='pullthrough_xlsx'")
        return {"membrane": mt, "asked_thickness_mm": viz.get("thickness"), "tested": pts,
                "doc": did[0]["doc_id"] if did else None,
                "note": "isoweld pull-through test table; design values in the Roof Calculator take precedence"}
    if t == "checklist":
        missing = viz.get("missing", [])
        lang = getattr(route, "lang", "en") if route else "en"
        fam = lambda f: [r["code"] for r in T.q("SELECT code FROM product WHERE family=? AND private_label IS NULL ORDER BY code", f)]  # noqa: E731
        picks: dict = {}
        if "sleeve_code" in missing:
            picks["sleeve_code"] = fam("sleeve")
        if "fastener_code" in missing:
            picks["fastener_code"] = fam("fastener")
        if "product_code" in missing:
            picks["product_code"] = fam("fastener") + fam("sleeve") + fam("stress_plate")
        if "substrate" in missing:
            picks["substrate"] = [r["substrate"] for r in T.q("SELECT DISTINCT substrate FROM substrate_support ORDER BY substrate")]
        if "membrane" in missing:
            picks["membrane"] = [r["membrane_type"] for r in T.q("SELECT DISTINCT membrane_type FROM pullthrough ORDER BY 1")]
        return {"missing": missing, "quick_picks": picks, "lang": lang,
                "questions": {m: ASK_BACK.get(m, {}).get(lang) or ASK_BACK.get(m, {}).get("en") or m for m in missing},
                "free_input": [m for m in missing if m not in picks]}
    if t == "comparison" and viz.get("systems"):
        mx = T.q("SELECT system, system_type, subsystem, component_type, component, fastener, fastener_material, substrate, "
                 "src_doc, src_page FROM system_matrix")
        cards = {}
        for sname in viz["systems"]:
            rows = [m for m in mx if m["system"] == sname]
            if not rows:
                continue
            subsys: dict[str, dict] = {}
            for m in rows:
                g = subsys.setdefault(m["subsystem"], {"components": {}, "fasteners": set()})
                g["components"].setdefault(m["component"], m["component_type"])
                g["fasteners"].add(m["fastener"])
            st = rows[0]["system_type"] or ""
            cards[sname] = {
                "system_type": st, "kind": "seam" if "seam" in st.lower() else ("field" if "field" in st.lower() else st),
                "subsystems": [{"name": k, "components": [{"code": c, "type": ty} for c, ty in v["components"].items()],
                                "fasteners": sorted(v["fasteners"])} for k, v in subsys.items()],
                "substrates": list(dict.fromkeys(m["substrate"] for m in rows if m["substrate"])),
                "materials": sorted({(m["fastener_material"] or "").strip() for m in rows if (m["fastener_material"] or "").strip()}),
                **_src(rows[0])}
        return {"mode": "systems", "systems": cards}
    if t == "comparison" and viz.get("keys"):  # product vs product (e.g. same material)
        out = []
        for c in viz["keys"]:
            p = T.q("SELECT code, family, material, coating, src_doc FROM product WHERE code=?", c)
            if not p:
                continue
            subs = [r["substrate"] for r in T.q("SELECT DISTINCT substrate FROM substrate_support WHERE code=?", c)]
            out.append({**{k: p[0][k] for k in ("code", "family", "material", "coating")}, "substrates": subs,
                        "doc_id": p[0]["src_doc"], "page": 1})
        return {"mode": "products", "attr": viz.get("attr"), "products": out}
    if t == "not_documented":
        return {"policy": viz.get("policy"), "item": viz.get("item")}
    return {}
