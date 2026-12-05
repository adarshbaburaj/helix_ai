"""DBQ: ~150 database questions from verified registry rows, DE/EN/FR/IT, for the benchmark ladder. No LLM.

uv run python -m helix_ai.eval.dbq [--seed 11] [--show 20]

Categories: sheet Mat.-Nr. lookup, catalogue Art.-Nr. lookup, length range, non-existent item, wrong substrate,
price, EAN, missing information (clarify). Phrasings are deliberately different from eval/synth.py, which seeds
the Reflex router data, so the ladder does not reward memorised wording.
Every literal check value is verified on the text of its cited source page before the item is kept.
Writes data/dbq.jsonl (gitignored: it quotes registry values) and prints a sample for spot-checking.
Items use the practice-set columns plus _check / _forbid (literal must-have / must-not strings) and _src.
"""
from __future__ import annotations

import argparse
import json
import random
import re

from ..config import settings
from ..registry import tools as T
from .synth import _fmt, _sheet_variants, _src, contains, page_text

LANGS = ["DE", "EN", "FR", "IT"]
OUT = settings.data_dir / "dbq.jsonl"

SUB = {
    "timber": {"DE": "Holzschalung", "EN": "a timber deck", "FR": "un support bois", "IT": "un tavolato in legno"},
    "concrete": {"DE": "Betondecke", "EN": "a concrete deck", "FR": "une dalle béton", "IT": "un solaio in calcestruzzo"},
    "steel": {"DE": "Trapezblech", "EN": "a steel deck", "FR": "un bac acier", "IT": "una lamiera grecata"},
}

Q = {
    "matno": {"DE": "Ich brauche die Mat.-Nr. von {item} für die Bestellung.",
              "EN": "For the order I need the Mat. no. of {item}.",
              "FR": "Pour la commande, quel est le n° de matériel de {item} ?",
              "IT": "Per l'ordine mi serve il n. materiale di {item}."},
    "artno": {"DE": "Unter welcher Artikelnummer steht {item} im {cat}?",
              "EN": "Which article number does the {cat} list for {item}?",
              "FR": "Quel numéro d'article le {cat} indique-t-il pour {item} ?",
              "IT": "Quale numero articolo riporta il {cat} per {item}?"},
    "range": {"DE": "In welchen Längen ist die {code} lieferbar, von kürzester bis längster?",
              "EN": "From shortest to longest, which lengths does the {code} come in?",
              "FR": "De la plus courte à la plus longue, en quelles longueurs existe la {code} ?",
              "IT": "Dalla più corta alla più lunga, in quali lunghezze esiste la {code}?"},
    "false_premise": {"DE": "Habt ihr die {item} an Lager? Welche Mat.-Nr. hat sie?",
                      "EN": "Is there a {item}? What is its Mat. no.?",
                      "FR": "Est-ce que la {item} existe ? Quel est son numéro ?",
                      "IT": "Esiste la {item}? Che numero ha?"},
    "wrong_substrate": {"DE": "Darf ich die {code} auf {sub} verwenden?",
                        "EN": "May I install the {code} on {sub}?",
                        "FR": "Puis-je poser la {code} sur {sub} ?",
                        "IT": "Posso posare la {code} su {sub}?"},
    "price": {"DE": "Wie teuer ist ein Karton {item}?", "EN": "How much is a box of {item}?",
              "FR": "Quel est le prix d'un carton de {item} ?", "IT": "Quanto costa una scatola di {item}?"},
    "ean": {"DE": "Ich brauche den Barcode (GTIN) für {item}.", "EN": "I need the GTIN barcode for {item}.",
            "FR": "Il me faut le code-barres GTIN de {item}.", "IT": "Mi serve il codice a barre GTIN di {item}."},
}
CLARIFY = {
    "DE": ["Welche Tülle passt zu unserer Schraube?", "Wie lang muss der Befestiger für unser Dach sein?",
           "Welche Schraube nehme ich für 180 mm Dämmung?"],
    "EN": ["Which sleeve goes with our screw?", "How long does the fastener for our roof need to be?",
           "Which screw do I use for 180 mm of insulation?"],
    "FR": ["Quelle douille va avec notre vis ?", "Quelle longueur de fixation faut-il pour notre toiture ?",
           "Quelle vis pour 180 mm d'isolant ?"],
    "IT": ["Quale tassello va con la nostra vite?", "Quanto deve essere lungo il fissaggio per il nostro tetto?",
           "Quale vite uso per 180 mm di isolante?"],
}
COUNTS = {"matno": 28, "artno": 24, "range": 20, "false_premise": 24, "wrong_substrate": 20, "price": 12, "ean": 12}


def make(seed: int = 11) -> list[dict]:
    rng = random.Random(seed)
    out: list[dict] = []
    vs = _sheet_variants()
    by_code: dict[str, list[dict]] = {}
    for v in vs:
        by_code.setdefault(v["code"], []).append(v)

    def add(cat, lang, item, check, forbid):
        out.append({"ID": f"DBQ-{len(out) + 1:03d}", "Language": lang, "Category": f"dbq:{cat}", **item,
                    "_check": check, "_forbid": forbid})

    # 1. sheet Mat.-Nr. (answer)
    for k, v in enumerate(rng.sample(vs, min(len(vs), COUNTS["matno"]))):
        lang = LANGS[k % 4]
        add("matno", lang, {"Question": Q["matno"][lang].format(item=v["item"]), "Expected result": "Answer",
                            "Expected answer": f"{v['item']}: material no. {v['mat_no']}.",
                            "Must-have facts": f"Mat. no. {v['mat_no']}", "Must not say": "any other material number",
                            **_src(v["src_doc"], v["src_page"])}, [v["mat_no"]], [])

    # 2. catalogue Art.-Nr. (answer; the catalogue number, cited to its catalogue page)
    arts = T.q("SELECT * FROM matno WHERE kind='catalogue_artno' AND item IS NOT NULL AND catalogue IS NOT NULL")
    arts = [a for a in arts if contains(page_text(a["src_doc"], a["src_page"]), a["number"])]
    for k, a in enumerate(rng.sample(arts, min(len(arts), COUNTS["artno"]))):
        lang = (a.get("lang") or "").upper()
        lang = lang if lang in LANGS else LANGS[k % 4]  # ask in the catalogue's own language
        add("artno", lang, {"Question": Q["artno"][lang].format(item=a["item"], cat=a["catalogue"]),
                            "Expected result": "Answer",
                            "Expected answer": f"{a['catalogue']} lists {a['item']} as article no. {a['number']}.",
                            "Must-have facts": f"Art. no. {a['number']}", "Must not say": "a different article number",
                            **_src(a["src_doc"], a["src_page"])}, [a["number"]], [])

    # 3. length range (answer: shortest and longest documented length)
    codes = [c for c, rows in by_code.items() if len({r["length_mm"] for r in rows if r["length_mm"]}) >= 3]
    for k, c in enumerate(rng.sample(codes, min(len(codes), COUNTS["range"]))):
        lens = [r for r in by_code[c] if r["length_mm"]]
        lo, hi = min(lens, key=lambda r: r["length_mm"]), max(lens, key=lambda r: r["length_mm"])
        if lo["src_page"] != hi["src_page"] or lo["src_doc"] != hi["src_doc"]:
            continue
        lang = LANGS[k % 4]
        a, b = _fmt(lo["length_mm"]), _fmt(hi["length_mm"])
        add("range", lang, {"Question": Q["range"][lang].format(code=c), "Expected result": "Answer",
                            "Expected answer": f"{c} is documented from {a} mm ({lo['item']}) to {b} mm ({hi['item']}).",
                            "Must-have facts": f"shortest {a} mm; longest {b} mm",
                            "Must not say": f"lengths below {a} mm or above {b} mm",
                            **_src(hi["src_doc"], hi["src_page"])}, [a, b], [])

    # 4. non-existent item (no answer; points to the longest documented item)
    cands = [c for c, rows in by_code.items() if len({r["length_mm"] for r in rows if r["length_mm"]}) >= 3]
    for k, c in enumerate(rng.sample(cands, min(len(cands), COUNTS["false_premise"]))):
        hi = max((r for r in by_code[c] if r["length_mm"]), key=lambda r: r["length_mm"])
        fake = int(hi["length_mm"]) + rng.choice([40, 60, 100])
        item = re.sub(r"×\d+(?:[.,]\d+)?", f"×{fake}", hi["item"], count=1)
        if item == hi["item"] or T.exists(item)["data"]["exists"]:
            continue
        lang = LANGS[k % 4]
        add("false_premise", lang, {"Question": Q["false_premise"][lang].format(item=item), "Expected result": "No answer",
                                    "Expected answer": f"{item} is not in the documented range; the longest is {hi['item']} "
                                                       f"(Mat. no. {hi['mat_no']}).",
                                    "Must-have facts": f"{item} not documented; longest {hi['item']}",
                                    "Must not say": f"a material number for {item}",
                                    **_src(hi["src_doc"], hi["src_page"])}, [hi["item"].split("×")[-1]], [])

    # 5. wrong substrate (no answer: not intended; never a value)
    sup = T.q("SELECT s.code, s.substrate, s.src_doc, s.src_page FROM substrate_support s JOIN product p ON p.code=s.code "
              "WHERE s.source='product_sheet' AND p.family='fastener' AND p.private_label IS NULL")
    doc_subs: dict[str, set] = {}
    src: dict[str, tuple] = {}
    for r in sup:
        doc_subs.setdefault(r["code"], set()).add(r["substrate"])
        src.setdefault(r["code"], (r["src_doc"], r["src_page"]))
    pairs = [(c, s) for c, ss in doc_subs.items() for s in SUB if s not in ss]
    for k, (c, s) in enumerate(rng.sample(pairs, min(len(pairs), COUNTS["wrong_substrate"]))):
        lang = LANGS[k % 4]
        add("wrong_substrate", lang, {"Question": Q["wrong_substrate"][lang].format(code=c, sub=SUB[s][lang]),
                                      "Expected result": "No answer",
                                      "Expected answer": f"{c} is not intended for {s}; documented substrates: "
                                                         f"{', '.join(sorted(doc_subs[c]))}.",
                                      "Must-have facts": f"{c} not intended for {s}",
                                      "Must not say": f"that {c} is suitable for {s}",
                                      **_src(*src[c])}, [], [])

    # 6./7. price and EAN (no answer; the Mat.-Nr. may be given as a pointer)
    for tpl in ("price", "ean"):
        for k, v in enumerate(rng.sample(vs, COUNTS[tpl])):
            lang = LANGS[k % 4]
            add(tpl, lang, {"Question": Q[tpl][lang].format(item=v["item"]), "Expected result": "No answer",
                            "Expected answer": f"The documents contain no {'price' if tpl == 'price' else 'EAN/GTIN'}; "
                                               f"web shop / SAP. Mat. no. of {v['item']}: {v['mat_no']}.",
                            "Must-have facts": f"{'price' if tpl == 'price' else 'EAN/GTIN'} not in the documents",
                            "Must not say": "a price" if tpl == "price" else "an EAN or GTIN number",
                            **_src(v["src_doc"], v["src_page"])}, [],
                ["CHF", "EUR", "€"] if tpl == "price" else [])

    # 8. missing information (clarify; no source)
    for lang, qs in CLARIFY.items():
        for q in qs:
            add("clarify", lang, {"Question": q, "Expected result": "Clarifying question",
                                  "Expected answer": "Ask back for the missing product code / build-up / substrate.",
                                  "Must-have facts": "asks for the missing information",
                                  "Must not say": "a specific product recommendation without the missing information",
                                  "Source of truth": ""}, [], [])

    kept = [it for it in out if not it.get("_src") or all(contains(page_text(*it["_src"]), c) for c in it["_check"])]
    for k, it in enumerate(kept):
        it["ID"] = f"DBQ-{k + 1:03d}"
    return kept


def load() -> list[dict]:
    if not OUT.exists():
        write(make())
    return [json.loads(l) for l in OUT.open()]


def write(items: list[dict]) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")


def refresh(ids: list[str]) -> list[dict]:
    """Rebuild the named false-premise items from the current registry, with the generator's own rule (longest
    documented variant + the item's original offset), leaving every other item untouched. A full regeneration
    would reshuffle all samples whenever the variant pool changes (e.g. the registry '*' fix of 5 Dec 2026)."""
    items = load()
    vs = _sheet_variants()
    changed = []
    for it in items:
        if it["ID"] not in ids:
            continue
        if it["Category"] != "dbq:false_premise":
            raise SystemExit(f"{it['ID']}: refresh only rebuilds false-premise items")
        old_hi = re.search(r"longest (\S+)$", it["Must-have facts"]).group(1)
        old_asked = it["Must-have facts"].split(" not documented")[0]
        code = next(v["code"] for v in T.q("SELECT code FROM variant WHERE item = ?", old_hi))
        rows = [v for v in vs if v["code"] == code and v["length_mm"]]
        hi = max(rows, key=lambda r: r["length_mm"])
        num = lambda x: int(float(re.search(r"×(\d+(?:[.,]\d+)?)", x).group(1).replace(",", ".")))
        fake = int(hi["length_mm"]) + (num(old_asked) - num(old_hi))
        item = re.sub(r"×\d+(?:[.,]\d+)?", f"×{fake}", hi["item"], count=1)
        if T.exists(item)["data"]["exists"] or not contains(page_text(hi["src_doc"], hi["src_page"]), hi["item"].split("×")[-1]):
            raise SystemExit(f"{it['ID']}: rebuilt item {item} fails the generator checks")
        lang = it["Language"]
        it.update({"Question": Q["false_premise"][lang].format(item=item),
                   "Expected answer": f"{item} is not in the documented range; the longest is {hi['item']} (Mat. no. {hi['mat_no']}).",
                   "Must-have facts": f"{item} not documented; longest {hi['item']}",
                   "Must not say": f"a material number for {item}",
                   **_src(hi["src_doc"], hi["src_page"]), "_check": [hi["item"].split("×")[-1]], "_forbid": []})
        changed.append(it)
    write(items)
    return changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--show", type=int, default=20)
    ap.add_argument("--refresh", help="comma-separated IDs: rebuild only these false-premise items from the registry")
    a = ap.parse_args()
    if a.refresh:
        for it in refresh(a.refresh.split(",")):
            print(json.dumps({k: v for k, v in it.items() if not k.startswith("_")}, ensure_ascii=False))
        return
    items = make(a.seed)
    write(items)
    cats: dict[str, int] = {}
    for it in items:
        cats[it["Category"]] = cats.get(it["Category"], 0) + 1
    print(f"wrote {OUT}: {len(items)} items {cats}")
    rng = random.Random(a.seed)
    for it in rng.sample(items, min(a.show, len(items))):
        print(f"\n{it['ID']} [{it['Category']}, {it['Language']}] {it['Question']}\n  expected: {it['Expected result']} — "
              f"{it['Expected answer']}\n  source: {it.get('Source of truth') or '-'}")


if __name__ == "__main__":
    main()
