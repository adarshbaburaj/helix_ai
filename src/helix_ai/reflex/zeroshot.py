"""Zero-shot Laya baseline (comparison row 3): the five decisions as Laya "choice" questions with label descriptions,
no training. Uses the same laya-multilingual checkpoint as the student's frozen encoder."""
from __future__ import annotations

from .common import DECISIONS, LABELS

INTENT_DESC = {
    "lookup": "a fact about a named product or number: lengths, material number, material, coating, packing unit, a table value",
    "compare": "the difference between products or systems",
    "select": "which product to choose for a build-up, substrate, board or membrane, or what goes with a product",
    "install": "how to install: setting speed, tool, drill bit, pre-drilling",
    "policy_refusal": "price, price list, EAN, delivery time, stock, or a wind-load / fasteners-per-m² calculation",
    "out_of_scope": "not about SFS fastening products",
    "ask_back_needed": "cannot be answered until the user says which product, substrate, build-up or membrane",
    "open": "any other question about the products, documents, safety or properties",
}
QUESTIONS = {
    "intent": {"type": "choice", "instructions": "What does the roofer want from the SFS flat-roof fastening assistant?",
               "criteria": INTENT_DESC},
    "needs_clarification": {"type": "choice", "instructions": "Is information missing that the user must give first?",
                            "criteria": {"yes": "the product, substrate, build-up or membrane is missing",
                                         "no": "the question is complete"}},
    "missing_slot": {"type": "choice", "instructions": "What must the user tell us before we can answer?",
                     "criteria": {"none": "nothing is missing",
                                  "product_code": "which product, screw or sleeve is meant",
                                  "substrate": "the substrate (steel, timber, concrete)",
                                  "buildup_mm": "the insulation build-up thickness in mm",
                                  "membrane": "the membrane type (PVC, TPO, EPDM)"}},
    "risk_structural": {"type": "choice", "instructions": "Could a wrong answer make the roof unsafe?",
                        "criteria": {"yes": "a pull-out, pull-through or wind-load value, a length or clamping choice for a "
                                            "build-up, suitability for a substrate, or a deviation from installation limits",
                                     "no": "a product or combination list, tool use or tool safety, warranty, or a "
                                           "spec value not tied to a build-up"}},
    "has_product_code": {"type": "choice", "instructions": "Does the question name an SFS product code or material number?",
                         "criteria": {"yes": "names a product code, item or material number",
                                      "no": "no product code is named"}},
}
assert all(set(QUESTIONS[d]["criteria"]) == set(LABELS[d]) for d in DECISIONS)


def zero_shot(agent, questions: list[str], langs: list[str | None] | None = None) -> list[dict]:
    out = []
    for k, q in enumerate(questions):
        lang = (langs[k] or "").lower() if langs else None
        res = agent.predict(q, QUESTIONS, lang=lang if lang in ("de", "en", "fr", "it") else None)["answers"]
        out.append({d: {"label": res[d]["choice"], "prob": float(res[d]["probabilities"][res[d]["choice"]])}
                    for d in DECISIONS})
    return out
