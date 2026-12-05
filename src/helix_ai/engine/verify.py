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
    texts.update({p["id"]: p["text"] + "\n" + p.get("plain", "") + "\n" + (p.get("citation") or "") for p in pages})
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


# --- number-type labels ------------------------------------------------------------------------------------------
# A 7-digit number is either a product-sheet material number (Mat.-Nr.) or a catalogue article number (Art.-Nr.),
# sometimes both (same number in sheet and catalogue). The label the answer puts next to it must match the registry.
_SHEET_LBL = (r"Mat\.?\s*-?\s*Nr\.?|Material\s*-?\s*(?:Nr\.?|nummer)|Materialnummer|material\s+(?:no\.?|number)|"
              r"n°\s*de\s*mat[ée]riel|num[ée]ro\s+de\s+mat[ée]riel|n\.\s*materiale|numero\s+(?:di\s+)?materiale|"
              r"codice\s+materiale")
_CAT_LBL = (r"(?:Katalog-?\s*)?Art\.?\s*-?\s*Nr\.?|Artikel\s*-?\s*(?:Nr\.?|nummer)|Artikelnummer|"
            r"(?:catalogue\s+)?article\s+(?:no\.?|number)|n°\s*d['’]article|num[ée]ro\s+d['’]article|"
            r"n\.\s*articolo|numero\s+(?:di\s+)?articolo|codice\s+articolo")
LABEL_RE = re.compile(rf"(?P<sheet>{_SHEET_LBL})|(?P<cat>{_CAT_LBL})", re.I)
NUM7 = re.compile(r"(?<![\d.])\d{7}(?![\d])")
LABEL_FIX = {"de": {"sheet": "Mat.-Nr.", "cat": "Art.-Nr."}, "en": {"sheet": "material no.", "cat": "article no."},
             "fr": {"sheet": "n° de matériel", "cat": "n° d'article"}, "it": {"sheet": "n. materiale", "cat": "n. articolo"}}


def number_kinds(n: str) -> set[str]:
    """{'sheet', 'cat'} for a 7-digit number known to the registry ({} if unknown)."""
    rows = T.q("SELECT DISTINCT kind FROM matno WHERE number=?", n)
    return {"sheet" if r["kind"] == "sheet_matno" else "cat" for r in rows}


_LINK_AFTER = re.compile(r"^[\s:()]*(?:(?:ist|is|lautet|est|è|=)\s*)?[\s:()]*(?=\d{7})", re.I)
_LINK_BEFORE = re.compile(r"(\d{7})\)?\s+(?:ist\s+(?:die|eine)|is\s+(?:the|an?)|est\s+(?:le|un)|è\s+(?:il|un))\s+(?:\w+\s+)?$", re.I)


def fix_number_labels(answer: str, lang: str, kinds=number_kinds) -> tuple[str, list[dict]]:
    """Deterministic relabel (no LLM). A label governs the 7-digit numbers right after it ('Art.-Nr. 1814916 bzw.
    1713511', 'Materialnummer ist 2156413') up to the next label or sentence end, or the number right before it
    ('2156413 ist die Art.-Nr. der …'). If every governed number the registry knows has only the other type, the
    label becomes that type's label in the answer language. Mixed or unknown cases stay unchanged."""
    if not answer:
        return answer, []
    labels = list(LABEL_RE.finditer(answer))
    fixes, edits = [], []
    for k, m in enumerate(labels):
        end = labels[k + 1].start() if k + 1 < len(labels) else len(answer)
        stop = re.search(r"[.!?;](?:\s|$)", answer[m.end():end])
        seg = answer[m.end():m.end() + stop.start() if stop else end]
        if _LINK_AFTER.match(seg):
            nums = NUM7.findall(seg)[:4]
        else:
            b = _LINK_BEFORE.search(answer[max(0, m.start() - 60):m.start()])
            nums = [b.group(1)] if b else []
        if not nums:
            continue
        typ = "sheet" if m.group("sheet") else "cat"
        known = [x for x in (kinds(n) for n in nums) if x]
        if not known or any(typ in x for x in known):
            continue
        other = "cat" if typ == "sheet" else "sheet"
        if all(other in x for x in known):
            new = LABEL_FIX.get(lang, LABEL_FIX["en"])[other]
            edits.append((m.start(), m.end(), new))
            fixes.append({"label": m.group(0), "fixed_to": new, "numbers": nums})
    for s_, e, new in sorted(edits, reverse=True):
        answer = answer[:s_] + new + answer[e:]
    return answer, fixes


# --- number attribution ------------------------------------------------------------------------------------------
_JOIN = r"(?:\s*(?:,|/|bzw\.?|und|oder|and|or|et|ou|e|o)\s*)"
NUM_GROUP = re.compile(rf"(?<![\d.])\d{{7}}(?:{_JOIN}\d{{7}})*(?![\d])")


def _akey(s: str) -> str:
    from ..index.build import alnum_key
    return alnum_key(s)


_ABBR = {"nr", "no", "n", "art", "mat", "z.b", "ca", "bzw", "s", "p", "inkl", "max", "min", "st", "stk", "pcs", "pz", "e.g",
         "i.e", "vgl", "ev", "evtl", "env", "réf"}


def sentences(text: str) -> list[str]:
    """Split at . ! ? + whitespace, but not after abbreviations ('Mat.-Nr. 1814916', 'z. B.', 'S. 3')."""
    out, start = [], 0
    for m in re.finditer(r"[.!?]\s+", text):
        word = re.search(r"([\w.]+)$", text[start:m.start()])
        if word and word.group(1).lower().strip(".") in _ABBR:
            continue
        if m.end() < len(text) and text[m.end()].isdigit():
            continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [x for x in out if x]


def number_owners(n: str) -> set[str]:
    """alnum keys of every item and code the registry lists under a 7-digit number."""
    out = set()
    for r in T.q("SELECT item, code FROM matno WHERE number=?", n):
        out |= {_akey(r["item"]), _akey(r["code"] or "")}
    return out - {""}


def attribution_check(ans: dict, v: dict, owners=number_owners) -> dict:
    """A 7-digit number must stand next to its own item (dev FS-X09: 'Tülle RP50n, RP75n von 210 mm (Material-Nr.
    1814916)' gives one sleeve's number after the other sleeve). The k numbers of a group ('1814916 bzw. 1713511') are
    paired in order with the last k product codes before them in the same sentence; a number whose paired code is
    another registry item is a violation. Numbers without a code before them in the sentence are not judged."""
    text = ans.get("answer") or ""
    bad, mis = [], []
    for sent in sentences(text):
        for g in NUM_GROUP.finditer(sent):
            nums = re.findall(r"\d{7}", g.group(0))
            codes = [m.group(0) for m in CODE_RE.finditer(sent[:g.start()])]
            if not codes:
                continue
            paired = codes[-len(nums):] if len(codes) >= len(nums) else [codes[-1]] * len(nums)
            for n, c in zip(nums, paired):
                own = owners(n)
                if own and _akey(c) not in own:
                    rows = T.q("SELECT item, kind FROM matno WHERE number=?", n)
                    names = sorted({r["item"] for r in rows if r["kind"] == "sheet_matno"} or {r["item"] for r in rows})
                    bad.append(f"{n} belongs to {', '.join(names)}, not to {c}")
                    mis.append(n)
    if not bad:
        return v
    return {**v, "ok": False, "misattributed": mis, "violations": v["violations"] + [
        "number attribution: " + "; ".join(bad) + ". Put each material number directly after its own item"]}


_CONJ = r"(?:\s*,?\s*(?:und|sowie|oder|and|or|et|ou|e|o)\b)?"
_ART = r"(?:\s*(?:die|der|das|den|dem|seine|ihre|the|its|la|le|les|son|sa|il|lo|l'|la sua|il suo)\b)?"
_DANGLING = re.compile(r"\b(?:und|sowie|oder|and|or|et|ou|e|o)\s+(?:die|der|das|den|the|its|la|le|il|lo)?\s*(?=[,.;:)]|$)"
                       r"|\b(?:die|der|das|den|the|la|le|il)\s*(?=[,.;:)])", re.I)


def strip_misattributed(ans: dict, v: dict) -> dict:
    """Last resort after a failed repair: remove each misattributed number as a whole phrase — '(Mat.-Nr. N)', or
    '[und] [die] Materialnummer N' — so no fragment like '… und die, jedoch …' is left (DBQ-124). A sentence that still
    reads broken afterwards is dropped. Confidence becomes low."""
    text = ans.get("answer") or ""
    for n in v.get("misattributed") or []:
        lbl = rf"(?:\s*(?:{_SHEET_LBL}|{_CAT_LBL})\s*(?:ist|is|est|è|:)?\s*)?"
        text = re.sub(rf"\s*\(\s*{lbl}{n}\s*\)", "", text, flags=re.I)
        text = re.sub(rf"{_CONJ}{_ART}{lbl}\s*{n}\b", "", text, flags=re.I)
    out = []
    for sent in sentences(text):
        if _DANGLING.search(sent):
            continue  # still broken: drop the sentence rather than show a fragment
        out.append(sent)
    text = " ".join(out)
    text = re.sub(r"\s+([.,;])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    return {**ans, "answer": text.strip(), "confidence": "low"}


# --- sentence grounding ------------------------------------------------------------------------------------------
# A number with a physical unit must come from a passage about the thing the sentence (or, failing that, the question)
# is about. Seen dev FS-X04: "Arbeit bei Temperaturen über +5° C" in an isotak answer; the 5 °C is from the isoweld-B
# instructions, also in the evidence, so the global number check passed. Only unit-bearing values are judged
# (temperatures, lengths, forces, speeds, battery, percentages); counts, years and page numbers are not.
UNIT_NUM = re.compile(r"[+-]?\s?(\d+(?:[.,]\d+)?)\s?(?:°\s?C|mm|cm|kN|N\b|V\b|Ah|W\b|U/min|rpm|1/min|tr/min|giri/min|%|kg|m²|m2\b)", re.I)


def _anchors(sentence: str, ent: dict) -> list[str]:
    own = [m.group(0) for m in CODE_RE.finditer(sentence)]
    own += [s for s in (ent.get("systems") or []) if s.lower() in sentence.lower()]
    if own:
        return own
    return list(dict.fromkeys((ent.get("codes") or []) + (ent.get("items") or []) + (ent.get("systems") or [])))


def ground_sentences(answer: str, facts: list[dict], pages: list[dict], question: str, ent: dict) -> tuple[str, list[dict]]:
    """Drop each sentence whose unit-bearing value is not found in an evidence item that also names the sentence's
    product/system (its own codes, else the question's). No anchors known: nothing is judged."""
    items = [_ws(f["text"] + " " + (f.get("quote") or "")) for f in facts]
    items += [_ws(p["text"] + " " + p.get("plain", "") + " " + (p.get("citation") or "")) for p in pages]
    qn = numbers_in(question)
    keep, removed = [], []
    for sent in sentences(answer or ""):
        vals = {numbers_in(m.group(1)).pop() for m in UNIT_NUM.finditer(sent) if numbers_in(m.group(1))} - qn - TRIVIAL
        anchors = [_ws(a) for a in _anchors(sent, ent)] if vals else []
        if vals and anchors:
            about = [t for t in items if any(a in t for a in anchors)]
            bad = sorted(n for n in vals if not any(n in numbers_in(t) for t in about))
            if bad:
                removed.append({"sentence": sent, "values": bad, "anchors": anchors})
                continue
        keep.append(sent)
    return (" ".join(keep) if removed else answer), removed
