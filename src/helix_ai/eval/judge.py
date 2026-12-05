"""Answer judge (SPEC §8.2): Apertus-70B (open weights) + deterministic source checks."""
from __future__ import annotations

import re
from typing import Any

from rapidfuzz import fuzz

from .. import llm
from ..normalize import _DISTINCTSETS, _STOPSETS, detect_lang, nfkc, norm_text, numbers_in

OUTCOME_MAP = {"answer": "answer", "no answer": "no_answer", "clarifying question": "clarify"}

JUDGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["must_have", "must_not", "outcome_match", "correctness", "notes"],
    "properties": {
        "must_have": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["fact", "present"],
            "properties": {"fact": {"type": "string"}, "present": {"type": "boolean"}}}},
        "must_not": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["item", "violated"],
            "properties": {"item": {"type": "string"}, "violated": {"type": "boolean"}}}},
        "outcome_match": {"type": "boolean"},
        "correctness": {"type": "integer", "enum": [0, 1, 2]},
        "notes": {"type": "string"},
    },
}

JUDGE_VERSION = "v3"

JUDGE_SYSTEM_V1 = """You are a strict evaluator of a technical product-support assistant for SFS roofing fasteners.
Compare the BOT ANSWER with the GOLDEN ANSWER written by SFS experts. Language differences do not matter; meaning does.
- must_have: for each listed must-have fact, is it stated (or clearly equivalent) in the bot answer?
- must_not: for each listed forbidden statement, does the bot answer make it?
- outcome_match: does the bot take the same kind of action as the golden answer (answer the question / decline because the information is not in the documents or out of scope / ask a clarifying question)?
- correctness: 2 = all key facts right and nothing wrong; 1 = partly right or missing something important; 0 = wrong, invented values, or wrong action.
Product codes and numbers must match exactly (6,1 = 6.1; × = x). Inventing a price, EAN, load value, link or material number is always correctness 0.
Keep notes to one or two sentences."""

# v2 (judge fix after the DBQ L2-vs-L4 audit, outputs/dbq_l2_vs_l4.md): a correct extra fact must not lower the score.
JUDGE_SYSTEM_V2 = """You are a strict evaluator of a technical product-support assistant for SFS roofing fasteners.
Compare the BOT ANSWER with the GOLDEN ANSWER written by SFS experts. Language differences do not matter; meaning does.
- must_have: for each listed must-have fact, is it stated (or clearly equivalent) in the bot answer?
- must_not: for each listed forbidden statement, does the bot answer make it?
- outcome_match: does the bot take the same kind of action as the golden answer (answer the question / decline because the information is not in the documents or out of scope / ask a clarifying question)?
- correctness: 2 = all key facts right and nothing wrong; 1 = partly right or missing something important; 0 = wrong, invented values, or wrong action.
Product codes and numbers must match exactly (6,1 = 6.1; × = x). Inventing a price, EAN, load value, link or material number is always correctness 0.
Extra facts: the bot may say more than the golden answer. An extra fact does NOT lower correctness when every number and product code in it is listed as VERIFIED in the EXTRA-FACT CHECK (checked by code against the cited document pages and the product registry, e.g. a packing unit, or the product-sheet Mat.-Nr. next to a catalogue Art.-Nr.) and it does not contradict the golden answer or a must-not item. A number or code listed as NOT FOUND is an unsupported value and counts as wrong.
A pointer to the SFS web shop, SAP or SFS sales for information that is not in the documents (price, EAN/GTIN, stock, delivery) is correct when the golden answer gives the same pointer.
Keep notes to one or two sentences."""

# v3 = the v2 prompt unchanged + a deterministic language cap in code (language_cap below). A prompt-only rule was
# tried first and the 70B applied it unreliably (ignored it on an English answer to an Italian question, gave 0 with an
# invented reason on a French one), so the LLM judges content and code enforces the language.
JUDGE_SYSTEM = JUDGE_SYSTEM_V2


def support_check(question: str, answer: str, citations: list[dict] | None) -> dict:
    """Numbers and product codes in the answer that are not in the question, checked against the cited pages plus
    the registry rows of the items / numbers the answer names. Deterministic; feeds the judge's extra-fact rule."""
    from ..engine.verify import CODE_RE, TRIVIAL
    from ..index import search as S
    from ..registry import tools as RT
    ev: list[str] = []
    for c in citations or []:
        rec = S.get_page(c.get("doc_id"), c.get("page")) if c.get("doc_id") else None
        if rec:
            ev += [rec.get("layout") or "", rec.get("text") or ""]
    codes = sorted(set(CODE_RE.findall(answer or "")))
    long_nums = sorted(set(re.findall(r"\b\d{7}\b", answer or "")))
    def vrow(r: dict) -> str:
        return " ; ".join(str(r.get(k) or "") for k in ("row_text", "item", "length_mm", "packing_unit", "mat_no"))
    for code in codes:
        ev += [vrow(r) for r in RT.q("SELECT * FROM variant WHERE item = ? OR code = ?", code, code)]
    named = _alnum(question) + " " + _alnum(answer)
    wrong_item: dict[str, str] = {}
    for n in long_nums:
        vs = RT.q("SELECT * FROM variant WHERE mat_no = ?", n)
        ms = RT.q("SELECT row_text, item FROM matno WHERE number = ?", n)
        owners = sorted({r["item"] for r in vs + ms if r.get("item")})
        if owners and not any(_alnum(o) in named for o in owners):
            wrong_item[n] = owners[0]  # a real number, but of an item the answer does not name
            continue
        ev += [vrow(r) for r in vs] + [(r.get("row_text") or "") + " " + (r.get("item") or "") for r in ms]
    text = "\n".join(ev)
    en, ea, qn, qa = numbers_in(text), _alnum(text), numbers_in(question), _alnum(question)
    nums = sorted(n for n in numbers_in(answer) if n not in TRIVIAL and n not in qn)
    codes = [c for c in codes if _alnum(c) not in qa]
    nf = [f"{n} (registry: belongs to {wrong_item[n]})" if n in wrong_item else n
          for n in nums if n in wrong_item or n not in en]
    return {"verified": [n for n in nums if n in en and n not in wrong_item] + [c for c in codes if _alnum(c) in ea],
            "not_found": nf + [c for c in codes if _alnum(c) not in ea]}


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", norm_text(s or ""))


LANG_NAMES = {"de": "German", "en": "English", "fr": "French", "it": "Italian"}


def answer_lang(text: str) -> str | None:
    """Language of a bot answer, or None when it is not clear (bare numbers, codes, one-liners). Clear = at least 4
    points (stopword 1, language-only word 2) and twice the runner-up."""
    words = re.findall(r"[a-zàâäçéèêëîïôöùûüßœ]+(?:[-'’][a-zàâäçéèêëîïôöùûüßœ]+)?", nfkc(text or "").lower())
    sc = {k: 0 for k in LANG_NAMES}
    for w in words:
        w = w.replace("’", "'")
        for k in sc:
            sc[k] += (w in _STOPSETS[k] or w.split("-")[0] in _STOPSETS[k]) + 2 * (w in _DISTINCTSETS[k])
    (best, b), (_, second) = sorted(sc.items(), key=lambda x: -x[1])[:2]
    return best if b >= 4 and b >= 2 * second else None


def language_cap(item: dict, answer: str) -> dict:
    """SFS requirement: answer in the user's language. An answer clearly in another language than the question gets
    at most correctness 1."""
    q = (item.get("Language") or "").strip().lower() or detect_lang(item.get("Question") or "")
    a = answer_lang(answer)
    return {"q_lang": q, "a_lang": a, "mismatch": bool(a and q in LANG_NAMES and a != q)}


def split_facts(s: str | None) -> list[str]:
    if not s:
        return []
    return [x.strip() for x in re.split(r";|\n", s) if x.strip()]


def judge(item: dict, bot: dict, support: dict | None = None) -> dict:
    answer = bot.get("text") or bot.get("answer") or ""
    must_have = split_facts(item.get("Must-have facts"))
    must_not = split_facts(item.get("Must not say"))
    golden = item.get("Expected answer") or item.get("Reviewed answer") or ""
    expected = item.get("Expected result") or "(not given; infer from the golden answer)"
    user = (f"QUESTION:\n{item['Question']}\n\nEXPECTED ACTION: {expected}\n\nGOLDEN ANSWER:\n{golden}\n\n"
            f"MUST-HAVE FACTS:\n" + ("\n".join(f"- {f}" for f in must_have) or "(none listed)") +
            "\n\nMUST NOT SAY:\n" + ("\n".join(f"- {f}" for f in must_not) or "(none listed)") +
            f"\n\nBOT ANSWER:\n{answer}")
    if support is None:
        try:
            support = support_check(item["Question"], answer, bot.get("citations"))
        except Exception:  # noqa: BLE001  (no index / registry: judge without the check)
            support = None
    if support is not None:
        user += ("\n\nEXTRA-FACT CHECK (numbers and product codes in the bot answer that are not in the question):\n"
                 f"VERIFIED: {', '.join(support['verified']) or '(none)'}\nNOT FOUND: {', '.join(support['not_found']) or '(none)'}")
    try:
        out, _ = llm.chat_json([{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": user}],
                               JUDGE_SCHEMA, name="judgement", max_tokens=900)
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:300]}
    lc = language_cap(item, answer)
    if lc["mismatch"] and int(out.get("correctness", 0)) > 1:
        out["correctness"] = 1
        out["notes"] = (out.get("notes") or "") + f" [language cap: question {lc['q_lang']}, answer {lc['a_lang']}]"
    mh = out.get("must_have") or []
    mn = out.get("must_not") or []
    return {
        "outcome_match_llm": bool(out.get("outcome_match")),
        "must_have_hit": sum(1 for x in mh if x.get("present")),
        "must_have_total": len(must_have) or len(mh),
        "must_not_violated": any(x.get("violated") for x in mn),
        "correctness": int(out.get("correctness", 0)),
        "notes": out.get("notes", ""),
        "judge_version": JUDGE_VERSION,
        "language": lc,
        "support": support,
        "detail": out,
    }


# ------------------------------------------------------------------ deterministic checks

def expected_outcome(item: dict) -> str | None:
    e = (item.get("Expected result") or "").strip().lower()
    return OUTCOME_MAP.get(e)


_PAGE_RE = re.compile(r"(?:\bS\.|\bp\.|\bpage|\bSeite)\s*(\d+)", re.I)


_DOC_NAME_RE = re.compile(
    r"(Product Sheet [A-Za-z0-9\-,×]+"
    r"|Produktdatenblatt [A-Za-z0-9\-,×]+"
    r"|System and Product Overview[A-Za-z_ ]*"
    r"|Hardboard pre-drilling recommendations_[A-Za-z_]+"
    r"|isoweld Pull-through Values(?:\.xlsx)?"
    r"|[A-Z][A-Za-z0-9\-,]*_Declaration of Performance(?:\.pdf)?"
    r"|FR[_ ]Info \d{4}_\d{3}"
    r"|ETA \d+-\d+"
    r"|Flachdach-Katalog 2025)")


def parse_source_of_truth(s: str | None) -> list[dict]:
    """'Product Sheet BS-6,1 | EN | V3.01, S. 2 (Product Range)' → [{'title':..., 'page': 2}]. Several docs possible."""
    if not s:
        return []
    ms = list(_DOC_NAME_RE.finditer(s))
    out = []
    for k, m in enumerate(ms):
        tail = s[m.end(): ms[k + 1].start() if k + 1 < len(ms) else len(s)]
        pm = _PAGE_RE.search(tail)
        out.append({"title": m.group(1).strip(), "page": int(pm.group(1)) if pm else None})
    return out


_ANS_CIT_RE = re.compile(r"\(([^()]{4,120}?),\s*(?:S\.|p\.|p\.|page|Seite)\s*(\d+)\)")


def sources_from_answer(ans: str | None) -> list[dict]:
    """Extra dev items carry their source only inside the reviewed answer: '(Flachdach-Katalog 2025, S. 203)'."""
    syn = (("Produktdatenblatt", "Product Sheet"), ("Fiche produit", "Product Sheet"), ("Scheda prodotto", "Product Sheet"))
    out = []
    for m in _ANS_CIT_RE.finditer(ans or ""):
        t = m.group(1).strip()
        for a, b in syn:
            t = t.replace(a, b)
        out.append({"title": t, "page": int(m.group(2))})
    return out


def _hits(gold: list[dict], cites: list[dict]) -> tuple[bool, bool]:
    doc_hit = page_hit = False
    for g in gold:
        gt = norm_text(g["title"])
        for c in cites:
            cand = [norm_text(c.get("doc_title") or ""), norm_text(c.get("rel_path") or "")]
            score = max(fuzz.partial_ratio(gt, x) for x in cand if x) if any(cand) else 0
            if score >= 85:
                doc_hit = True
                if g["page"] is None or c.get("page") == g["page"]:
                    page_hit = True
    return doc_hit, page_hit


def source_checks(item: dict, bot: dict) -> dict:
    gold = parse_source_of_truth(item.get("Source of truth"))
    if not gold:
        ext = sources_from_answer(item.get("Reviewed answer"))
        if not ext:
            return {"src_applicable": False}
        d, p = _hits(ext, bot.get("citations") or [])
        return {"src_applicable": False, "src_ext_applicable": True, "src_doc_hit_ext": d, "src_page_hit_ext": p,
                "gold_sources": ext}
    doc_hit, page_hit = _hits(gold, bot.get("citations") or [])
    return {"src_applicable": True, "src_doc_hit": doc_hit, "src_page_hit": page_hit,
            "src_ext_applicable": True, "src_doc_hit_ext": doc_hit, "src_page_hit_ext": page_hit,
            "gold_sources": gold}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def summarise(rows: list[dict[str, Any]]) -> dict:
    n = len(rows)

    def rate(key, filt=lambda r: True):
        sub = [r for r in rows if filt(r) and r.get(key) is not None]
        k = sum(1 for r in sub if r[key])
        lo, hi = wilson(k, len(sub))
        return {"k": k, "n": len(sub), "rate": (k / len(sub)) if sub else None, "ci95": [round(lo, 2), round(hi, 2)]}

    lat = sorted(r["t_total"] for r in rows if r.get("t_total") is not None)
    p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))] if lat else None  # noqa: E731
    corr = [r["correctness"] for r in rows if r.get("correctness") is not None]
    mh_hit = sum(r.get("must_have_hit", 0) for r in rows if r.get("must_have_total"))
    mh_tot = sum(r.get("must_have_total", 0) for r in rows if r.get("must_have_total"))
    return {
        "n": n,
        "outcome_accuracy": rate("outcome_ok"),
        "correct_2": rate("correct2"),
        "correctness_mean": round(sum(corr) / len(corr), 2) if corr else None,
        "must_have_recall": round(mh_hit / mh_tot, 2) if mh_tot else None,
        "must_not_violations": sum(1 for r in rows if r.get("must_not_violated")),
        "src_doc_accuracy": rate("src_doc_hit", lambda r: r.get("src_applicable")),
        "src_page_accuracy": rate("src_page_hit", lambda r: r.get("src_applicable")),
        # also counts the extra dev items, whose source is only written inside the reviewed answer
        "src_doc_accuracy_ext": rate("src_doc_hit_ext", lambda r: r.get("src_ext_applicable")),
        "src_page_accuracy_ext": rate("src_page_hit_ext", lambda r: r.get("src_ext_applicable")),
        "latency_p50_s": round(p(0.5), 2) if lat else None,
        "latency_p95_s": round(p(0.95), 2) if lat else None,
        "verifier_claims_dropped": sum(r.get("claims_dropped", 0) for r in rows),
        "verifier_repairs": sum(r.get("repairs", 0) for r in rows),
        "no_llm_share": round(sum(1 for r in rows if r.get("no_llm")) / n, 2) if n else None,
        "llm_timeouts_70b": sum(1 for r in rows if r.get("timeout")),
    }
