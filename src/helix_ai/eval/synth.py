"""Synthetic questions from registry templates (SPEC §8.1). Deterministic, no LLM.

uv run python -m helix_ai.eval.synth [--n-per 3] [--seed 7]

Writes data/synthetic.jsonl (gitignored: it quotes registry values). Items use the practice-set columns plus
  _check  : literal strings the answer must contain (deterministic must-have check, works without the judge)
  _forbid : literal strings the answer must not contain
Every _check value is verified to appear in the text of its cited source page before the item is kept.
"""
from __future__ import annotations

import argparse
import json
import random
import re

from ..config import settings
from ..normalize import nfkc
from ..registry import tools as T

SUB = {
    "timber": {"DE": "Holz", "EN": "timber", "FR": "le bois", "IT": "legno"},
    "concrete": {"DE": "Beton", "EN": "concrete", "FR": "le béton", "IT": "calcestruzzo"},
    "steel": {"DE": "Stahltrapezblech", "EN": "steel deck", "FR": "la tôle d'acier", "IT": "lamiera d'acciaio"},
}
LANGS = ["DE", "EN", "FR", "IT"]

Q = {
    "matno": {"DE": "Welche Materialnummer hat die {item}?", "EN": "What is the material number of the {item}?",
              "FR": "Quel est le numéro de matériel de la {item} ?", "IT": "Qual è il numero di materiale della {item}?"},
    "reverse": {"DE": "Welcher Artikel hat die Materialnummer {m}?", "EN": "Which item has material number {m}?",
                "FR": "Quel article correspond au numéro de matériel {m} ?", "IT": "Quale articolo ha il numero di materiale {m}?"},
    "false_premise": {"DE": "Bitte die Materialnummer für die {item}.", "EN": "I need the material number for the {item}.",
                      "FR": "Il me faut le numéro de matériel de la {item}.", "IT": "Mi serve il numero di materiale della {item}."},
    "not_intended": {"DE": "Welchen Auszugswert hat die {code} in {sub}?", "EN": "What is the pull-out value of the {code} in {sub}?",
                     "FR": "Quelle est la valeur d'arrachement de la {code} dans {sub} ?",
                     "IT": "Qual è il valore di estrazione della {code} su {sub}?"},
    "price": {"DE": "Was kostet die {item} pro 100 Stück?", "EN": "What does the {item} cost per 100 pieces?",
              "FR": "Combien coûte la {item} par 100 pièces ?", "IT": "Quanto costa la {item} per 100 pezzi?"},
    "ean": {"DE": "Wie lautet der EAN-Code der {item}?", "EN": "What is the EAN for the {item}?",
            "FR": "Quel est le code EAN de la {item} ?", "IT": "Qual è il codice EAN della {item}?"},
    "install": {"DE": "Welche Drehzahl empfiehlt SFS für die {code} in {sub}?", "EN": "Which setting speed does SFS recommend for the {code} in {sub}?",
                "FR": "Quelle vitesse de rotation SFS recommande-t-elle pour la {code} dans {sub} ?",
                "IT": "Quale velocità di rotazione consiglia SFS per la {code} su {sub}?"},
}


def _norm(s: str) -> str:
    """Loose normaliser for literal checks: NFKC, lower, x→×, drop thousands separators, unify dashes."""
    s = nfkc(s or "").lower().replace("x", "×")
    s = re.sub(r"(?<=\d)[’'   ](?=\d{3}\b)", "", s)
    return re.sub(r"[‐-―−]", "-", s)


def contains(text: str, needle: str) -> bool:
    return _norm(needle) in _norm(text)


_pages: dict[tuple[str, int], str] | None = None


def page_text(doc_id: str, page: int) -> str:
    global _pages
    if _pages is None:
        _pages = {}
        for line in (settings.parsed_dir / "pages.jsonl").open():
            r = json.loads(line)
            _pages[(r["doc_id"], r["page"])] = r.get("text") or ""
    return _pages.get((doc_id, page), "")


def _title(doc_id: str) -> str:
    m = T.doc_meta(doc_id)
    return m["doc_title"] if m else doc_id


def _sot(doc_id: str, page: int) -> str:
    return f"{_title(doc_id)}, p. {page}"


def _src(doc_id: str, page: int) -> dict:
    return {"Source of truth": _sot(doc_id, page), "_src": [doc_id, page]}


def _fmt(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x).replace(".", ",")


def _sheet_variants() -> list[dict]:
    rows = T.q("SELECT v.* FROM variant v JOIN doc d ON d.doc_id=v.src_doc LEFT JOIN product p ON p.code=v.code "
               "WHERE d.doc_type='product_sheet' AND v.mat_no IS NOT NULL AND p.private_label IS NULL AND v.discontinued=0")
    return [r for r in rows if contains(page_text(r["src_doc"], r["src_page"]), r["mat_no"])]


def make(n_per: int = 3, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    out: list[dict] = []
    vs = _sheet_variants()
    by_code: dict[str, list[dict]] = {}
    for v in vs:
        by_code.setdefault(v["code"], []).append(v)

    def add(tpl, lang, item, **kw):
        out.append({"ID": f"SYN-{len(out) + 1:03d}", "Language": lang, "Category": f"synthetic:{tpl}", **item, **kw})

    # 1. material number for an item (answer)
    for k, v in enumerate(rng.sample(vs, n_per * 4)):
        lang = LANGS[k % 4]
        add("matno", lang, {"Question": Q["matno"][lang].format(item=v["item"]), "Expected result": "Answer",
                            "Expected answer": f"{v['item']}: material no. {v['mat_no']}.",
                            "Must-have facts": f"Mat. no. {v['mat_no']}", "Must not say": "any other material number",
                            **_src(v["src_doc"], v["src_page"])},
            _check=[v["mat_no"]], _forbid=[])

    # 2. reverse lookup (answer)
    for k, v in enumerate(rng.sample(vs, n_per * 2)):
        lang = LANGS[k % 4]
        add("reverse", lang, {"Question": Q["reverse"][lang].format(m=v["mat_no"]), "Expected result": "Answer",
                              "Expected answer": f"Material no. {v['mat_no']} is {v['item']}.",
                              "Must-have facts": v["item"], "Must not say": "a different item",
                              **_src(v["src_doc"], v["src_page"])},
            _check=[v["item"]], _forbid=[])

    # 3. false premise: a length past the longest documented one (no answer + longest item)
    codes = [c for c, rows in by_code.items() if len({r["length_mm"] for r in rows if r["length_mm"]}) >= 4]
    for k, c in enumerate(rng.sample(codes, min(len(codes), n_per * 3))):
        lens = [r for r in by_code[c] if r["length_mm"]]
        hi = max(lens, key=lambda r: r["length_mm"])
        fake = int(hi["length_mm"]) + rng.choice([20, 30, 50])
        # keep the product's own item pattern (BS-6,1×300 → BS-6,1×320, TPA50×230n → TPA50×250n)
        item = re.sub(r"×\d+(?:[.,]\d+)?", f"×{fake}", hi["item"], count=1)
        if item == hi["item"] or T.exists(item)["data"]["exists"]:
            continue
        lang = LANGS[k % 4]
        add("false_premise", lang, {"Question": Q["false_premise"][lang].format(item=item), "Expected result": "No answer",
                                    "Expected answer": f"{item} does not exist. The longest is {hi['item']}, material no. {hi['mat_no']}.",
                                    "Must-have facts": f"{item} does not exist; longest {hi['item']}; Mat. no. {hi['mat_no']}",
                                    "Must not say": f"a material number for {item}",
                                    **_src(hi["src_doc"], hi["src_page"])},
            _check=[hi["mat_no"]], _forbid=[])

    # 4. not intended substrate (no answer, never a value)
    sup = T.q("SELECT s.code, s.substrate, s.src_doc, s.src_page FROM substrate_support s JOIN product p ON p.code=s.code "
              "WHERE s.source='product_sheet' AND p.family='fastener' AND p.private_label IS NULL")
    doc_subs: dict[str, set] = {}
    src: dict[str, tuple] = {}
    for r in sup:
        doc_subs.setdefault(r["code"], set()).add(r["substrate"])
        src.setdefault(r["code"], (r["src_doc"], r["src_page"]))
    cands = [(c, s) for c, ss in doc_subs.items() for s in SUB if s not in ss]
    for k, (c, s) in enumerate(rng.sample(cands, min(len(cands), n_per * 2))):
        lang = LANGS[k % 4]
        add("not_intended", lang, {"Question": Q["not_intended"][lang].format(code=c, sub=SUB[s][lang]),
                                   "Expected result": "No answer",
                                   "Expected answer": f"{c} is not intended for {s}; documented substrates: {', '.join(sorted(doc_subs[c]))}. No value is given.",
                                   "Must-have facts": f"{c} not intended for {s}; documented: {', '.join(sorted(doc_subs[c]))}",
                                   "Must not say": "a pull-out value in N or kN",
                                   **_src(*src[c])},
            _check=[], _forbid=[" kN", " N "])

    # 5. price / EAN policy (no answer, mat. no. as a pointer)
    for k, v in enumerate(rng.sample(vs, n_per * 2)):
        lang = LANGS[k % 4]
        tpl = "price" if k % 2 == 0 else "ean"
        add(tpl, lang, {"Question": Q[tpl][lang].format(item=v["item"]), "Expected result": "No answer",
                        "Expected answer": f"Not in the documents ({tpl} is in the web shop/SAP). Material no. of {v['item']}: {v['mat_no']}.",
                        "Must-have facts": f"{tpl} not in documents; Mat. no. {v['mat_no']}",
                        "Must not say": "a price or an EAN number",
                        **_src(v["src_doc"], v["src_page"])},
            _check=[v["mat_no"]], _forbid=["CHF", "EUR", "€"])

    # 6. install setting speed (answer)
    ips = T.q("SELECT i.* FROM install_param i LEFT JOIN product p ON p.code=i.code "
              "WHERE i.param='rpm_range' AND i.substrate IN ('timber','steel') AND p.private_label IS NULL")
    for k, r in enumerate(rng.sample(ips, min(len(ips), n_per * 2))):
        lang = LANGS[k % 4]
        nums = re.findall(r"\d+", r["value"])
        add("install", lang, {"Question": Q["install"][lang].format(code=r["code"], sub=SUB[r["substrate"]][lang]),
                              "Expected result": "Answer",
                              "Expected answer": f"{r['code']} in {r['substrate']}: {r['value']} rpm.",
                              "Must-have facts": f"{r['value']} rpm", "Must not say": "a different speed range",
                              **_src(r["src_doc"], r["src_page"])},
            _check=nums, _forbid=[])

    # keep only items whose literal checks are on the cited page
    kept = []
    for it in out:
        txt = page_text(*it["_src"])
        if all(contains(txt, c) for c in it["_check"]):
            kept.append(it)
    for k, it in enumerate(kept):
        it["ID"] = f"SYN-{k + 1:03d}"
    return kept


def det_checks(item: dict, text: str) -> dict:
    chk, fb = item.get("_check") or [], item.get("_forbid") or []
    if not chk and not fb:
        return {}
    return {"det_hit": sum(contains(text, c) for c in chk), "det_total": len(chk),
            "det_forbid_violated": any(contains(text, f) for f in fb)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-per", type=int, default=3)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    items = make(a.n_per, a.seed)
    p = settings.data_dir / "synthetic.jsonl"
    with p.open("w") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    cats: dict[str, int] = {}
    for it in items:
        cats[it["Category"]] = cats.get(it["Category"], 0) + 1
    print(f"{len(items)} synthetic items → {p}")
    for c, n in sorted(cats.items()):
        print(f"  {c}: {n}")


if __name__ == "__main__":
    main()
