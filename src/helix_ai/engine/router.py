"""Router (SPEC §6.2): fast rules first, deterministic intent from resolved entities.

Intents: policy:{price,ean,design,commercial} | out_of_scope | clarify | false_premise | lookup_matno | pullthrough |
         not_intended | install | select | same_material | compare | by_substrate | combinations | lookup | open_question
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from ..normalize import detect_lang, norm_text
from ..registry import tools as T

R = lambda p: re.compile(p, re.I)  # noqa: E731

PRICE = R(r"\b(preis\w*|price\w*|prix|prezz\w*|kostet|kosten|cost\w*|coût\w*|coute|coûte|tarif\w*|listino|rabatt\w*|discount)\b")
EAN = R(r"\b(ean|gtin|barcode|bar code|strichcode|code[- ]barres?|codice a barre|upc)\b")
DESIGN = R(r"(windsog\w*|wind ?suction|wind ?load\w*|windlast\w*|bemessung\w*|wind uplift|charge(s)? de vent|carico (del )?vento|"
           r"befestigerzahl|anzahl (der )?befestiger|befestiger pro (m2|m²|quadrat)|fasteners per (m2|m²|square)|"
           r"nombre de fixations|numero di fissaggi|statisch\w* (nachweis|berechnung)|load calculation|lastannahme)")
# stock / delivery refusal only for quantities, dates, lead time, "ab Lager", "in stock" (STOCK); the soft words
# (lieferbar / disponible / disponibile / available) are a range question when lengths are asked:
# "In welchen Längen ist die BS-6,1 lieferbar?" lists the lengths (DBQ-057/061 were refused)
STOCK = R(r"(lieferzeit|liefertermin|lieferfrist|delivery time|delivery date|lead time|in stock|on stock|lagerbestand|auf lager|"
          r"ab lager|vorrätig|lagernd|délai de livraison|délai|en stock|tempi di consegna|in magazzino|a magazzino|"
          r"\bwann\b|\bwhen\b|\bquand\b|\bquando\b|bis (morgen|montag|dienstag|mittwoch|donnerstag|freitag)|tomorrow|demain|domani|"
          r"\b\d+\s*(stück|stk|pcs|pieces|pièces|pezzi|kartons?|boxes|packungen)\b)")
AVAIL = R(r"(lieferbar|disponibilit\w*|disponible|disponibile|verfügbar\w*|availab\w*)")
LENGTHS_ASKED = R(r"(längen|lengths|longueurs|lunghezze|welche[nr]? länge|which length|quelle longueur|quale lunghezza|"
                  r"wie lang|how long|ausführungen|versions)")


DOC_ASKED = R(r"(sprache|language|langue|lingu[ae]|declaration of performance|leistungserklärung|déclaration des performances|"
              r"dichiarazione di prestazione|\bdop\b|\beta\b|\bepd\b|zertifikat|certificat|datenblatt|product sheet|fiche produit|"
              r"scheda prodotto|dokument|document|garantie|warranty|garanzia|farb|colou?r|couleur|colore|lackiert|painted)")


def is_commercial(question: str) -> bool:
    if STOCK.search(question):
        return True
    # "In which languages is the Declaration of Performance available?" asks about a document, not about stock
    # (practice FS-010 was refused as a delivery question)
    return bool(AVAIL.search(question)) and not LENGTHS_ASKED.search(question) and not DOC_ASKED.search(question)


SUPPLY_OBJ = R(r"(insulation\s*boards?|dämmplatt\w*|dämmstoff\w*|wärmedämmung|isolant\w*|pannell\w*\s*isolant\w*|"
               r"abdichtungsbahn\w*|dachbahn\w*|membranes?\b|bitumenbahn\w*|dampfbremse\w*|vapou?r (barrier|control))")
SUPPLY_VERB = R(r"(supply|supplies|sell|sells|liefer\w*|verkauf\w*|anbiet\w*|im sortiment|fourni\w*|vend\w*|fornisc\w*|offer|provide|also)")
DEICTIC = R(r"\b(unsere?[mnrs]?|diese[mnrs]?|dieser|this|that|our|these|those|cette|ce|notre|nos|questo|questa|nostr\w|meine?[mnrs]?)\b")
PART = R(r"(schraube\w*|tülle\w*|befestiger\w*|dübel\w*|teller\w*|screw\w*|sleeve\w*|fastener\w*|plate\w*|anchor\w*|\bvis\b|douille\w*|"
         r"fixation\w*|plaquette\w*|\bvite\b|tassell\w*|rondell\w*|produkt\w*|product\w*|teil\b|part\b)")
FIT = R(r"(passt|passen|fit|fits|compatible|kompatibel|kombinierbar|va avec|convient|compatibil|adatt|zusammen)")
MATNO_Q = R(r"(material\s*-?\s*n|mat\.?\s*-?\s*n|artikel\s*-?\s*n|art\.?\s*-?\s*n|article\s*n|numéro d'article|n° d'article|"
            r"num[ée]ro (de |du )?(mat[ée]riel|mat[ée]riau|produit|commande)|r[ée]f[ée]rence|n° de mat|"
            r"\bcodice\b|numero (di |del )?(articolo|materiale|prodotto|ordine)|n\. ?(di )?materiale|"
            r"item number|part number|bestellnummer|sachnummer|bezeichnung|katalog\w*\s*-?\s*n|catalog\w* n|"
            r"n° (de |du )?catalogue|numéro (de |du )?catalogue|codice (di |del )?catalogo|numero (di |del )?catalogo)")
LENGTH_Q = R(r"(länge|lange?\b|length|longueur|lunghezz\w*|wie lang|how long|longest|längste|kürzeste|shortest|range|sortiment|ausführung)")
INSTALL = R(r"(drehzahl|rpm|u/min|umdrehung|speed|vitesse|tours|velocità|giri|gerät|schrauber|screwdriver|\btool\b|werkzeug|outil|"
            r"visseuse|avvitatore|setzen|montage|montier|einbau|posa|install\w*|schlagschrauber|impact|vorbohr\w*|pre-?drill\w*|"
            r"bohrer|drill)")
BUILDUP = R(r"(aufbau|build-?up|klemmlänge|clamping|dämmstärke|dämmdicke|insulation thickness|épaisseur|spessore|stratigrafia|"
            r"aufbauhöhe|dachaufbau)")
PREDRILL = R(r"(vorbohr\w*|vorgebohrt|pre-?drill\w*|pré-?perç\w*|préperç\w*|pre-?perç\w*|perçage préalable|"
             r"pre-?foratur\w*|prefor\w*|foratura preliminare)")
PULLT = R(r"(pull-?through|durchzug\w*|ausreiss\w*|ausreiß\w*|arrachement|estrazione|pull-?out|auszug\w*|pull ?off|tensile)")
COMPARE = R(r"(unterschied|difference|différence|differenza|vergleich|compare|comparison|versus|\bvs\.?\b|gegenüber|unterscheid)")
SAME_MAT = R(r"(same material|gleiche[nm]? material|gleiche[nm]? werkstoff|selben material|même matériau|stesso materiale)")
LIST_Q = R(r"(\balle\b|\ball\b|which|welche|quels|quelles|quali|liste|list|tous|tutti|suche)")
# not inside "screwdriver" / "Schraubendreher" / "Schrauber": "Which screwdriver speed …" is not a fastener list
FASTENER_N = R(r"(befestiger|fastener|schraube(?!ndreher|r\b)|screw(?!driver)|fixation|\bvis\b|dübel|anchor|fissag|\bvite\b|viti)")
COMBINE_Q = R(r"(combine|kombin|passend|passt|which sleeve|welche tülle|which plate|welche[nr]? teller|quelle douille|"
              r"quel(le)? plaquette|quale tassello|zubehör|accessor)")


def codes_or_items(ent: dict) -> bool:
    return bool(ent["codes"] or ent["items"] or ent["matnos"])


@dataclass
class Route:
    intent: str
    lang: str
    ent: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    rule: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def route(question: str, lang: str | None = None) -> Route:
    lang = (lang or detect_lang(question)).lower()
    if lang not in ("de", "en", "fr", "it"):
        lang = "de" if lang == "gsw" else "en"
    ent = T.resolve(question)
    ent["_question"] = question
    has_id = bool(ent["codes"] or ent["items"] or ent["matnos"] or ent["missing_items"])
    low = norm_text(question)

    def r(intent, rule, missing=None):
        return Route(intent=intent, lang=lang, ent=ent, missing=missing or [], rule=rule)

    if EAN.search(question):
        return r("policy:ean", "ean")
    if PRICE.search(question) and not PULLT.search(question):
        return r("policy:price", "price")
    if DESIGN.search(question):
        return r("policy:design", "design")
    if is_commercial(question):
        return r("policy:commercial", "commercial")
    if SUPPLY_OBJ.search(question) and SUPPLY_VERB.search(question) and not has_id and not FASTENER_N.search(question) \
            and not ent["substrate"]:
        return r("out_of_scope", "supply_non_sfs")
    board = T.board_in(question)
    if board and PREDRILL.search(question):
        ent["board"] = board
        return r("predrill", "hardboard_predrill")
    if ent["missing_items"]:
        return r("false_premise", "item_not_in_range")
    if ent["matnos"]:
        return r("lookup_matno", "matno")
    if ent["unknown_matnos"] and MATNO_Q.search(question):
        return r("false_premise", "unknown_matno")
    if not has_id and PART.search(question) and (FIT.search(question) or DEICTIC.search(question)) \
            and not ent["substrate"] and not ent["systems"] and not ent["membrane"]:
        miss = ["sleeve_code", "fastener_code"] if FIT.search(question) else ["product_code"]
        return r("clarify", "no_product_identity", miss)
    if PULLT.search(question) and (ent["membrane"] or "isoweld" in ent["systems"]):
        return r("pullthrough", "membrane_pullthrough")
    codes = ent["codes"]
    if codes and ent["substrate"]:
        st = T.not_intended(codes[0], ent["substrate"])["data"]
        if st.get("status") == "not_documented":
            return r("not_intended", "substrate_not_documented")
    if codes and INSTALL.search(question):
        return r("install", "install_kw")
    if ent["substrate"] and any(v >= 20 for v in ent["mm_values"]) and (BUILDUP.search(question) or codes or
                                                                       re.search(r"tülle|sleeve|douille|tassello", low)):
        return r("select", "buildup")
    if BUILDUP.search(question) and (codes or re.search(r"tülle|sleeve|douille|tassello", low)) and not ent["mm_values"]:
        return r("clarify", "buildup_missing", ["buildup_mm"] + ([] if ent["substrate"] else ["substrate"]))
    if codes and SAME_MAT.search(question):
        return r("same_material", "same_material")
    if COMPARE.search(question) and (len(ent["systems"]) >= 2 or len(codes) >= 2):
        return r("compare", "compare")
    if ent["substrate"] and not codes and LIST_Q.search(question) and FASTENER_N.search(question) \
            and not ent["membrane"]:
        return r("by_substrate", "list_by_substrate")
    if codes and COMBINE_Q.search(question):
        return r("combinations", "combine")
    if (codes or ent["items"]) and (MATNO_Q.search(question) or LENGTH_Q.search(question)):
        return r("lookup", "lookup")
    if COMPARE.search(question):
        return r("compare", "compare_open")
    return r("open_question", "default")
