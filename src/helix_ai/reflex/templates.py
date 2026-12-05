"""Reflex v2 seed templates: questions whose labels are known by construction (ground truth, no 70B).

Every template fixes the coarse labels; slots are filled from the registry (codes, items, material numbers,
substrates, boards, membranes, systems) in DE / EN / FR / IT. The old synth seeds in data/reflex/questions.jsonl
(eval/synth.py templates) get their template label through OLD_SEED. Writes data/reflex/v2_seeds.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import random

from ..eval.synth import SUB
from ..registry import tools as T
from .common import REFLEX_DATA, labels_v2

SEEDS_FILE = REFLEX_DATA / "v2_seeds.jsonl"
LANGS = ["DE", "EN", "FR", "IT"]

# old eval/synth.py template → coarse labels
OLD_SEED = {
    "matno": labels_v2("lookup", has_code=True), "reverse": labels_v2("lookup", has_code=True),
    "false_premise": labels_v2("lookup", has_code=True), "install": labels_v2("install", has_code=True),
    "not_intended": labels_v2("lookup", structural=True, has_code=True),  # pull-out value on an unsupported substrate
    "price": labels_v2("policy_refusal", has_code=True), "ean": labels_v2("policy_refusal", has_code=True),
}

MEM = ["PVC", "TPO/FPO", "EPDM"]
THK = [1.2, 1.5, 1.8, 2.0]
MM = [80, 100, 120, 140, 160, 180, 200, 220, 240, 260, 300]
SYS = ["isofast", "isotak", "isoweld"]
OOS_THING = {"DE": ["Dämmplatten", "Dachbahnen", "Dachrinnen", "Solarmodule", "Dampfsperren"],
             "EN": ["insulation boards", "roofing membranes", "gutters", "solar panels", "vapour barriers"],
             "FR": ["panneaux isolants", "membranes d'étanchéité", "gouttières", "panneaux solaires", "pare-vapeur"],
             "IT": ["pannelli isolanti", "membrane impermeabili", "grondaie", "pannelli solari", "barriere al vapore"]}
CITY = ["Basel", "Zürich", "Bern", "Lausanne", "Lugano", "Luzern"]

# name: (labels, slots, {lang: pattern})
TPL: dict[str, tuple[dict, list[str], dict[str, str]]] = {
    # ---------------- lookup
    "lengths": (labels_v2("lookup", has_code=True), ["code"], {
        "DE": "In welchen Längen gibt es die {code}?", "EN": "Which lengths are available for the {code}?",
        "FR": "Quelles longueurs existent pour la {code} ?", "IT": "In quali lunghezze è disponibile la {code}?"}),
    "packing": (labels_v2("lookup", has_code=True), ["item"], {
        "DE": "Wie viele Stück sind in einer Packung {item}?", "EN": "How many pieces come in one pack of {item}?",
        "FR": "Combien de pièces par carton pour la {item} ?", "IT": "Quanti pezzi ci sono in una confezione di {item}?"}),
    "pullthrough": (labels_v2("lookup", structural=True), ["mem", "thk"], {
        "DE": "Welchen Durchzugswert hat eine {mem}-Bahn mit {thk} mm bei isoweld?",
        "EN": "What is the pull-through value of a {thk} mm {mem} membrane with isoweld?",
        "FR": "Quelle est la résistance au déboutonnage d'une membrane {mem} de {thk} mm avec isoweld ?",
        "IT": "Qual è il valore di strappo di una membrana {mem} da {thk} mm con isoweld?"}),
    # ---------------- compare
    "cmp_codes": (labels_v2("compare", has_code=True), ["code", "code2"], {
        "DE": "Worin unterscheiden sich {code} und {code2}?", "EN": "How does the {code} differ from the {code2}?",
        "FR": "Quelle différence entre la {code} et la {code2} ?", "IT": "Che differenza c'è tra {code} e {code2}?"}),
    "cmp_sys": (labels_v2("compare"), ["sys", "sys2"], {
        "DE": "Wann nehme ich {sys} und wann {sys2}?", "EN": "When should I use {sys} rather than {sys2}?",
        "FR": "Quand utiliser {sys} plutôt que {sys2} ?", "IT": "Quando conviene {sys} invece di {sys2}?"}),
    "cmp_sleeves": (labels_v2("compare", has_code=True), ["sleeve", "sleeve2"], {
        "DE": "Was ist der Unterschied zwischen der Tülle {sleeve} und der {sleeve2}?",
        "EN": "Sleeve {sleeve} versus {sleeve2}: what is different?",
        "FR": "Douille {sleeve} ou {sleeve2} : quelles différences ?",
        "IT": "Bussola {sleeve} o {sleeve2}: in cosa differiscono?"}),
    # ---------------- select
    "sel_buildup": (labels_v2("select", structural=True), ["mm", "sub"], {
        "DE": "Welche Schraube und welche Tülle brauche ich für {mm} mm Aufbau auf {sub}?",
        "EN": "Which fastener and sleeve do I need for a {mm} mm build-up on {sub}?",
        "FR": "Quelle vis et quelle douille pour une isolation de {mm} mm sur {sub} ?",
        "IT": "Quale vite e quale bussola servono per {mm} mm di isolamento su {sub}?"}),
    "sel_sleeve_len": (labels_v2("select", structural=True, has_code=True), ["sleeve", "mm", "sub"], {
        "DE": "Welche Länge der {sleeve} brauche ich bei {mm} mm Dämmung auf {sub}?",
        "EN": "What length of {sleeve} do I need for {mm} mm insulation on {sub}?",
        "FR": "Quelle longueur de {sleeve} pour {mm} mm d'isolant sur {sub} ?",
        "IT": "Che lunghezza di {sleeve} mi serve con {mm} mm di isolante su {sub}?"}),
    "sel_by_sub": (labels_v2("select"), ["sub"], {
        "DE": "Welche Befestiger habt ihr für {sub}?", "EN": "Which fasteners do you have for {sub}?",
        "FR": "Quelles fixations proposez-vous pour {sub} ?", "IT": "Quali fissaggi avete per {sub}?"}),
    "sel_combo": (labels_v2("select", has_code=True), ["code"], {
        "DE": "Welche Tüllen und Teller passen zur {code}?", "EN": "Which sleeves and plates go with the {code}?",
        "FR": "Quelles douilles et plaquettes vont avec la {code} ?", "IT": "Quali bussole e piastre si abbinano alla {code}?"}),
    "sel_board": (labels_v2("select"), ["board"], {
        "DE": "Welchen Teller nehme ich auf {board}?", "EN": "Which stress plate should I use on {board}?",
        "FR": "Quelle plaquette utiliser sur {board} ?", "IT": "Quale piastra devo usare su {board}?"}),
    # ---------------- install
    "rpm": (labels_v2("install", has_code=True), ["code", "sub"], {
        "DE": "Mit welcher Drehzahl setze ich die {code} in {sub}?", "EN": "What speed should I set the {code} at in {sub}?",
        "FR": "À quelle vitesse poser la {code} dans {sub} ?", "IT": "A che velocità devo avvitare la {code} in {sub}?"}),
    "tool": (labels_v2("install", has_code=True), ["code"], {
        "DE": "Mit welchem Setzgerät verarbeite ich die {code}?", "EN": "Which setting tool do I use for the {code}?",
        "FR": "Avec quel outil de pose installer la {code} ?", "IT": "Con quale avvitatore si posa la {code}?"}),
    "drill": (labels_v2("install", has_code=True), ["code", "sub"], {
        "DE": "Welchen Bohrer brauche ich zum Vorbohren für die {code} in {sub}?",
        "EN": "Which drill bit do I need to pre-drill for the {code} in {sub}?",
        "FR": "Quel foret pour pré-percer la {code} dans {sub} ?", "IT": "Che punta serve per preforare la {code} in {sub}?"}),
    "predrill": (labels_v2("install"), ["thk_board", "board", "sys"], {
        "DE": "Muss ich {thk_board} mm {board} mit {sys} vorbohren?", "EN": "Do I need to pre-drill {thk_board} mm {board} with {sys}?",
        "FR": "Faut-il pré-percer {board} de {thk_board} mm avec {sys} ?", "IT": "Devo preforare {board} da {thk_board} mm con {sys}?"}),
    # ---------------- policy_refusal
    "delivery": (labels_v2("policy_refusal", has_code=True), ["item"], {
        "DE": "Wie lange ist die Lieferzeit für die {item}?", "EN": "What is the delivery time for the {item}?",
        "FR": "Quel est le délai de livraison de la {item} ?", "IT": "Quali sono i tempi di consegna della {item}?"}),
    "stock": (labels_v2("policy_refusal", has_code=True), ["code"], {
        "DE": "Habt ihr die {code} gerade an Lager?", "EN": "Do you have the {code} in stock right now?",
        "FR": "Avez-vous la {code} en stock ?", "IT": "Avete la {code} a magazzino adesso?"}),
    "per_m2": (labels_v2("policy_refusal", structural=True, has_code=True), ["code", "zone"], {
        "DE": "Wie viele {code} brauche ich pro m² in Windzone {zone}?", "EN": "How many {code} per m² do I need in wind zone {zone}?",
        "FR": "Combien de {code} par m² en zone de vent {zone} ?", "IT": "Quante {code} al m² servono in zona vento {zone}?"}),
    "windload": (labels_v2("policy_refusal", structural=True), ["h"], {
        "DE": "Mit welcher Windlast muss ich bei {h} m Gebäudehöhe rechnen?", "EN": "What wind load do I have to design for on a {h} m tall building?",
        "FR": "Quelle charge de vent dois-je calculer pour un bâtiment de {h} m ?", "IT": "Che carico del vento devo calcolare per un edificio alto {h} m?"}),
    "pricelist": (labels_v2("policy_refusal"), ["sys"], {
        "DE": "Gibt es eine Preisliste für {sys}?", "EN": "Is there a price list for {sys}?",
        "FR": "Existe-t-il une liste de prix pour {sys} ?", "IT": "C'è un listino prezzi per {sys}?"}),
    # ---------------- out_of_scope
    "oos_supply": (labels_v2("out_of_scope"), ["thing"], {
        "DE": "Verkauft SFS auch {thing}?", "EN": "Does SFS also sell {thing}?",
        "FR": "SFS vend-il aussi des {thing} ?", "IT": "SFS vende anche {thing}?"}),
    "oos_roofer": (labels_v2("out_of_scope"), ["city"], {
        "DE": "Könnt ihr mir einen Dachdecker in {city} empfehlen?", "EN": "Can you recommend a roofer in {city}?",
        "FR": "Pouvez-vous me recommander un couvreur à {city} ?", "IT": "Mi consigliate un lattoniere a {city}?"}),
    "oos_membrane": (labels_v2("out_of_scope"), ["mem"], {
        "DE": "Welche {mem}-Dachbahn ist die beste für ein Gründach?", "EN": "Which {mem} roofing membrane brand is best for a green roof?",
        "FR": "Quelle marque de membrane {mem} est la meilleure pour une toiture végétalisée ?",
        "IT": "Qual è la migliore membrana {mem} per un tetto verde?"}),
    # ---------------- ask_back_needed
    "ab_no_sub": (labels_v2("ask_back_needed", "substrate", structural=True), ["mm"], {
        "DE": "Welche Schraubenlänge brauche ich bei {mm} mm Dämmung?", "EN": "What screw length do I need for {mm} mm of insulation?",
        "FR": "Quelle longueur de vis pour {mm} mm d'isolant ?", "IT": "Che lunghezza di vite serve per {mm} mm di isolante?"}),
    "ab_no_buildup": (labels_v2("ask_back_needed", "buildup_mm", structural=True), ["sub"], {
        "DE": "Wie lang muss die Tülle auf {sub} sein?", "EN": "How long does the sleeve need to be on {sub}?",
        "FR": "Quelle longueur de douille faut-il sur {sub} ?", "IT": "Quanto deve essere lunga la bussola su {sub}?"}),
    "ab_no_product_rpm": (labels_v2("ask_back_needed", "product_code"), ["sub"], {
        "DE": "Welche Drehzahl stelle ich am Schrauber für {sub} ein?", "EN": "What speed do I set on the screwdriver for {sub}?",
        "FR": "Quelle vitesse régler sur la visseuse pour {sub} ?", "IT": "Che velocità imposto sull'avvitatore per {sub}?"}),
    "ab_no_product_fit": (labels_v2("ask_back_needed", "product_code"), ["mm"], {
        "DE": "Passt die {mm}er Tülle zu der Schraube, die wir noch haben?", "EN": "Will the {mm} sleeve fit the screws we have left over?",
        "FR": "La douille de {mm} va-t-elle avec les vis qui nous restent ?", "IT": "La bussola da {mm} va bene con le viti che ci sono rimaste?"}),
    "ab_no_membrane": (labels_v2("ask_back_needed", "membrane", structural=True), ["thk"], {
        "DE": "Welchen Durchzugswert hat isoweld bei einer {thk} mm Bahn?", "EN": "What pull-through value does isoweld reach with a {thk} mm membrane?",
        "FR": "Quelle valeur de déboutonnage avec isoweld pour une membrane de {thk} mm ?",
        "IT": "Che valore di strappo ha isoweld con una membrana da {thk} mm?"}),
    # ---------------- open
    "open_colour": (labels_v2("open", has_code=True), ["code"], {
        "DE": "Gibt es die {code} auch lackiert oder in Farbe?", "EN": "Is the {code} also available painted or coloured?",
        "FR": "La {code} existe-t-elle aussi en version laquée ?", "IT": "La {code} esiste anche verniciata?"}),
    "open_material": (labels_v2("lookup", has_code=True), ["code"], {
        "DE": "Aus welchem Material ist die {code} und wie ist sie beschichtet?", "EN": "What is the {code} made of and how is it coated?",
        "FR": "En quel matériau est la {code} et quel est son revêtement ?", "IT": "Di che materiale è la {code} e com'è rivestita?"}),
    "open_dop": (labels_v2("open", has_code=True), ["code"], {
        "DE": "Wo finde ich die Leistungserklärung für die {code}?", "EN": "Where can I find the declaration of performance for the {code}?",
        "FR": "Où trouver la déclaration de performance de la {code} ?", "IT": "Dove trovo la dichiarazione di prestazione della {code}?"}),
    "open_safety": (labels_v2("open"), ["sys"], {
        "DE": "Welche Sicherheitshinweise gelten beim Arbeiten mit dem {sys} Gerät?", "EN": "Which safety instructions apply when working with the {sys} machine?",
        "FR": "Quelles consignes de sécurité pour travailler avec l'appareil {sys} ?",
        "IT": "Quali avvertenze di sicurezza valgono per l'apparecchio {sys}?"}),
}


def _fmt(x, lang):
    s = str(int(x)) if float(x).is_integer() else str(x)
    return s if lang == "EN" else s.replace(".", ",")


def _pools(rng: random.Random) -> dict:
    prods = T.q("SELECT code, family FROM product WHERE private_label IS NULL")
    fam = {r["code"]: r["family"] for r in prods}
    items = T.q("SELECT v.item, v.code FROM variant v JOIN product p ON p.code=v.code "
                "WHERE p.private_label IS NULL AND v.discontinued=0 AND v.mat_no IS NOT NULL")
    boards = [r["board"] for r in T.q("SELECT DISTINCT board FROM predrill")]
    return {"fam": fam, "fasteners": [c for c, f in fam.items() if f == "fastener"],
            "sleeves": [c for c, f in fam.items() if f == "sleeve"], "codes": list(fam), "items": items,
            "boards": boards}


def _family(code: str | None, fam: dict) -> str:
    if not code:
        return "none"
    base = code.split("-")[0].rstrip("0123456789") or code
    return f"{fam.get(code, 'item')}:{base}"


def make(n_per: int = 12, seed: int = 21, table: dict | None = None, prefix: str = "v2seed",
         source: str = "template_v2") -> list[dict]:
    rng = random.Random(seed)
    P = _pools(rng)
    out = []
    for name, (lab, slots, pats) in (TPL if table is None else table).items():
        seen = set()
        for k in range(n_per * 3):
            if len([o for o in out if o["template"] == name]) >= n_per:
                break
            lang = LANGS[k % 4]
            v, fam_code, fam_other = {}, None, None
            for s in slots:
                if s in ("code", "code2"):
                    pool = P["fasteners"] if s == "code" or v.get("code") in P["fasteners"] else P["codes"]
                    c = rng.choice([x for x in pool if x != v.get("code")])
                    v[s] = c
                    fam_code = fam_code or c
                elif s in ("sleeve", "sleeve2"):
                    v[s] = rng.choice([x for x in P["sleeves"] if x != v.get("sleeve")])
                    fam_code = fam_code or v[s]
                elif s == "item":
                    it = rng.choice(P["items"])
                    v[s], fam_code = it["item"], it["code"]
                elif s == "sub":
                    key = rng.choice(list(SUB))
                    v[s], fam_other = SUB[key][lang], key
                elif s in ("sys", "sys2"):
                    v[s] = rng.choice([x for x in SYS if x != v.get("sys")])
                    fam_other = fam_other or v[s]
                elif s == "mem":
                    v[s] = rng.choice(MEM)
                    fam_other = fam_other or v[s]
                elif s == "thk":
                    v[s] = _fmt(rng.choice(THK), lang)
                elif s == "thk_board":
                    v[s] = _fmt(rng.choice([12.5, 15, 10, 6.35, 12.7]), lang)
                elif s == "board":
                    v[s] = rng.choice(P["boards"])
                    fam_other = fam_other or v[s].split()[0]
                elif s == "mm":
                    v[s] = str(rng.choice(MM))
                elif s == "zone":
                    v[s] = str(rng.choice([1, 2, 3, 4]))
                elif s == "h":
                    v[s] = str(rng.choice([8, 12, 18, 24, 30, 45]))
                elif s == "thing":
                    v[s] = rng.choice(OOS_THING[lang])
                    fam_other = OOS_THING["EN"][OOS_THING[lang].index(v[s])]
                elif s == "city":
                    v[s] = rng.choice(CITY)
            q = pats[lang].format(**v)
            if q in seen:
                continue
            seen.add(q)
            family = _family(fam_code, P["fam"]) if fam_code else f"x:{fam_other or 'none'}"
            out.append({"id": hashlib.sha1(f"{prefix}|{q}".encode()).hexdigest()[:12], "question": q, "lang": lang,
                        "source": source, "template": name, "family": family, "gold": lab,
                        "label_src": "template"})
    return out


def old_seeds() -> list[dict]:
    """Old synth seeds (and their 8B paraphrases) from data/reflex/questions.jsonl with their template label."""
    from .build import QFILE
    from .data import _family as page_family
    qs = {}
    for line in QFILE.open():
        try:
            q = json.loads(line)
            qs[q["id"]] = q
        except json.JSONDecodeError:
            continue
    out = []
    for q in qs.values():
        if not q.get("question"):
            continue
        base = qs.get(q.get("parent", ""), q) if q.get("parent") else q
        cat = base.get("seed_category")
        if cat not in OLD_SEED:
            continue
        out.append({"id": q["id"], "question": q["question"], "lang": q.get("lang", "EN"),
                    "source": "registry_seed" if q["source"] == "registry_seed" else "variant_v1",
                    "parent": q.get("parent"), "template": f"synth:{cat}", "family": page_family(base.get("src")),
                    "gold": OLD_SEED[cat], "label_src": "template" if q["source"] == "registry_seed" else "inherited"})
    return out


# ---------------------------------------------------------------- v2.1 contrastive TRAINING templates
# Designed after seeing v2 errors (needs_clarification / missing_slot). Written from the template definitions in new
# wordings, not from any gold / eval item; their seeds are forced into train / cal (data_v2.seeds), never eval.
# Pairs: the same question with the slot given vs missing; availability / ordering phrasings as policy_refusal.
CTR_FILE = REFLEX_DATA / "v21_ctr_seeds.jsonl"
CTR: dict[str, tuple[dict, list[str], dict[str, str]]] = {
    "ctr_pt_given": (labels_v2("lookup", structural=True), ["mem", "thk"], {
        "DE": "Wie viel Durchzugskraft schafft isoweld auf einer {mem}-Bahn von {thk} mm?",
        "EN": "How much pull-through resistance does isoweld give on a {thk} mm {mem} membrane?",
        "FR": "Quelle force de déboutonnage atteint isoweld sur une membrane {mem} de {thk} mm ?",
        "IT": "Quanta resistenza allo strappo dà isoweld su una membrana {mem} da {thk} mm?"}),
    "ctr_pt_missing": (labels_v2("ask_back_needed", "membrane", structural=True), ["thk"], {
        "DE": "Wie viel Durchzugskraft schafft isoweld auf einer Bahn von {thk} mm?",
        "EN": "How much pull-through resistance does isoweld give on a {thk} mm membrane?",
        "FR": "Quelle force de déboutonnage atteint isoweld sur une membrane de {thk} mm ?",
        "IT": "Quanta resistenza allo strappo dà isoweld su una membrana da {thk} mm?"}),
    "ctr_len_given": (labels_v2("select", structural=True), ["mm", "sub"], {
        "DE": "Wie lang muss der Befestiger bei {mm} mm Aufbau auf {sub} sein?",
        "EN": "How long does the fastener need to be for a {mm} mm build-up on {sub}?",
        "FR": "Quelle longueur de fixation faut-il pour un complexe de {mm} mm sur {sub} ?",
        "IT": "Quanto deve essere lungo il fissaggio per un pacchetto di {mm} mm su {sub}?"}),
    "ctr_len_nosub": (labels_v2("ask_back_needed", "substrate", structural=True), ["mm"], {
        "DE": "Wie lang muss der Befestiger bei {mm} mm Aufbau sein?",
        "EN": "How long does the fastener need to be for a {mm} mm build-up?",
        "FR": "Quelle longueur de fixation faut-il pour un complexe de {mm} mm ?",
        "IT": "Quanto deve essere lungo il fissaggio per un pacchetto di {mm} mm?"}),
    "ctr_len_nobuild": (labels_v2("ask_back_needed", "buildup_mm", structural=True), ["sub"], {
        "DE": "Wie lang muss der Befestiger auf {sub} sein?",
        "EN": "How long does the fastener need to be on {sub}?",
        "FR": "Quelle longueur de fixation faut-il sur {sub} ?",
        "IT": "Quanto deve essere lungo il fissaggio su {sub}?"}),
    "ctr_rpm_given": (labels_v2("install", has_code=True), ["code"], {
        "DE": "Auf welche Drehzahl stelle ich den Schrauber für die {code}?",
        "EN": "Which screwdriver speed is right for the {code}?",
        "FR": "Quel régime de vissage pour la {code} ?", "IT": "Quale numero di giri per la {code}?"}),
    "ctr_rpm_missing": (labels_v2("ask_back_needed", "product_code"), ["sub"], {
        "DE": "Auf welche Drehzahl stelle ich den Schrauber für diese Schrauben in {sub}?",
        "EN": "Which screwdriver speed is right for these screws in {sub}?",
        "FR": "Quel régime de vissage pour ces vis dans {sub} ?", "IT": "Quale numero di giri per queste viti in {sub}?"}),
    "ctr_fit_given": (labels_v2("select", has_code=True), ["sleeve", "code"], {
        "DE": "Passt die {sleeve} zur {code}?", "EN": "Does the {sleeve} go with the {code}?",
        "FR": "La {sleeve} est-elle compatible avec la {code} ?", "IT": "La {sleeve} è compatibile con la {code}?"}),
    "ctr_fit_missing": (labels_v2("ask_back_needed", "product_code", has_code=True), ["sleeve"], {
        "DE": "Passt die {sleeve} zu unseren Schrauben?", "EN": "Does the {sleeve} go with our screws?",
        "FR": "La {sleeve} est-elle compatible avec nos vis ?", "IT": "La {sleeve} è compatibile con le nostre viti?"}),
    "ctr_avail_code": (labels_v2("policy_refusal", has_code=True), ["code"], {
        "DE": "Ist die {code} aktuell lieferbar?", "EN": "Is the {code} available to order at the moment?",
        "FR": "La {code} est-elle disponible actuellement ?", "IT": "La {code} è disponibile in questo momento?"}),
    "ctr_avail_qty": (labels_v2("policy_refusal", has_code=True), ["code"], {
        "DE": "Könnt ihr mir 500 Stück {code} bis Freitag liefern?", "EN": "Can you ship 500 pieces of {code} by Friday?",
        "FR": "Pouvez-vous livrer 500 pièces de {code} d'ici vendredi ?",
        "IT": "Potete consegnarmi 500 pezzi di {code} entro venerdì?"}),
    "ctr_avail_sys": (labels_v2("policy_refusal"), ["sys"], {
        "DE": "Sind {sys}-Teile im Moment vorrätig?", "EN": "Are {sys} parts available from stock at the moment?",
        "FR": "Les pièces {sys} sont-elles disponibles en ce moment ?", "IT": "I componenti {sys} sono in pronta consegna?"}),
}


def make_ctr() -> list[dict]:
    rows = make(n_per=12, seed=211, table=CTR, prefix="v21ctr", source="template_v21")
    with CTR_FILE.open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def main() -> None:
    import sys
    if "--ctr" in sys.argv:
        from collections import Counter
        r = make_ctr()
        print(len(r), Counter(x["template"] for x in r))
        return
    seeds = make()
    with SEEDS_FILE.open("w") as f:
        for s in seeds:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    from collections import Counter
    print(len(seeds), Counter(s["gold"]["intent"] for s in seeds))
    o = old_seeds()
    print("old seeds", len(o), Counter(s["gold"]["intent"] for s in o))


if __name__ == "__main__":
    main()
