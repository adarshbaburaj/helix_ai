"""Verifier (SPEC §6.6): code checks every quote, number, material number and code against the evidence."""
from __future__ import annotations

import json
import re
import time

from ..config import settings
from ..normalize import detect_lang, matnos_in, norm_text, numbers_in
from ..registry import tools as T

CODE_RE = re.compile(r"\b[A-Z]{1,5}[A-Z0-9]*(?:[-/][A-Z0-9]+)*-\d+(?:,\d+)?(?:[×x]\d+[a-z]?)?\b|\b[A-Z]{2,5}\d{2}[a-z]?(?:[×x]\d+[a-z]?)?\b")
# numbers that are harmless in any answer (enumerations, 'one of two' etc.)
TRIVIAL = {"0", "1", "2", "3"}


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", norm_text(s)).strip()


def evidence_corpus(facts: list[dict], pages: list[dict], question: str) -> dict:
    texts = {f["id"]: f["text"] + "\n" + (f.get("quote") or "") for f in facts}
    texts.update({p["id"]: p["text"] + "\n" + p.get("plain", "") for p in pages})
    allnum = set()
    for t in texts.values():
        allnum |= numbers_in(t)
    return {"texts": texts, "norm": {k: _ws(v) for k, v in texts.items()}, "numbers": allnum,
            "q_numbers": numbers_in(question), "all_norm": _ws(" ".join(texts.values()))}


COVERAGE_INTENTS = {"lookup_matno", "by_substrate", "false_premise", "lookup", "policy:price", "policy:ean"}
# Catalogues use other article numbers than the product sheets (e.g. BS-6,1×90: 2155014 in the product sheet,
# 1747710 in Flachdach-Katalog 2025). For these intents a material number must come from a registry fact.
REGISTRY_MATNO_INTENTS = COVERAGE_INTENTS


def missing_from_answer(answer: str, facts: list[dict]) -> list[str]:
    """Product codes, items and material numbers named in registry facts that the answer leaves out."""
    a = _ws(answer)
    need = []
    for f in facts:
        if f.get("kind") != "registry":
            continue
        need += [m.group(0) for m in CODE_RE.finditer(f["text"])] + list(matnos_in(f["text"]))
    return [t for t in dict.fromkeys(need) if _ws(t) not in a and _ws(t.replace("×", "x")) not in a]


def check(ans: dict, facts: list[dict], pages: list[dict], question: str, lang: str, intent: str | None = None) -> dict:
    ev = evidence_corpus(facts, pages, question)
    violations, dropped, miss = [], [], []
    if intent in COVERAGE_INTENTS and (ans.get("answer") or "").strip():
        miss = missing_from_answer(ans["answer"], facts)
        if miss:
            violations.append(f"the answer omits verified facts: {', '.join(miss)}; name all of them")
    kept = []
    for c in ans.get("claims") or []:
        eid, quote = c.get("evidence_id", ""), (c.get("quote") or "").strip()
        if eid not in ev["texts"]:
            dropped.append({**c, "why": "unknown evidence id"})
            continue
        if quote and _ws(quote) not in ev["norm"][eid]:
            # tolerate quotes found in another evidence item (model mislabelled the id)
            other = next((k for k, v in ev["norm"].items() if _ws(quote) in v), None)
            if other:
                kept.append({**c, "evidence_id": other})
                continue
            dropped.append({**c, "why": "quote not found verbatim"})
            continue
        kept.append(c)
    a_txt = (ans.get("answer") or "").strip()
    if not a_txt or a_txt.lower().strip(" ._\"'") in ("answer", "no_answer", "no answer", "clarify") or (len(a_txt) < 15 and "?" not in a_txt):
        # seen: the 8B put the outcome label ("no_answer") into the answer field
        violations.append("the answer text is empty or only an outcome label: write the full answer sentence(s)")
    text = (ans.get("answer") or "") + " " + (ans.get("follow_up_question") or "")
    bad_nums = sorted(n for n in numbers_in(text) - ev["numbers"] - ev["q_numbers"] - TRIVIAL)
    if bad_nums:
        violations.append(f"numbers not found in the evidence: {', '.join(bad_nums)}")
    # a material number must be in this question's evidence (or the question itself): a real number of a
    # *different* item (neighbouring table row) is exactly the error we must catch
    bad_mat = [m for m in matnos_in(text) if m not in ev["all_norm"] and m not in question]
    if intent in REGISTRY_MATNO_INTENTS:
        reg = " ".join(f["text"] + " " + (f.get("quote") or "") for f in facts if f.get("kind") in ("registry", "table"))
        bad_mat += [m for m in matnos_in(text) if m not in reg and m not in question and m not in bad_mat]
    if bad_mat:
        violations.append(f"material numbers not documented: {', '.join(bad_mat)}")
    bad_codes = []
    for m in CODE_RE.finditer(ans.get("answer") or ""):
        code = m.group(0)
        if _ws(code) in ev["all_norm"] or _ws(code.replace("x", "×")) in ev["all_norm"]:
            continue
        if T.exists(code)["data"].get("exists") or T.resolve(code)["codes"]:
            continue
        bad_codes.append(code)
    if bad_codes:
        violations.append(f"product codes not found in the evidence: {', '.join(bad_codes)}")
    if len(ans.get("answer") or "") > 60:
        al = detect_lang(ans["answer"])
        if al != lang:
            violations.append(f"answer language is {al}, expected {lang}")
    if lang == "de" and "ß" in (ans.get("answer") or ""):
        ans["answer"] = ans["answer"].replace("ß", "ss")
    return {"ok": not violations, "violations": violations, "claims_kept": kept, "claims_dropped": dropped, "missing": miss,
            "bad_numbers": bad_nums, "bad_matnos": bad_mat, "bad_codes": bad_codes}


def compare_check(ans: dict, v: dict, ent: dict, facts: list[dict]) -> dict:
    """A comparison must name every compared side and, when the registry knows each side, must answer.
    Seen (dev FS-X02): the 70B returned outcome no_answer and described only isofast although both systems
    had a registry fact."""
    terms = list(dict.fromkeys((ent.get("systems") or []) + (ent.get("codes") or []) + (ent.get("items") or [])))
    if len(terms) < 2:
        return v
    a = _ws(ans.get("answer") or "")
    left = [t for t in terms if _ws(t) not in a]
    reg = _ws(" ".join(f["text"] for f in facts if f.get("kind") == "registry"))
    known = all(_ws(t) in reg for t in terms)
    extra = []
    if left:
        extra.append(f"the comparison leaves out: {', '.join(left)}; describe every compared product and the difference")
    if known and ans.get("outcome") != "answer":
        extra.append("the evidence describes every compared product: outcome must be answer")
    if not extra:
        return v
    return {**v, "ok": False, "violations": v["violations"] + extra, "missing": (v.get("missing") or []) + left}


def severity(v: dict) -> int:
    """Unsupported numbers / codes / language / empty answers weigh 10 each; each omitted verified fact weighs 1."""
    safety = [x for x in v["violations"] if not x.startswith(("the answer omits", "the comparison leaves out"))]
    return 10 * len(safety) + len(v.get("missing") or [])


def strip_offending(ans: dict, v: dict) -> dict:
    """Last resort: remove sentences containing unsupported numbers/codes."""
    bad = set(v.get("bad_numbers", [])) | set(v.get("bad_matnos", [])) | set(v.get("bad_codes", []))
    if not bad:
        return ans
    sents = re.split(r"(?<=[.!?])\s+", ans.get("answer") or "")
    keep = [s for s in sents if not (numbers_in(s) & bad or any(b in s for b in bad))]
    return {**ans, "answer": " ".join(keep).strip(), "confidence": "low"}


def log(question: str, v: dict, stage: str) -> None:
    if not (v["violations"] or v["claims_dropped"]):
        return
    p = settings.outputs_dir / "verifier_log.jsonl"
    with p.open("a") as f:
        f.write(json.dumps({"ts": time.time(), "stage": stage, "question": question, "violations": v["violations"],
                            "claims_dropped": [d.get("why") for d in v["claims_dropped"]]}, ensure_ascii=False) + "\n")
