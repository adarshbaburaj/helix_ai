"""Deterministic answer path: registry lookups and policy refusals rendered from templates (DE/EN/FR/IT), no LLM call.

Used only when the router intent is certain (see `certain`); every value comes from a registry fact that carries its
own src_doc + src_page, and the verifier still checks the rendered text. Anything else keeps the Apertus path.
"""
from __future__ import annotations

import re

from ..registry import tools as T
from . import facts as F
from .router import BUILDUP, COMBINE_Q, COMPARE, DESIGN, INSTALL, LENGTH_Q, MATNO_Q, PREDRILL, PULLT, SAME_MAT

TEMPLATE_INTENTS = {"policy:price", "policy:ean", "policy:design", "policy:commercial", "out_of_scope", "false_premise",
                    "lookup_matno", "lookup", "not_intended", "by_substrate", "pullthrough", "select", "clarify", "compare"}

PU_Q = re.compile(r"(verpackung|vpe|\bve\b|packing|packaging|\bpu\b|stück|pieces|conditionnement|confezion|quantit)", re.I)
# a second, different ask in the same question → the template would answer only half of it
WHY_Q = re.compile(r"(warum|weshalb|wieso|\bwhy\b|pourquoi|perché|\bhow\b|\bwie\b(?! lang)|comment|\bcome\b(?!\s+(?:in|with)\b)|empfehl|recommend|"
                   r"conseill|consigli|sollte|should|unterschied|difference|alternativ)", re.I)

SUB = {
    "de": {"steel": "Stahl", "timber": "Holz", "concrete": "Beton", "aerated_concrete": "Porenbeton",
           "critical": "kritische Untergründe (Aluminium/Magnesium)", "any": "alle Untergründe"},
    "en": {"steel": "steel", "timber": "timber", "concrete": "structural concrete", "aerated_concrete": "aerated concrete",
           "critical": "critical substrates (aluminium/magnesium)", "any": "all substrates"},
    "fr": {"steel": "acier", "timber": "bois", "concrete": "béton", "aerated_concrete": "béton cellulaire",
           "critical": "supports critiques (aluminium/magnésium)", "any": "tous les supports"},
    "it": {"steel": "acciaio", "timber": "legno", "concrete": "calcestruzzo", "aerated_concrete": "calcestruzzo cellulare",
           "critical": "supporti critici (alluminio/magnesio)", "any": "tutti i supporti"},
}
FAM = {
    "de": {"fastener": "Befestiger", "sleeve": "Tülle", "stress_plate": "Lastverteilteller", "tool": "Werkzeug", "system": "System"},
    "en": {"fastener": "fastener", "sleeve": "sleeve", "stress_plate": "stress plate", "tool": "tool", "system": "system"},
    "fr": {"fastener": "fixation", "sleeve": "douille", "stress_plate": "plaquette de répartition", "tool": "outil", "system": "système"},
    "it": {"fastener": "fissaggio", "sleeve": "tassello", "stress_plate": "piastra di ripartizione", "tool": "utensile", "system": "sistema"},
}
W = {  # small vocabulary
    "de": {"matno": "Mat.-Nr.", "artno": "Art.-Nr.", "pu": "VPE {n} Stk.", "len": "Länge {l} mm", "and": "und", "p": "S."},
    "en": {"matno": "material no.", "artno": "article no.", "pu": "PU {n} pcs", "len": "length {l} mm", "and": "and", "p": "p."},
    "fr": {"matno": "n° de matériel", "artno": "n° d'article", "pu": "conditionnement {n} pces", "len": "longueur {l} mm",
           "and": "et", "p": "p."},
    "it": {"matno": "n. materiale", "artno": "n. articolo", "pu": "confezione {n} pz", "len": "lunghezza {l} mm", "and": "e", "p": "p."},
}

POLICY = {
    "policy:price": {
        "de": "Preise sind in den technischen SFS-Unterlagen (Produktdatenblätter, Kataloge, Leistungserklärungen) nicht enthalten. "
              "Aktuelle Preise erhalten Sie über den SFS-Webshop, SAP oder den SFS-Innendienst.",
        "en": "Prices are not contained in the SFS technical documents (product sheets, catalogues, declarations of performance). "
              "Current prices are available via the SFS web shop, SAP or the SFS internal sales team.",
        "fr": "Les prix ne figurent pas dans la documentation technique SFS (fiches produit, catalogues, déclarations de performance). "
              "Les prix actuels sont disponibles via la boutique en ligne SFS, SAP ou le service commercial interne SFS.",
        "it": "I prezzi non sono contenuti nella documentazione tecnica SFS (schede prodotto, cataloghi, dichiarazioni di prestazione). "
              "I prezzi attuali sono disponibili tramite il web shop SFS, SAP o il servizio vendite interno SFS.",
    },
    "policy:ean": {
        "de": "Die Unterlagen enthalten die SFS-Materialnummern, aber keine EAN/GTIN. Die EAN/GTIN erhalten Sie über den SFS-Webshop oder SAP.",
        "en": "The documents list SFS material numbers but no EAN/GTIN codes. EAN/GTIN codes are available via the SFS web shop or SAP.",
        "fr": "Les documents indiquent les numéros de matériel SFS, mais aucun code EAN/GTIN. Les codes EAN/GTIN sont disponibles "
              "via la boutique en ligne SFS ou SAP.",
        "it": "I documenti riportano i numeri materiale SFS, ma nessun codice EAN/GTIN. I codici EAN/GTIN sono disponibili "
              "tramite il web shop SFS o SAP.",
    },
    "policy:design": {
        "de": "Die Windsogbemessung und die Berechnung der Befestigeranzahl sind nicht Teil der technischen Unterlagen. "
              "Dafür gibt es den SFS Roof Calculator bzw. den Windlast-Berechnungsservice von SFS.",
        "en": "Wind-load (wind suction) design and the calculation of the number of fasteners are not part of the technical documents. "
              "Use the SFS Roof Calculator or the SFS wind-load calculation service.",
        "fr": "Le dimensionnement au vent (succion) et le calcul du nombre de fixations ne font pas partie de la documentation technique. "
              "Utilisez le SFS Roof Calculator ou le service de calcul des charges de vent de SFS.",
        "it": "Il dimensionamento al vento (depressione) e il calcolo del numero di fissaggi non fanno parte della documentazione tecnica. "
              "Utilizzare il SFS Roof Calculator o il servizio di calcolo dei carichi del vento di SFS.",
    },
    "policy:commercial": {
        "de": "Lieferzeiten, Lagerbestände und Verfügbarkeit sind in den technischen Unterlagen nicht enthalten. "
              "Sie erhalten diese Angaben über den SFS-Webshop, SAP oder den SFS-Verkauf.",
        "en": "Delivery times, stock levels and availability are not contained in the technical documents. "
              "They are available via the SFS web shop, SAP or the SFS sales team.",
        "fr": "Les délais de livraison, les stocks et la disponibilité ne figurent pas dans la documentation technique. "
              "Ces informations sont disponibles via la boutique en ligne SFS, SAP ou le service commercial SFS.",
        "it": "Tempi di consegna, giacenze e disponibilità non sono contenuti nella documentazione tecnica. "
              "Queste informazioni sono disponibili tramite il web shop SFS, SAP o il servizio vendite SFS.",
    },
    "out_of_scope": {
        "de": "Diese Frage liegt ausserhalb der dokumentierten SFS-Flachdachbefestigung. Das dokumentierte SFS-Sortiment umfasst "
              "Befestiger, Tüllen, Lastverteilteller sowie Setzgeräte und Zubehör; Dämmplatten und Abdichtungsbahnen gehören nicht dazu.",
        "en": "This question is outside the documented SFS flat-roof fastening range. The documented SFS range covers fasteners, "
              "sleeves, stress plates and installation tools/accessories; insulation boards and waterproofing membranes are not part of it.",
        "fr": "Cette question sort du cadre de la documentation SFS sur la fixation des toitures plates. La gamme SFS documentée comprend "
              "des fixations, des douilles, des plaquettes de répartition ainsi que des outils et accessoires ; les panneaux isolants "
              "et les membranes d'étanchéité n'en font pas partie.",
        "it": "Questa domanda esula dalla documentazione SFS sul fissaggio dei tetti piani. La gamma SFS documentata comprende "
              "fissaggi, tasselli, piastre di ripartizione e utensili/accessori; pannelli isolanti e membrane impermeabilizzanti "
              "non ne fanno parte.",
    },
}

MATNO_HINT = {"de": "Die {matno} der {item} ist {m} ({pu}); damit finden Sie den Artikel im Webshop bzw. in SAP.",
              "en": "The {matno} of {item} is {m} ({pu}); use it to find the item in the web shop or SAP.",
              "fr": "Le {matno} de {item} est {m} ({pu}) ; il permet de retrouver l'article dans la boutique en ligne ou SAP.",
              "it": "Il {matno} di {item} è {m} ({pu}); con questo numero trovate l'articolo nel web shop o in SAP."}


def _len(x) -> str:
    return F._fmt_len(x)


def _join(xs: list[str], lang: str) -> str:
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + f" {W[lang]['and']} " + xs[-1]


def _fact(fb, pred) -> dict | None:
    return next((f for f in fb.items if pred(f["text"])), None)


def certain(ro, question: str) -> bool:
    """True when the rule router's intent fully determines the answer content."""
    i, e = ro.intent, ro.ent
    if i not in TEMPLATE_INTENTS:
        return False
    if len(question.split()) > 35:
        return False
    if i in ("policy:price", "policy:ean", "policy:commercial", "policy:design"):
        return not (INSTALL.search(question) or COMPARE.search(question) or BUILDUP.search(question))
    if i == "out_of_scope":
        return True
    if i == "clarify":  # the router knows exactly what is missing: ask for it in the user's language (no LLM)
        return ro.rule in ("no_product_identity", "buildup_missing") and bool(ro.missing) and \
            all(m in CLARIFY_NEED["en"] for m in ro.missing)
    if i == "compare":
        # "difference between isofast, isotak and isoweld": the overview matrix states each system's type and build.
        # The 70B answered no_answer on exactly these facts and the repair loop took 50-60 s (practice FS-004, FS-X02, FS-X03).
        # WHY_Q is not used here: it contains "difference"/"unterschied", the very words of a comparison
        if INSTALL.search(question) or BUILDUP.search(question) or PULLT.search(question) or \
                re.search(r"(warum|weshalb|wieso|\bwhy\b|empfehl|recommend|sollte|should|alternativ|besser|better)", question, re.I):
            return False
        return ro.lang in ("en", "de") and len(e["systems"]) >= 2 and not e["codes"] and not e["items"]
    if i == "select":  # build-up selection: the registry's combination table answers it completely
        return not (INSTALL.search(question) or COMPARE.search(question) or PULLT.search(question) or
                    PREDRILL.search(question) or WHY_Q.search(question))
    # "may I install / posare / poser / montieren X on Y" IS the not_intended question: the install verbs don't veto it
    # (DBQ-099/115: 'Posso posare la LBS-8,0 su …' fell to the 8B, which answered in English)
    others = ([] if i == "not_intended" else [INSTALL]) + [COMPARE, BUILDUP, COMBINE_Q, PREDRILL, SAME_MAT, DESIGN] + \
        ([] if i in ("pullthrough", "not_intended") else [PULLT])
    if any(r.search(question) for r in others) or WHY_Q.search(question):
        return False
    if i == "false_premise":
        return bool(e["missing_items"] or e["unknown_matnos"])
    if i == "lookup_matno":
        return bool(e["matnos"]) and not e["substrate"]
    if i == "lookup":
        # a membrane word that is part of the asked item's own name (FI-P-6,8-TPO) is not a second ask
        membrane_q = e["membrane"] and not any(e["membrane"].lower() in it.lower() for it in e["items"])
        if len(e["codes"]) != 1 or e["substrate"] or membrane_q:
            return False
        wanted = [m for m in e["mm_values"] if m >= 10]
        return bool(e["items"] or wanted or LENGTH_Q.search(question)) and \
            bool(MATNO_Q.search(question) or LENGTH_Q.search(question) or PU_Q.search(question))
    if i == "not_intended":
        return bool(e["codes"] and e["substrate"])
    if i == "by_substrate":
        return bool(e["substrate"])
    if i == "pullthrough":
        return bool(e["membrane"]) and any(v < 10 for v in e["mm_values"])
    return False


# ------------------------------------------------------------------ per-intent renderers → (sentences, fact ids)

def _policy(ro, fb, lang):
    s = [POLICY[ro.intent][lang]]
    ids = []
    if ro.intent in ("policy:price", "policy:ean", "policy:commercial"):
        for it in ro.ent["items"]:
            v = T.exists(it)["data"].get("variant")
            if v:
                f = _fact(fb, lambda t, v=v: t.startswith(f"{v['item']} has material no."))
                s.append(MATNO_HINT[lang].format(matno=W[lang]["matno"], item=v["item"], m=v["mat_no"],
                                                 pu=W[lang]["pu"].format(n=v["packing_unit"])))
                ids += [f["id"]] if f else []
    if ro.intent == "out_of_scope":
        f = _fact(fb, lambda t: t.startswith("The System and Product Overview"))
        ids += [f["id"]] if f else []
    return s, ids, "no_answer"


def _length_alternatives(d: dict, want: float, lang: str) -> list[str]:
    """Above the documented range → the longest version; below → the shortest; inside → the nearest length
    (both neighbours when equally near). Dev/DBQ: 'nearest' used to name the second-longest above the range."""
    L = W[lang]
    case, rows = T.length_alternatives(d["code"], want)
    v = lambda r: f"{r['item']}, {L['matno']} {r['mat_no']} ({L['pu'].format(n=r['packing_unit'])})"  # noqa: E731
    vde = lambda r: f"{r['item']} mit {L['matno']} {r['mat_no']} ({L['pu'].format(n=r['packing_unit'])})"  # noqa: E731
    if case in ("above", "below", "inside"):
        r = rows[0]
        return [{"above": {"de": f"Die längste Ausführung ist {vde(r)}.", "en": f"The longest version is {v(r)}.",
                           "fr": f"La version la plus longue est la {v(r)}.", "it": f"La versione più lunga è la {v(r)}."},
                 "below": {"de": f"Die kürzeste Ausführung ist {vde(r)}.", "en": f"The shortest version is {v(r)}.",
                           "fr": f"La version la plus courte est la {v(r)}.", "it": f"La versione più corta è la {v(r)}."},
                 "inside": {"de": f"Die nächstliegende dokumentierte Länge ist {vde(r)}.",
                            "en": f"The nearest documented length is {v(r)}.",
                            "fr": f"La longueur documentée la plus proche est la {v(r)}.",
                            "it": f"La lunghezza documentata più vicina è la {v(r)}."}}[case][lang]]
    if case == "tie":
        x, y = rows
        return [{"de": f"Gleich nah liegen {vde(x)} und {vde(y)}.",
                 "en": f"Equally near are {v(x)} and {v(y)}.",
                 "fr": f"Les longueurs documentées les plus proches sont la {v(x)} et la {v(y)}.",
                 "it": f"Le lunghezze documentate più vicine sono la {v(x)} e la {v(y)}."}[lang]]
    return []


def _false_premise(ro, fb, lang):
    s, ids = [], []
    for m in ro.ent["missing_items"]:
        d = T.exists(m["asked"])["data"]
        if not d.get("code") or not d.get("longest"):
            return None
        a, c, mm = m["asked"], d["code"], _len(m["length_mm"])
        s.append({"de": f"Eine {a} gibt es nicht: {mm} mm ist keine dokumentierte Länge der {c}.",
                  "en": f"{a} does not exist: {mm} mm is not a documented length of {c}.",
                  "fr": f"La {a} n'existe pas : {mm} mm n'est pas une longueur documentée de la {c}.",
                  "it": f"La {a} non esiste: {mm} mm non è una lunghezza documentata della {c}."}[lang])
        s += _length_alternatives(d, m["length_mm"], lang)
        ids += [f["id"] for f in fb.items if f.get("doc_id") and f["kind"] == "registry"]
    for mn in ro.ent["unknown_matnos"]:
        s.append({"de": f"Die Nummer {mn} kommt in keiner Sortimentstabelle der Unterlagen vor (weder als Materialnummer im "
                        f"Produktdatenblatt noch als Artikelnummer im Katalog). Bitte prüfen Sie die Nummer auf dem Etikett.",
                  "en": f"The number {mn} does not appear in any product range table of the documents (neither as a product-sheet "
                        f"material number nor as a catalogue article number). Please check the number on the label.",
                  "fr": f"Le numéro {mn} ne figure dans aucun tableau de gamme des documents (ni comme numéro de matériel d'une fiche "
                        f"produit ni comme numéro d'article d'un catalogue). Veuillez vérifier le numéro sur l'étiquette.",
                  "it": f"Il numero {mn} non compare in nessuna tabella di gamma dei documenti (né come numero materiale di una scheda "
                        f"prodotto né come numero articolo di un catalogo). Verificare il numero sull'etichetta."}[lang])
    return (s, ids, "no_answer") if s else None


def _desc(v: dict, lang: str) -> str:
    p = T.q("SELECT family FROM product WHERE code=?", v["code"])
    fam = FAM[lang].get(p[0]["family"], "") if p else ""
    bits = [b for b in (fam, W[lang]["len"].format(l=_len(v["length_mm"])) if v.get("length_mm") else "",
                        W[lang]["pu"].format(n=v["packing_unit"]) if v.get("packing_unit") else "") if b]
    return ", ".join(bits)


def _catalogue_sentence(c: dict, v: dict, lang: str, lead: bool) -> str:
    L = W[lang]
    if lead:
        return {"de": f"Im {c['catalogue']} ({L['p']} {c['src_page']}) ist die {v['item']} unter der Art.-Nr. {c['number']} gelistet; "
                      f"die Mat.-Nr. im Produktdatenblatt ist {v['mat_no']}.",
                "en": f"In the {c['catalogue']} ({L['p']} {c['src_page']}) {v['item']} is listed under article no. {c['number']}; "
                      f"the product-sheet material no. is {v['mat_no']}.",
                "fr": f"Dans le {c['catalogue']} ({L['p']} {c['src_page']}), la {v['item']} figure sous le n° d'article {c['number']} ; "
                      f"le n° de matériel de la fiche produit est {v['mat_no']}.",
                "it": f"Nel {c['catalogue']} ({L['p']} {c['src_page']}) la {v['item']} è elencata con il n. articolo {c['number']}; "
                      f"il n. materiale della scheda prodotto è {v['mat_no']}."}[lang]
    return {"de": f"Im {c['catalogue']} ({L['p']} {c['src_page']}) ist sie unter der Katalog-Art.-Nr. {c['number']} aufgeführt.",
            "en": f"The {c['catalogue']} ({L['p']} {c['src_page']}) lists it under catalogue article no. {c['number']}.",
            "fr": f"Le {c['catalogue']} ({L['p']} {c['src_page']}) la répertorie sous le n° d'article catalogue {c['number']}.",
            "it": f"Il {c['catalogue']} ({L['p']} {c['src_page']}) la riporta con il n. articolo di catalogo {c['number']}."}[lang]


def _item_lines(v: dict, fb, lang: str, asked: str) -> tuple[list[str], list[str]]:
    L = W[lang]
    s, ids = [], []
    f = _fact(fb, lambda t: t.startswith(f"{v['item']}") and "material no." in t)
    ids += [f["id"]] if f else []
    cats = [c for c in T.catalogue_numbers(v["item"]) if c["number"] != v["mat_no"] or asked == "catalogue"]
    if asked == "catalogue" and cats:
        c = cats[0]
        s.append(_catalogue_sentence(c, v, lang, lead=True))
        cf = _fact(fb, lambda t: t.startswith(f"In the catalogue {c['catalogue']}") and v["item"] in t)
        ids += [cf["id"]] if cf else []
        return s, ids
    s.append({"de": f"{v['item']} hat die {L['matno']} {v['mat_no']} ({_desc(v, lang)}).",
              "en": f"{v['item']} has {L['matno']} {v['mat_no']} ({_desc(v, lang)}).",
              "fr": f"La {v['item']} a le {L['matno']} {v['mat_no']} ({_desc(v, lang)}).",
              "it": f"La {v['item']} ha il {L['matno']} {v['mat_no']} ({_desc(v, lang)})."}[lang])
    if asked == "unclear" and cats:
        c = cats[0]
        s.append(_catalogue_sentence(c, v, lang, lead=False))
        cf = _fact(fb, lambda t: t.startswith(f"In the catalogue {c['catalogue']}") and v["item"] in t)
        ids += [cf["id"]] if cf else []
    return s, ids


def _lookup(ro, fb, lang, question):
    code = ro.ent["codes"][0]
    vs = T.variants_raw(code)
    if not vs:
        return None
    asked = F.number_type_asked(question)
    lens = [v for v in vs if v["length_mm"] is not None]
    wanted = [m for m in ro.ent["mm_values"] if m >= 10]
    picked = [v for v in vs if v["item"] in ro.ent["items"]]
    picked += [v for v in lens if v["length_mm"] in wanted and v not in picked]
    if wanted and len(picked) < len(set(wanted)):
        return None  # a wanted length that is not documented → LLM path / false premise
    s, ids = [], []
    want_range = bool(LENGTH_Q.search(question)) and not picked or bool(re.search(
        r"(bis zu|welche längen|which lengths|lengths|längen|longueurs|lunghezze|range|sortiment|longest|längste|kürzeste|shortest)",
        question, re.I))
    if want_range and lens:
        lo, hi = lens[0], lens[-1]
        f = _fact(fb, lambda t: t.startswith(f"{code} is documented in"))
        ids += [f["id"]] if f else []
        s.append({"de": f"Die {code} gibt es in {len(lens)} Längen von {_len(lo['length_mm'])} mm ({lo['item']}) bis "
                        f"{_len(hi['length_mm'])} mm ({hi['item']}).",
                  "en": f"{code} is available in {len(lens)} lengths from {_len(lo['length_mm'])} mm ({lo['item']}) to "
                        f"{_len(hi['length_mm'])} mm ({hi['item']}).",
                  "fr": f"La {code} existe en {len(lens)} longueurs, de {_len(lo['length_mm'])} mm ({lo['item']}) à "
                        f"{_len(hi['length_mm'])} mm ({hi['item']}).",
                  "it": f"La {code} è disponibile in {len(lens)} lunghezze da {_len(lo['length_mm'])} mm ({lo['item']}) a "
                        f"{_len(hi['length_mm'])} mm ({hi['item']})."}[lang])
        groups = F._pu_groups(lens)
        if groups and len(groups) <= 6:  # IR2-4,8 lists two packing units per length: 20+ groups would bury the answer
            pf = _fact(fb, lambda t: t.startswith(f"Packing units (PU) of {code}"))
            ids += [pf["id"]] if pf else []
            per = {"de": "für", "en": "for", "fr": "pour", "it": "per"}[lang]
            gtxt = "; ".join(f"{W[lang]['pu'].format(n=g[2])} {per} " + (f"{_len(g[0])}–{_len(g[1])} mm" if g[0] != g[1] else f"{_len(g[0])} mm")
                             for g in groups)
            s.append({"de": f"Verpackungseinheiten: {gtxt}.", "en": f"Packing units: {gtxt}.",
                      "fr": f"Conditionnements : {gtxt}.", "it": f"Confezioni: {gtxt}."}[lang])
    for v in picked:
        ss, ii = _item_lines(v, fb, lang, asked)
        s += ss
        ids += ii
    if not s:
        return None
    return s, ids, "answer"


def _lookup_matno(ro, fb, lang, question):
    s, ids = [], []
    L = W[lang]
    for mn in ro.ent["matnos"]:
        hits = T.lookup_matno(mn)["data"]
        sheet_items = {h["item"] for h in hits if h["kind"] == "sheet_matno"}
        for v in hits:
            if v["kind"] == "sheet_matno":
                f = _fact(fb, lambda t: t.startswith(f"Material no. {mn} (product-sheet") and v["item"] in t)
                s.append({"de": f"Die Nummer {mn} ist die {L['matno']} der {v['item']} ({_desc(v, lang)}).",
                          "en": f"Number {mn} is the {L['matno']} of {v['item']} ({_desc(v, lang)}).",
                          "fr": f"Le numéro {mn} est le {L['matno']} de la {v['item']} ({_desc(v, lang)}).",
                          "it": f"Il numero {mn} è il {L['matno']} della {v['item']} ({_desc(v, lang)})."}[lang])
                ids += [f["id"]] if f else []
                cf = _fact(fb, lambda t: t.startswith("The catalogue") and v["item"] in t and mn in t)
                if cf:
                    cat = cf["text"].split("The catalogue ", 1)[1].split(" (p. ", 1)
                    name, pg = cat[0], cat[1].split(")", 1)[0]
                    s.append({"de": f"Im {name} ({L['p']} {pg}) ist sie unter derselben Nummer aufgeführt.",
                              "en": f"The {name} ({L['p']} {pg}) lists it under the same number.",
                              "fr": f"Le {name} ({L['p']} {pg}) la répertorie sous le même numéro.",
                              "it": f"Il {name} ({L['p']} {pg}) la riporta con lo stesso numero."}[lang])
                    ids.append(cf["id"])
                continue
            elif v["item"] in sheet_items:
                continue
            else:
                f = _fact(fb, lambda t: t.startswith(f"{mn} is the catalogue article no.") and v["item"] in t)
                tail = {"de": f"; die {L['matno']} im Produktdatenblatt ist {v['mat_no']}",
                        "en": f"; the product-sheet {L['matno']} is {v['mat_no']}",
                        "fr": f" ; le {L['matno']} de la fiche produit est {v['mat_no']}",
                        "it": f"; il {L['matno']} della scheda prodotto è {v['mat_no']}"}[lang] if v.get("mat_no") else ""
                s.append({"de": f"Die Nummer {mn} ist die Katalog-Art.-Nr. der {v['item']} ({_desc(v, lang)}) im {v['catalogue']} "
                                f"({L['p']} {v['num_page']}){tail}.",
                          "en": f"Number {mn} is the catalogue article no. of {v['item']} ({_desc(v, lang)}) in the {v['catalogue']} "
                                f"({L['p']} {v['num_page']}){tail}.",
                          "fr": f"Le numéro {mn} est le n° d'article catalogue de la {v['item']} ({_desc(v, lang)}) dans le "
                                f"{v['catalogue']} ({L['p']} {v['num_page']}){tail}.",
                          "it": f"Il numero {mn} è il n. articolo di catalogo della {v['item']} ({_desc(v, lang)}) nel "
                                f"{v['catalogue']} ({L['p']} {v['num_page']}){tail}."}[lang])
            ids += [f["id"]] if f else []
    return (s, ids, "answer") if s else None


def _not_intended(ro, fb, lang):
    c, sub = ro.ent["codes"][0], ro.ent["substrate"]
    d = T.not_intended(c, sub)["data"]
    if d.get("status") != "not_documented":
        return None
    S = SUB[lang]
    alts = [a for a in d["alternatives"] if T.q("SELECT 1 FROM system_matrix WHERE fastener=? AND substrate=?", a, sub)] \
        or d["alternatives"]
    docs = _join([S.get(x, x) for x in d["documented_substrates"]], lang)
    s = [{"de": f"Nein. Die {c} ist nicht für {S.get(sub, sub)} vorgesehen; dokumentierte Untergründe sind {docs}.",
          "en": f"No. {c} is not intended for {S.get(sub, sub)}; its documented substrates are {docs}.",
          "fr": f"Non. La {c} n'est pas prévue pour le support {S.get(sub, sub)} ; les supports documentés sont : {docs}.",
          "it": f"No. La {c} non è prevista per {S.get(sub, sub)}; i supporti documentati sono {docs}."}[lang]]
    if alts:
        s.append({"de": f"Für {S.get(sub, sub)} sind in der System- und Produktübersicht folgende Befestiger dokumentiert: {', '.join(alts)}.",
                  "en": f"Fasteners documented for {S.get(sub, sub)} in the System and Product Overview: {', '.join(alts)}.",
                  "fr": f"Fixations documentées pour {S.get(sub, sub)} dans la vue d'ensemble des systèmes et produits : {', '.join(alts)}.",
                  "it": f"Fissaggi documentati per {S.get(sub, sub)} nella panoramica sistemi e prodotti: {', '.join(alts)}."}[lang])
    s.append({"de": f"Werte (z. B. Auszugswerte) der {c} in {S.get(sub, sub)} sind nicht dokumentiert.",
              "en": f"No values (e.g. pull-out values) for {c} in {S.get(sub, sub)} are documented.",
              "fr": f"Aucune valeur (p. ex. valeur d'arrachement) de la {c} dans le support {S.get(sub, sub)} n'est documentée.",
              "it": f"Non sono documentati valori (ad es. valori di estrazione) della {c} in {S.get(sub, sub)}."}[lang])
    ids = [f["id"] for f in fb.items if f.get("doc_id")]
    return s, ids, "no_answer"


def _by_substrate(ro, fb, lang):
    sub = ro.ent["substrate"]
    d = T.by_substrate(sub)["data"]["by_source"]
    ov, ps = d["overview"], [c for c in d["product_sheet"] if c not in d["overview"]]
    if not (ov or ps):
        return None
    S = SUB[lang][sub]
    s = []
    if ov:
        s.append({"de": f"Für {S} sind in der System- und Produktübersicht folgende Befestiger dokumentiert: {', '.join(ov)}.",
                  "en": f"Fasteners documented for {S} in the System and Product Overview: {', '.join(ov)}.",
                  "fr": f"Fixations documentées pour {S} dans la vue d'ensemble des systèmes et produits : {', '.join(ov)}.",
                  "it": f"Fissaggi documentati per {S} nella panoramica sistemi e prodotti: {', '.join(ov)}."}[lang])
    if ps:
        s.append({"de": f"Weitere Produkte, deren Produktdatenblatt {S} als Untergrund nennt: {', '.join(ps)}.",
                  "en": f"Further products whose product sheets list {S} as substrate: {', '.join(ps)}.",
                  "fr": f"Autres produits dont la fiche produit mentionne le support {S} : {', '.join(ps)}.",
                  "it": f"Altri prodotti la cui scheda prodotto indica {S} come supporto: {', '.join(ps)}."}[lang])
    s.append({"de": "Die Liste umfasst die Produktdatenblätter und die Übersicht im Dokumentenbestand, nicht zwingend das gesamte Verkaufssortiment.",
              "en": "The list covers the product sheets and the overview in the document set and may not be the complete sales range.",
              "fr": "La liste couvre les fiches produit et la vue d'ensemble de la documentation et peut ne pas représenter toute la gamme de vente.",
              "it": "L'elenco comprende le schede prodotto e la panoramica della documentazione e potrebbe non essere l'intera gamma di vendita."}[lang])
    ids = [f["id"] for f in fb.items if f.get("doc_id")]
    return s, ids, "answer"


def _pullthrough(ro, fb, lang):
    mt = ro.ent["membrane"]
    th = next((v for v in ro.ent["mm_values"] if v < 10), None)
    d = T.pullthrough(mt, th)["data"]
    ids = [f["id"] for f in fb.items if f.get("doc_id")]
    if d["tested"]:
        rows = d["rows"]
        vals = "; ".join(f"{r['membrane_product']} ({r['oem']}): {round(r['design_value_n'])} N / {round(r['limited_value_n'])} N"
                         for r in rows[:6])
        s = [{"de": f"isoweld-Durchzugswerte für {mt}-Bahnen mit {_len(th)} mm sind für {len(rows)} Produkte dokumentiert "
                    f"(Bemessungswert / begrenzter Bemessungswert): {vals}.",
              "en": f"isoweld pull-through values for {mt} membranes of {_len(th)} mm are documented for {len(rows)} products "
                    f"(design value / limited design value): {vals}.",
              "fr": f"Les valeurs de déboutonnage isoweld pour les membranes {mt} de {_len(th)} mm sont documentées pour {len(rows)} produits "
                    f"(valeur de calcul / valeur de calcul limitée) : {vals}.",
              "it": f"I valori di strappo isoweld per membrane {mt} da {_len(th)} mm sono documentati per {len(rows)} prodotti "
                    f"(valore di progetto / valore di progetto limitato): {vals}."}[lang],
             {"de": "Die Werte im Roof Calculator können von dieser Tabelle abweichen; für die Bemessung gelten die Werte des Roof Calculators.",
              "en": "The design values in the Roof Calculator can differ from this table; the Roof Calculator values are the ones to use for design.",
              "fr": "Les valeurs du Roof Calculator peuvent différer de ce tableau ; ce sont elles qui font foi pour le dimensionnement.",
              "it": "I valori del Roof Calculator possono differire da questa tabella; per il dimensionamento valgono quelli del Roof Calculator."}[lang]]
        return s, ids, "answer"
    tested = " / ".join(_len(x) for x in d["tested_thicknesses_mm"])
    if not tested:
        return None
    s = [{"de": f"Die isoweld-Durchzugstabelle enthält keine {mt}-Bahn mit {_len(th)} mm Dicke; {mt}-Bahnen wurden nur in {tested} mm geprüft.",
          "en": f"The isoweld pull-through table contains no {mt} membrane of {_len(th)} mm; {mt} membranes were tested in {tested} mm only.",
          "fr": f"Le tableau de déboutonnage isoweld ne contient aucune membrane {mt} de {_len(th)} mm ; les membranes {mt} n'ont été testées "
                f"qu'en {tested} mm.",
          "it": f"La tabella di strappo isoweld non contiene membrane {mt} da {_len(th)} mm; le membrane {mt} sono state provate solo "
                f"in {tested} mm."}[lang],
         {"de": "Ein Wert darf nicht extrapoliert werden; ein Durchzugstest für die konkrete Bahn kann bei SFS angefragt werden.",
          "en": "Do not extrapolate a value; a pull-through test for the specific membrane can be requested from SFS.",
          "fr": "Aucune valeur ne doit être extrapolée ; un essai de déboutonnage pour la membrane concernée peut être demandé à SFS.",
          "it": "Non estrapolare alcun valore; una prova di strappo per la membrana specifica può essere richiesta a SFS."}[lang]]
    return s, ids, "no_answer"


OR = {"de": "oder", "en": "or", "fr": "ou", "it": "o"}


def _select(ro, fb, lang):
    d = fb.data.get("selection") or {}
    b = d.get("best")
    if not b or not b.get("f_matno") or not d.get("sleeve_items"):
        return None
    L, sub, ln = W[lang], SUB[lang].get(ro.ent["substrate"], ro.ent["substrate"]), _len
    mm = ro.ent["mm_values"] and max(v for v in ro.ent["mm_values"] if v >= 20)
    f1 = _fact(fb, lambda t: t.startswith("For a build-up"))
    f2 = _fact(fb, lambda t: t.startswith(f"{b['fastener_item']}: material no."))
    sl, ids = [], [x["id"] for x in (f1, f2) if x]
    for v in d["sleeve_items"]:
        sl.append(f"{v['code']} ({v['item']}, {L['matno']} {v['mat_no']}, {L['pu'].format(n=v['packing_unit'])})")
        f = _fact(fb, lambda t, v=v: t.startswith(f"Sleeve {v['item']}:"))
        ids += [f["id"]] if f else []
    sleeves = f" {OR[lang]} ".join(sl)
    fz = f"{b['fastener_item']} ({L['matno']} {b['f_matno']}, {L['pu'].format(n=b['f_pu'])})"
    cl = f"{ln(b['clamp_min_mm'])}–{ln(b['clamp_max_mm'])} mm"
    s = [{"de": f"Für {ln(mm)} mm Aufbau auf {sub}: Befestiger {fz} mit Tülle {sleeves}, Tüllenlänge {ln(b['sleeve_length_mm'])} mm; "
                f"diese Kombination deckt eine Klemmlänge von {cl} ab.",
          "en": f"For a {ln(mm)} mm build-up on {sub}: fastener {fz} with sleeve {sleeves}, sleeve length {ln(b['sleeve_length_mm'])} mm; "
                f"this combination covers a clamping length of {cl}.",
          "fr": f"Pour une épaisseur de {ln(mm)} mm sur {sub} : fixation {fz} avec douille {sleeves}, longueur de douille "
                f"{ln(b['sleeve_length_mm'])} mm ; cette combinaison couvre une longueur de serrage de {cl}.",
          "it": f"Per uno spessore di {ln(mm)} mm su {sub}: fissaggio {fz} con tassello {sleeves}, lunghezza del tassello "
                f"{ln(b['sleeve_length_mm'])} mm; questa combinazione copre una lunghezza di serraggio di {cl}."}[lang]]
    alt = _fact(fb, lambda t: t.startswith("Alternative:"))
    if alt:
        a = next(x for x in d["alternatives"] if x["fastener_item"] != b["fastener_item"] or x["sleeve_type"] != b["sleeve_type"])
        acl = f"{ln(a['clamp_min_mm'])}–{ln(a['clamp_max_mm'])} mm"
        s.append({"de": f"Alternative: {a['fastener_item']} mit Tülle {a['sleeve_type']} {ln(a['sleeve_length_mm'])} mm (Klemmlänge {acl}).",
                  "en": f"Alternative: {a['fastener_item']} with sleeve {a['sleeve_type']} {ln(a['sleeve_length_mm'])} mm (clamping length {acl}).",
                  "fr": f"Alternative : {a['fastener_item']} avec douille {a['sleeve_type']} {ln(a['sleeve_length_mm'])} mm (longueur de serrage {acl}).",
                  "it": f"Alternativa: {a['fastener_item']} con tassello {a['sleeve_type']} {ln(a['sleeve_length_mm'])} mm (lunghezza di serraggio {acl})."}[lang])
        ids.append(alt["id"])
    return s, ids, "answer"


CLARIFY_NEED = {
    "de": {"sleeve_code": "den Produktcode der Tülle (z. B. RP50n, FI-R-20n)",
           "fastener_code": "den Produktcode des Befestigers (z. B. BS-4,8)",
           "product_code": "den Produktcode oder die Materialnummer (steht auf der Etikette der Verpackung)",
           "buildup_mm": "die Aufbauhöhe bzw. Klemmdicke in mm",
           "substrate": "den Untergrund (Stahl, Holz, Beton, Porenbeton)"},
    "en": {"sleeve_code": "the product code of the sleeve (e.g. RP50n, FI-R-20n)",
           "fastener_code": "the product code of the fastener (e.g. BS-4,8)",
           "product_code": "the product code or material number (printed on the box label)",
           "buildup_mm": "the build-up thickness / clamping length in mm",
           "substrate": "the substrate (steel, timber, concrete, aerated concrete)"},
    "fr": {"sleeve_code": "le code produit de la douille (p. ex. RP50n, FI-R-20n)",
           "fastener_code": "le code produit de la fixation (p. ex. BS-4,8)",
           "product_code": "le code produit ou le numéro de matériel (imprimé sur l'étiquette de l'emballage)",
           "buildup_mm": "l'épaisseur du complexe / la longueur de serrage en mm",
           "substrate": "le support (acier, bois, béton, béton cellulaire)"},
    "it": {"sleeve_code": "il codice prodotto del tassello (ad es. RP50n, FI-R-20n)",
           "fastener_code": "il codice prodotto del fissaggio (ad es. BS-4,8)",
           "product_code": "il codice prodotto o il numero materiale (stampato sull'etichetta della confezione)",
           "buildup_mm": "lo spessore del pacchetto / la lunghezza di serraggio in mm",
           "substrate": "il supporto (acciaio, legno, calcestruzzo, calcestruzzo cellulare)"},
}
CLARIFY_LEAD = {"de": "Damit ich das verlässlich beantworten kann, brauche ich {need}.",
                "en": "To answer this reliably, I need {need}.",
                "fr": "Pour répondre de manière fiable, merci de m'indiquer {need}.",
                "it": "Per rispondere in modo affidabile, mi serve sapere {need}."}
CLARIFY_COMBINE = {"de": "Welche Tülle zu welchem Befestiger passt, steht dann in den Kombinationstabellen der Produktdatenblätter.",
                   "en": "Which sleeve fits which fastener is then documented in the combination tables of the product sheets.",
                   "fr": "Les tableaux de combinaison des fiches produit indiquent ensuite quelle douille va avec quelle fixation.",
                   "it": "Le tabelle di combinazione delle schede prodotto indicano poi quale tassello va con quale fissaggio."}
CLARIFY_ASK = {"de": "Können Sie mir das angeben?", "en": "Could you tell me?", "fr": "", "it": "Può indicarmelo?"}
LENGTH_ASK = re.compile(r"(wie lang|länge|how long|length|longueur|lung[oaih])", re.I)


def _clarify(ro, fb, lang, question):
    """Ask-back for exactly what the router found missing (FS-036, DBQ-140..149). A length question without a product
    also needs the build-up: the fastener length follows from it."""
    miss = list(ro.missing)
    if miss == ["product_code"] and LENGTH_ASK.search(question):
        miss += ["buildup_mm", "substrate"]
    need = _join([CLARIFY_NEED[lang][m] for m in miss], lang)
    s = [CLARIFY_LEAD[lang].format(need=need)]
    if "sleeve_code" in miss and "fastener_code" in miss:
        s.append(CLARIFY_COMBINE[lang])
    if CLARIFY_ASK[lang]:
        s.append(CLARIFY_ASK[lang])
    return s, [f["id"] for f in fb.items], "clarify"


SYS_TYPE = {"de": {"Seam fastening system": "Saumbefestigungssystem", "Field fastening system": "Feldbefestigungssystem"}}
SUBSYS = {"de": {"Full metallic system": "vollmetallisch", "Sleeve system": "mit Tülle"},
          "en": {"Full metallic system": "full metallic", "Sleeve system": "with sleeves"}}
COMP = {"de": {"Stress plate": "Befestiger + Lastverteilteller", "Sleeve": "nur Tülle", "Sleeve + stress plate": "Tülle + Lastverteilteller"},
        "en": {"Stress plate": "fastener + stress plate", "Sleeve": "sleeve only", "Sleeve + stress plate": "sleeve + stress plate"}}


def _compare(ro, fb, lang):
    """System comparison straight from the System and Product Overview matrix (system type, subsystem, component types)."""
    systems = ro.ent["systems"]
    mx = T.q("SELECT DISTINCT system, system_type, subsystem, component_type, component FROM system_matrix")
    s, types = [], {}
    for name in systems:
        rows = [r for r in mx if r["system"] == name]
        if not rows:
            return None  # one side is not in the matrix: let the model answer from the retrieved pages
        st = rows[0]["system_type"]
        types.setdefault(st, []).append(name)
        parts = []
        for sub in dict.fromkeys(r["subsystem"] for r in rows):
            if sub not in SUBSYS[lang]:
                return None
            cts = list(dict.fromkeys(r["component_type"] for r in rows if r["subsystem"] == sub))
            if any(c not in COMP[lang] for c in cts):
                return None
            ex = list(dict.fromkeys(r["component"] for r in rows if r["subsystem"] == sub))[:3]
            parts.append(f"{SUBSYS[lang][sub]} ({' / '.join(COMP[lang][c] for c in cts)}; {'z. B.' if lang == 'de' else 'e.g.'} {', '.join(ex)})")
        stl = SYS_TYPE.get(lang, {}).get(st, st.lower())
        if lang == "de":
            s.append(f"{name}® ist ein {stl}, {' oder '.join(parts)}.")
        else:
            s.append(f"{name}® is a {stl}, {' or '.join(parts)}.")
    if len(types) > 1:
        seam, field = types.get("Seam fastening system", []), types.get("Field fastening system", [])
        if seam and field:
            s.append({"de": f"Der Unterschied in der Befestigungsart: {_join(seam, lang)} {'befestigt' if len(seam) == 1 else 'befestigen'} im Saum der Bahn, {_join(field, lang)} in der Fläche.",
                      "en": f"The difference in how the membrane is fixed: {_join(seam, lang)} {'fastens' if len(seam) == 1 else 'fasten'} in the seam, {_join(field, lang)} in the field."}[lang])
    ids = [f["id"] for f in fb.items if f.get("kind") == "registry"]
    return s, ids, "answer"


def render(ro, fb, question: str) -> dict | None:
    """Template answer in the ask()/LLM answer format, or None (→ LLM path)."""
    if not certain(ro, question):
        return None
    lang = ro.lang if ro.lang in W else "en"
    i = ro.intent
    if i.startswith("policy:") or i == "out_of_scope":
        out = _policy(ro, fb, lang)
    elif i == "false_premise":
        out = _false_premise(ro, fb, lang)
    elif i == "lookup":
        out = _lookup(ro, fb, lang, question)
    elif i == "lookup_matno":
        out = _lookup_matno(ro, fb, lang, question)
    elif i == "not_intended":
        out = _not_intended(ro, fb, lang)
    elif i == "by_substrate":
        out = _by_substrate(ro, fb, lang)
    elif i == "pullthrough":
        out = _pullthrough(ro, fb, lang)
    elif i == "select":
        out = _select(ro, fb, lang)
    elif i == "clarify":
        out = _clarify(ro, fb, lang, question)
    elif i == "compare":
        out = _compare(ro, fb, lang)
    else:
        out = None
    if not out:
        return None
    sents, ids, outcome = out
    sents = list(dict.fromkeys(sents))  # duplicate registry rows (2156413 is listed twice) must not repeat a sentence
    by_id = {f["id"]: f for f in fb.items}
    claims = [{"text": by_id[x]["text"], "evidence_id": x, "quote": (by_id[x].get("quote") or "")[:60]}
              for x in dict.fromkeys(ids) if x in by_id]
    return {"outcome": outcome, "answer": " ".join(sents), "claims": claims, "follow_up_question": "",
            "confidence": "high", "_template": True}
