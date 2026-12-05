"""Evidence record per answer: what the answer rests on and which automatic checks ran.

It is a record for review, not a certification: checks that the system cannot perform (engineering suitability,
project-specific design, whether the reviewed answer is correct) are listed as "not assessed", never as passed.
"""
from __future__ import annotations

import re
import time

from ..index import search as S
from .verify import COVERAGE_INTENTS

NOT_ASSESSED_ALWAYS = [
    ("engineering suitability for the project", "needs a qualified person and the project data (wind load, build-up, approvals)"),
    ("currency of commercial data (price, stock, delivery)", "not part of the technical documents"),
]


def _snippet(text: str, needle: str | None, width: int = 220) -> str:
    if not text:
        return ""
    if needle:
        i = text.find(needle)
        if i < 0:
            i = text.lower().find(needle.lower())
        if i >= 0:
            a = max(0, i - width // 3)
            return ("…" if a else "") + re.sub(r"\s+", " ", text[a:a + width]).strip() + "…"
    return re.sub(r"\s+", " ", text[:width]).strip() + "…"


def _status(ok: bool | None) -> str:
    return "not assessed" if ok is None else ("passed" if ok else "failed")


def build(question: str, ans: dict, citations: list[dict], v: dict, model: str, trace: dict, timings: dict,
          intent: str, repairs: int) -> dict:
    sources = []
    for c in citations:
        rec = S.get_page(c["doc_id"], c["page"]) if c.get("page") else None
        support = c.get("quote") or ", ".join(c.get("supports") or []) or None
        sources.append({
            "document": c.get("doc_title"), "doc_type": c.get("doc_type"), "citation": c.get("citation"),
            "version": rec.get("version") if rec else None, "date": rec.get("date") if rec else None,
            "page": c.get("page"), "file": c.get("rel_path"), "superseded": bool(rec.get("superseded")) if rec else None,
            "supporting_values": c.get("supports") or ([c["quote"]] if c.get("quote") else []),
            "supporting_text": _snippet((rec or {}).get("text", ""), (c.get("supports") or [support])[0] if (c.get("supports") or support) else None),
            "assignment": c.get("assigned", "claim/fact provenance"),
        })
    llm_ran = bool(trace.get("llm_calls"))
    templ = bool(ans.get("_template"))
    checked = "bad_numbers" in v  # the verifier ran (LLM answers and templates)
    viol = " ".join(v.get("violations") or [])
    kept, dropped = len(v.get("claims_kept") or []), len(v.get("claims_dropped") or [])
    details = {"quotes found verbatim in the cited source":
               f"{kept} of {kept + dropped} model quotes found verbatim; unverifiable ones were removed from the answer"
               if (kept + dropped) else "the model gave no quotes"}
    checks = [
        ("numbers found in the evidence", None if not checked else not v.get("bad_numbers")),
        ("material numbers documented for this question", None if not checked else not v.get("bad_matnos")),
        ("product codes documented", None if not checked else not v.get("bad_codes")),
        ("quotes found verbatim in the cited source", None if not (llm_ran and checked and kept + dropped) else dropped == 0),
        ("verified registry facts all named in the answer",
         None if not checked or (intent not in COVERAGE_INTENTS and not templ) else not v.get("missing")),
        ("answer language matches the question", None if not (llm_ran and checked) else "answer language" not in viol),
        ("cited documents are current (not superseded)", None if not sources else not any(s["superseded"] for s in sources)),
        ("answer text written by Apertus or by a fixed template", True if (templ or llm_ran or ans.get("_fallback")) else None),
    ]
    out_checks = [{"check": n, "status": _status(ok), **({"why": details[n]} if n in details else {})} for n, ok in checks]
    if templ:
        out_checks.append({"check": "deterministic template (no LLM; values from the registry)", "status": "passed"})
    if ans.get("_fallback"):
        out_checks.append({"check": "LLM unavailable: verified registry facts stated verbatim" if not ans.get("_deferred")
                           else "LLM unavailable: question deferred, nothing answered", "status": "passed"})
    if llm_ran and checked:
        lf = v.get("label_fixes") or []
        out_checks.append({"check": "Mat.-Nr. / Art.-Nr. labels match the registry", "status": "passed",
                           **({"why": "corrected in code: " + "; ".join(f"{x['label']} → {x['fixed_to']} ({', '.join(x['numbers'])})"
                                                                     for x in lf)} if lf else {})})
    out_checks += [{"check": n, "status": "not assessed", "why": why} for n, why in NOT_ASSESSED_ALWAYS]
    path = ("template (no LLM)" if templ else "deferred (no LLM reachable)" if ans.get("_deferred") else
            "evidence-only (no LLM)" if ans.get("_fallback") else
            " → ".join(f"{c['model'].split('/')[-1]}@{c['endpoint']}:{'ok' if c.get('ok') else 'failed'}" for c in trace.get("chain") or [])
            + (" + repair" if repairs else ""))
    return {
        "kind": "evidence record (for review; not a certification)",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "question": question, "intent": intent,
        "outcome": ans.get("outcome"), "answer": ans.get("answer"),
        "sources": sources, "checks": out_checks,
        "summary": {s: sum(1 for c in out_checks if c["status"] == s) for s in ("passed", "failed", "not assessed")},
        "model": model, "path": path, "llm_calls": trace.get("llm_calls") or [],
        "latency_s": round(timings.get("t_total", 0.0), 2),
    }
