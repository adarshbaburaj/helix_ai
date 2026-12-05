"""ask(): the single entry point for every modality and the batch runner (SPEC §2, §6).

route → System-0 facts → retrieval → Apertus answer (JSON contract) → verifier (+1 repair) → render.
"""
from __future__ import annotations

import json
import os
import re
import time

from .. import llm
from ..config import settings
from ..index import search as S
from . import answer as A
from . import cite as C
from . import record as REC
from . import facts as F
from . import render as R
from . import adaptive as AD
from . import templates as TPL
from . import verify as V
from .router import route

DETERMINISTIC = {"policy:price", "policy:ean", "policy:design", "policy:commercial", "out_of_scope", "clarify",
                 "false_premise", "lookup_matno", "lookup", "install", "pullthrough", "not_intended", "select",
                 "same_material", "by_substrate", "predrill"}
NO_RETRIEVAL = {"predrill", "by_substrate", "policy:price", "policy:ean", "policy:design", "policy:commercial", "out_of_scope", "clarify",
                "false_premise", "lookup_matno", "pullthrough"}
ROUTING = os.environ.get("HELIX_ROUTING", "routed")  # routed | main_only | fast_only
TEMPLATES = os.environ.get("HELIX_TEMPLATES", "1") != "0"  # deterministic answers for certain registry/policy intents
CITE_DETERMINISTIC = os.environ.get("HELIX_CITE_DETERMINISTIC", "1") != "0"  # cite where the values were found


_EID = re.compile(r"\s*\((?:siehe|see|vgl\.|cf\.|voir|vedi)?\s*\[?[re]\d+\]?(?:\s*(?:[/,;]|and|und|et|e)\s*\[?[re]\d+\]?)*\)"
                  r"|\s*\[[re]\d+(?:\s*[,/]\s*[re]\d+)*\]")


def strip_evidence_ids(text: str) -> str:
    """The model sometimes cites its evidence ids inline ('(siehe r1/r2)', '[e3]'): sources are rendered separately."""
    return re.sub(r"\s+([.,;:])", r"\1", _EID.sub("", text)).strip()


def _pick_model(intent: str, has_facts: bool = False) -> str:
    if ROUTING == "main_only":
        return settings.llm_name
    if ROUTING == "fast_only":
        return settings.llm_fast_name
    # System 1 (8B) phrases answers whose content is fixed by registry facts; the verifier escalates to 70B
    # (tried: compare with registry facts → 8B; FS-004 became a refusal, correctness 1.6 → 1.4; reverted)
    if intent in DETERMINISTIC:
        return settings.llm_fast_name
    return settings.llm_name


_TR_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["en", "de"],
              "properties": {"en": {"type": "string"}, "de": {"type": "string"}}}


def _translations(question: str, lang: str) -> list[str]:
    """Apertus-8B translation of the query to EN and DE for cross-language retrieval (SPEC §6.4). Cached; optional."""
    try:
        out, _ = llm.chat_json([{"role": "system", "content": "Translate the user's technical roofing question into English and German. "
                                 "Keep product codes, numbers and units exactly. Return JSON."},
                                {"role": "user", "content": question}], _TR_SCHEMA, name="translation",
                               model=settings.llm_fast_name, max_tokens=200)
        return [t for t in (out.get("en"), out.get("de")) if t and t.strip() and t.strip() != question.strip()]
    except Exception:  # noqa: BLE001
        return []


DEFERRED = {
    "de": "Zurückgestellt: Diese Frage braucht eine Verbindung zum Sprachmodell (Apertus), die gerade nicht besteht. "
          "Sie wurde vorgemerkt und wird beantwortet, sobald die Verbindung wieder steht.",
    "en": "Deferred: this question needs a connection to the language model (Apertus), which is not available right now. "
          "It has been queued and will be answered once the connection is back.",
    "fr": "Reportée : cette question nécessite une connexion au modèle de langage (Apertus), indisponible pour le moment. "
          "Elle a été mise en attente et recevra une réponse dès le rétablissement de la connexion.",
    "it": "Rinviata: questa domanda richiede una connessione al modello linguistico (Apertus), al momento non disponibile. "
          "È stata messa in coda e riceverà risposta appena la connessione sarà ripristinata.",
}
FACTS_ONLY = {"de": "Sprachmodell nicht erreichbar, geprüfte Fakten aus dem Register (Englisch):",
              "en": "Language model not reachable; verified registry facts:",
              "fr": "Modèle de langage indisponible ; faits vérifiés du registre (en anglais) :",
              "it": "Modello linguistico non raggiungibile; fatti verificati del registro (in inglese):"}


def _fallback_answer(fb: F.FactBook, lang: str, question: str = "") -> dict:
    """No LLM available. Verified registry facts are stated verbatim (never paraphrased, never invented); a question
    that needs the model is deferred and queued in data/deferred.jsonl."""
    facts = [f for f in fb.items if f.get("kind") in ("registry", "table") and not f["text"].startswith(("Do not", "Never"))]
    if facts:
        return {"outcome": fb.outcome or "answer", "answer": FACTS_ONLY.get(lang, FACTS_ONLY["en"]) + " " + " ".join(f["text"] for f in facts),
                "claims": [{"text": f["text"], "evidence_id": f["id"], "quote": f["text"][:40]} for f in facts[:4]],
                "follow_up_question": "", "confidence": "medium", "_fallback": True}
    if question:
        q = settings.data_dir / "deferred.jsonl"
        with q.open("a") as fh:
            fh.write(json.dumps({"ts": time.time(), "question": question, "lang": lang}, ensure_ascii=False) + "\n")
    return {"outcome": "no_answer", "answer": DEFERRED.get(lang, DEFERRED["en"]), "claims": [], "follow_up_question": "",
            "confidence": "low", "_fallback": True, "_deferred": True}


def _citations(claims: list[dict], fb: F.FactBook, pages: list[dict], lang: str, outcome: str) -> list[dict]:
    by_fact = {f["id"]: f for f in fb.items}
    by_page = {p["id"]: p for p in pages}
    out, seen = [], set()

    def add_fact(f):
        if not f.get("doc_id"):
            return
        rec = S.get_page(f["doc_id"], f["page"]) if f.get("page") else None
        if rec is None:
            return
        c = S.make_citation(rec, lang, f.get("quote"))
        if (c["doc_id"], c["page"]) not in seen:
            seen.add((c["doc_id"], c["page"]))
            out.append({**c, "quote": f.get("quote")})

    for c in claims:
        eid = c.get("evidence_id")
        if eid in by_fact:
            add_fact(by_fact[eid])
        elif eid in by_page:
            p = by_page[eid]
            if (p["doc_id"], p["page"]) not in seen:
                seen.add((p["doc_id"], p["page"]))
                rec = S.get_page(p["doc_id"], p["page"])
                cit = S.make_citation(rec, lang, c.get("quote")) if rec else {k: p[k] for k in ("doc_id", "doc_title", "page", "citation")}
                out.append({**cit, "quote": c.get("quote")})
    if not out and outcome in ("answer", "no_answer"):
        for f in fb.items:  # registry facts carry their own provenance
            add_fact(f)
        if not out and outcome == "answer" and pages:
            p = pages[0]
            out.append({k: p[k] for k in ("doc_id", "doc_title", "page", "citation")})
    return out[:4]


def _confidence(intent: str, ans: dict, v_ok: bool, dropped: int, top_score: float, fb: F.FactBook) -> str:
    if ans.get("_force_conf"):
        return ans["_force_conf"]
    if not v_ok:
        return "low"
    model_conf = ans.get("confidence", "medium")
    if intent in DETERMINISTIC and fb.items and intent != "by_substrate":
        return "high" if dropped == 0 else "medium"
    if intent == "by_substrate":
        return "medium"
    if top_score < 0.15:
        return "low"
    if dropped > 0 and model_conf == "high":
        return "medium"
    return model_conf


def confirm_numbers(question: str, misread: list[dict], lang: str | None = None) -> dict:
    """Photo label with a near-miss number: ask 'Meinten Sie 2156413 (BS-6,1×300)?' instead of answering on it."""
    from ..vision.perceive import confirm_question
    t0 = time.perf_counter()
    ro = route(question or "?", lang)
    fb = F.FactBook()
    for m in misread:
        for c in m["candidates"]:
            fb.add(f"Number {c['number']} ({'product-sheet Mat.-Nr.' if c['kind'] == 'sheet_matno' else 'catalogue Art.-Nr.'}) "
                   f"is {c['item']}.", {"doc_id": c["src_doc"], "page": c["src_page"], "quote": c["row_text"]})
    fb.outcome = "clarify"
    ans = {"outcome": "clarify", "answer": confirm_question(misread, ro.lang), "follow_up_question": "", "confidence": "medium",
           "claims": [{"text": f["text"], "evidence_id": f["id"], "quote": f["quote"][:60]} for f in fb.items], "_template": True,
           "_force_conf": "medium"}
    v = {"ok": True, "violations": [], "claims_kept": ans["claims"], "claims_dropped": []}
    ro.intent, ro.rule = "clarify", "label_number_confirm"
    return _finish(question, ro.lang, ro, fb, ans, [], 1.0, {}, t0, "template",
                   {"route": ro.as_dict(), "facts": fb.items, "evidence": [], "model": "template", "llm_calls": [],
                    "misread": misread}, 0, v)


def _deadline(link: dict) -> float | None:
    """Hard cap on the slow main model; the 8B is fast."""
    return time.monotonic() + settings.llm_main_timeout_s if link["model"] == settings.llm_name else None


def chain_links(first_model: str) -> list[dict]:
    """templates (handled before) → 70B → 8B → LLM_FALLBACK endpoint → evidence-only (handled by the caller).
    A question routed to the 8B tries 8B → 70B first. The fallback endpoint must serve an Apertus model."""
    order = [first_model] + [m for m in (settings.llm_name, settings.llm_fast_name) if m != first_model]
    links = [{"model": m, "endpoint": "main", "kw": {}} for m in order]
    if settings.llm_fallback_base_url:
        links.append({"model": settings.llm_fallback_name, "endpoint": "fallback",
                      "kw": {"base_url": settings.llm_fallback_base_url, "api_key": settings.llm_fallback_api_key}})
    return links


def generate_chain(question: str, lang: str, fb, pages: list[dict], first_model: str, trace: dict):
    last: Exception | None = None
    for link in chain_links(first_model):
        if link["endpoint"] == "fallback" and "apertus" not in link["model"].lower():
            trace["chain"].append({"model": link["model"], "endpoint": "fallback", "error": "refused: not an Apertus model"})
            continue
        try:
            ans, res = A.generate(question, lang, fb.items, pages, fb.outcome, model=link["model"], deadline=_deadline(link),
                                  endpoint=link["kw"])
            trace["chain"].append({"model": link["model"], "endpoint": link["endpoint"], "ok": True})
            if trace["chain"][0].get("error", "").startswith("LLMTimeout"):
                trace["timeout"] = trace["chain"][0]
            return ans, res, link
        except llm.LLMError as e:
            trace["chain"].append({"model": link["model"], "endpoint": link["endpoint"],
                                   "error": f"{type(e).__name__}: {str(e)[:160]}"})
            last = e
    raise last or llm.LLMError("no LLM link available")


def _verify(ans: dict, fb, pages: list[dict], question: str, lang: str, ro) -> dict:
    v = V.check(ans, fb.items, pages, question, lang, ro.intent)
    if ro.intent == "compare":
        v = V.compare_check(ans, v, ro.ent, fb.items)
    v = V.attribution_check(ans, v)
    return v


def ask(question: str, lang: str | None = None, context: dict | None = None) -> dict:
    T: dict = {}
    t0 = time.perf_counter()
    ro = route(question, lang)
    lang = ro.lang
    T["t_route"] = time.perf_counter() - t0

    t1 = time.perf_counter()
    fb = F.build(ro)
    T["t_registry"] = time.perf_counter() - t1

    if TEMPLATES:
        tpl = TPL.render(ro, fb, question)
        if tpl is not None:
            vt = V.check(tpl, fb.items, [], question, lang, None)  # same number/code checks as LLM answers
            # template text is in the target language by construction (the detector misreads short IT/FR sentences)
            vt["violations"] = [x for x in vt["violations"] if not x.startswith("answer language")]
            vt["ok"] = not vt["violations"]
            if vt["ok"]:
                return _finish(question, lang, ro, fb, tpl, [], 1.0, T, t0, model="template",
                               trace={"route": ro.as_dict(), "facts": fb.items, "evidence": [], "model": "template",
                                      "llm_calls": []}, repairs=0, v=vt)
            V.log(question, vt, "template_rejected")

    pages, top_score, suff = [], 1.0, None
    t2 = time.perf_counter()
    fact_refs = [(f["doc_id"], f["page"]) for f in fb.items if f.get("doc_id") and f.get("page")]
    if ro.intent in DETERMINISTIC and fact_refs:
        pages = S.page_evidence(fact_refs[:3], lang)  # the source pages behind the registry facts
    item_lookup = ro.intent == "lookup" and bool(ro.ent["items"]) and bool(fact_refs)
    if ro.intent not in NO_RETRIEVAL and not item_lookup:  # an asked item's own product-sheet page is the evidence
        k = 3 if (ro.intent in DETERMINISTIC and fb.items) else 8
        extra_q = _translations(question, lang) if ro.intent not in DETERMINISTIC else []
        # registry intents already have their answer; supporting pages need a much smaller rerank pool (latency)
        sr = S.search(question, lang, codes=ro.ent["codes"], k=k, extra_queries=extra_q,
                      rerank_top=10 if k == 3 else 24, open_question=ro.intent == "open_question")
        have = {(p["doc_id"], p["page"]) for p in pages}
        extra = [p for p in sr["items"] if (p["doc_id"], p["page"]) not in have]
        for n, p in enumerate(extra, start=len(pages) + 1):
            p["id"] = f"e{n}"
        pages, top_score = pages + extra, sr["top_score"]
        if AD.ENABLED and ro.intent not in DETERMINISTIC:  # LLM path only: is the evidence enough?
            pages, suff = AD.run(question, lang, ro, fb, pages, extra_q, k=k)
            T["t_adaptive"] = suff["t_s"]
        if ro.intent == "open_question":
            F.catalogue_rows_from_evidence(fb, pages, lang)
    T["t_retrieve"] = time.perf_counter() - t2

    model = _pick_model(ro.intent, bool(fb.items))
    trace = {"route": ro.as_dict(), "facts": fb.items, "evidence": [{k: p[k] for k in ("id", "citation", "score", "doc_id", "page")} for p in pages],
             "model": model, "llm_calls": [], "chain": []}
    if suff is not None:
        trace["sufficiency"] = suff
    t3 = time.perf_counter()
    repairs = 0
    try:
        ans, res, link = generate_chain(question, lang, fb, pages, model, trace)
        model = link["model"]
        trace["llm_calls"].append({"model": res.model, "latency_s": round(res.latency_s, 2), "cached": res.cached,
                                   "endpoint": link["endpoint"]})
        T["t_llm"] = time.perf_counter() - t3
        t4 = time.perf_counter()
        v = _verify(ans, fb, pages, question, lang, ro)
        V.log(question, v, "first")
        if not v["ok"]:
            repairs = 1
            # escalate repairs to the main model on the endpoint that answered (fallback endpoint repairs itself)
            rlink = link if link["endpoint"] == "fallback" else {"model": settings.llm_name, "endpoint": "main", "kw": {}}
            try:
                ans2, res2 = A.repair(question, lang, fb.items, pages, ans, v["violations"], fb.outcome, model=rlink["model"],
                                      deadline=_deadline(rlink), endpoint=rlink["kw"])
                trace["llm_calls"].append({"model": res2.model, "latency_s": round(res2.latency_s, 2), "cached": res2.cached,
                                           "repair": True, "endpoint": rlink["endpoint"]})
                v2 = _verify(ans2, fb, pages, question, lang, ro)
                V.log(question, v2, "repair")
                if v2["ok"] or V.severity(v2) < V.severity(v):
                    ans, v = ans2, v2
            except llm.LLMError as e:  # keep the first answer, minus anything unsupported
                trace["repair_error"] = str(e)[:200]
            if not v["ok"]:
                ans = V.strip_offending(ans, v)
                if v.get("misattributed"):
                    ans = V.strip_misattributed(ans, v)
                    trace["stripped_numbers"] = v["misattributed"]
        # a unit value must come from a passage about the same product/system (not just anywhere in the evidence)
        grounded, ungrounded = V.ground_sentences(ans.get("answer") or "", fb.items, pages, question, ro.ent)
        if ungrounded and grounded.strip():
            ans = {**ans, "answer": grounded}
            v = {**v, "ungrounded": ungrounded}
            trace["ungrounded"] = ungrounded
        # Mat.-Nr. vs Art.-Nr.: the label next to a 7-digit number must match the registry's type (fixed in code)
        fixed, lfix = V.fix_number_labels(ans.get("answer") or "", lang)
        if lfix:
            ans = {**ans, "answer": fixed}
            v = {**v, "label_fixes": lfix}
            trace["label_fixes"] = lfix
        T["t_verify"] = time.perf_counter() - t4
    except llm.LLMError as e:  # every link failed: evidence only
        trace["llm_error"] = str(e)[:300]
        ans = _fallback_answer(fb, lang, question)
        model = "evidence-only"
        v = {"ok": True, "violations": [], "claims_kept": ans["claims"], "claims_dropped": []}
        T["t_llm"] = time.perf_counter() - t3
    return _finish(question, lang, ro, fb, ans, pages, top_score, T, t0, model, trace, repairs, v)


def _finish(question, lang, ro, fb, ans, pages, top_score, T, t0, model, trace, repairs, v) -> dict:
    ans["answer"] = strip_evidence_ids(ans.get("answer") or "")
    outcome = ans.get("outcome", "answer")
    citations = []
    if model != "template" and not ans.get("_fallback") and outcome == "answer" and CITE_DETERMINISTIC:
        # LLM answers: cite where the answer's values were actually found, not the model's evidence pick
        citations = C.assign(ans.get("answer", ""), v["claims_kept"], fb.items, pages, lang, question=question)
    if not citations:
        citations = _citations(v["claims_kept"], fb, pages, lang, outcome)
    # an omitted detail (coverage) lowers confidence to medium at most; unsupported content makes it low
    conf = _confidence(ro.intent, ans, V.severity(v) < 10 if "missing" in v else v["ok"], len(v["claims_dropped"]), top_score, fb)
    if conf == "high" and v.get("missing"):
        conf = "medium"
    follow = (ans.get("follow_up_question") or "").strip() or None
    text = R.sfs_text(ans.get("answer", ""), citations, follow, conf, lang)
    viz = dict(fb.viz)
    try:
        vdata = R.viz_data(viz, fb.data, ro)
    except Exception as e:  # noqa: BLE001
        vdata = {"error": repr(e)[:200]}
    T["t_total"] = time.perf_counter() - t0
    try:
        evrec = REC.build(question, ans, citations, v, model, trace, T, ro.intent, repairs)
    except Exception as e:  # noqa: BLE001  (a record failure must never block the answer)
        evrec = {"error": repr(e)[:200]}
    return {
        "evidence_record": evrec,
        "question": question, "lang": lang, "outcome": outcome, "answer": ans.get("answer", ""),
        "text": text, "voice": R.voice_line(ans.get("answer", ""), lang), "citations": citations,
        "confidence": conf, "confidence_label": R.LABELS[lang][conf] if lang in R.LABELS else conf,
        "follow_up_question": follow, "claims": v["claims_kept"],
        "viz": viz, "viz_data": vdata, "route": {"intent": ro.intent, "rule": ro.rule, "missing": ro.missing,
                                                 "entities": ro.ent, "model": model},
        "verify": {"ok": v["ok"], "violations": v["violations"], "claims_dropped": len(v["claims_dropped"]),
                   "repairs": repairs, "fallback": bool(ans.get("_fallback")), "template": bool(ans.get("_template")),
                   "timeout": "timeout" in trace, "deferred": bool(ans.get("_deferred")),
                   "chain": trace.get("chain") or []},
        "timings": {k: round(x, 3) for k, x in T.items()}, "trace": trace,
    }
