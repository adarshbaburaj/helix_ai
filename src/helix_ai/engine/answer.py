"""Apertus answer generation with a JSON contract (SPEC §6.5)."""
from __future__ import annotations

import json

from .. import llm

LANG_NAME = {"de": "German (Swiss Standard German: always 'ss', never 'ß')", "en": "English", "fr": "French", "it": "Italian"}

ANSWER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "answer", "claims", "follow_up_question", "confidence"],
    "properties": {
        "outcome": {"type": "string", "enum": ["answer", "no_answer", "clarify"]},
        "answer": {"type": "string"},
        "claims": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "evidence_id", "quote"],
            "properties": {"text": {"type": "string"}, "evidence_id": {"type": "string"}, "quote": {"type": "string"}}}},
        "follow_up_question": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
}

SYSTEM = """You are helix, the technical product assistant for SFS flat-roof fastening systems (fasteners, sleeves, stress plates, tools). Field engineers rely on you; a wrong number on a roof is a liability.

Rules:
1. Use ONLY the numbered evidence below. VERIFIED FACTS [r…] come from the product registry and are authoritative; document pages [e…] are supporting text.
2. Every factual statement needs a claim with its evidence_id and a quote: a short exact substring copied character-for-character from that evidence item (for example a number, an item code, or a short phrase).
3. Never invent, estimate, round or extrapolate numbers, material numbers, lengths, prices, EAN/GTIN codes, loads, links or file names. Write product codes and numbers exactly as in the evidence (e.g. BS-6,1×300, 2156413, 300–700 rpm).
4. If the evidence does not answer the question, set outcome to "no_answer", say clearly that this is not in the documents, and say what IS documented (and where to get it, if the evidence says so).
5. If the answer depends on information the user did not give (product code, substrate, build-up thickness), set outcome to "clarify" and ask exactly for that.
6. If a REQUIRED OUTCOME is given, use it.
7. Answer in {lang_name}. 1–5 short, factual sentences, no marketing, no source list in the answer text (sources are added automatically). Never write evidence ids such as r1, [e2] or "siehe r1/r2" in the answer. Keep product names and codes in their original spelling.
7b. Restate the relevant VERIFIED FACTS completely: designation, product type, length, packing unit and material number where they are given. When a fact lists several products, name every one of them. Do not add products, brands or documents that the question did not ask about.
7d. Yes/no questions: answer the question as literally asked, then the details. Careful with negative questions: "Nehmen die Tüllen Schaden?" → "Nein, sie nehmen keinen Schaden …"; the first word must agree with the statement that follows.
7c. claims: at most 6; each quote is a short exact substring (max. 60 characters).
8. follow_up_question: one short question in the same language only if it helps choose the exact product (e.g. the build-up thickness); otherwise "".
9. confidence: high if the evidence states the answer directly; medium if you had to combine several pieces; low if the evidence is thin."""


def _evidence_block(facts: list[dict], pages: list[dict], max_chars: int = 11000) -> str:
    out = []
    if facts:
        out.append("VERIFIED FACTS (product registry / policy):")
        for f in facts:
            out.append(f"[{f['id']}] {f['text']}")
    if pages:
        out.append("\nDOCUMENT PAGES:")
        budget = max_chars - sum(len(x) for x in out)
        per = max(600, budget // max(1, len(pages)))
        for p in pages:
            txt = p["text"]
            if len(txt) > per:
                txt = txt[:per] + " …"
            out.append(f"[{p['id']}] {p['citation']}\n{txt}")
    return "\n".join(out)


def generate(question: str, lang: str, facts: list[dict], pages: list[dict], required_outcome: str | None,
             model: str | None = None, extra_instruction: str = "", max_tokens: int = 900,
             deadline: float | None = None, endpoint: dict | None = None) -> tuple[dict, llm.ChatResult]:
    sys_prompt = SYSTEM.format(lang_name=LANG_NAME.get(lang, "English"))
    user = (f"QUESTION: {question}\n"
            + (f"REQUIRED OUTCOME: {required_outcome}\n" if required_outcome else "")
            + (f"{extra_instruction}\n" if extra_instruction else "")
            + "\nEVIDENCE:\n" + _evidence_block(facts, pages))
    out, res = llm.chat_json([{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}],
                             ANSWER_SCHEMA, name="answer", model=model, max_tokens=max_tokens,
                             deadline=deadline, **(endpoint or {}))
    if not isinstance(out, dict):
        raise llm.LLMError(f"answer is not an object: {json.dumps(out)[:200]}")
    out.setdefault("claims", [])
    out.setdefault("follow_up_question", "")
    out.setdefault("confidence", "medium")
    if required_outcome:
        out["outcome"] = required_outcome
    return out, res


def repair(question: str, lang: str, facts: list[dict], pages: list[dict], previous: dict, violations: list[str],
           required_outcome: str | None, model: str | None = None, deadline: float | None = None,
           endpoint: dict | None = None) -> tuple[dict, llm.ChatResult]:
    instr = ("Your previous answer failed automatic verification:\n- " + "\n- ".join(violations) +
             "\nPrevious answer: " + json.dumps({"answer": previous.get("answer"), "outcome": previous.get("outcome")}, ensure_ascii=False) +
             "\nRewrite it and fix every listed problem: numbers, codes and quotes that are not literally in the evidence must go; "
             "verified facts that the answer omits must be added (state each omitted item with its value).")
    return generate(question, lang, facts, pages, required_outcome, model=model, extra_instruction=instr, deadline=deadline,
                    endpoint=endpoint)
