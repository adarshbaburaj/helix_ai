"""Zero-shot Laya baseline (comparison row 3): the five decisions as Laya "choice" questions with label descriptions,
no training. Uses the same laya-multilingual checkpoint as the student's frozen encoder."""
from __future__ import annotations

from .common import DECISIONS, LABELS, STRUCTURAL

INTENT_DESC = {
    "policy:price": "asks for a price or cost",
    "policy:ean": "asks for an EAN / GTIN barcode",
    "policy:design": "asks for wind-load design, number of fasteners per m², a structural calculation, or standards",
    "policy:commercial": "asks about delivery time, stock, ordering",
    "out_of_scope": "not about SFS roof fastening products (e.g. insulation boards or membranes to buy, battery chargers)",
    "clarify": "cannot be answered without more information: which product, build-up thickness or substrate",
    "false_premise": "asks about a product length, item or number that does not exist",
    "lookup_matno": "gives a material or article number and asks which product it is",
    "lookup": "asks the lengths, length range, material number or packing unit of a named product",
    "install": "asks setting speed, tools, drill bits or how to install a named product",
    "pullthrough": "asks pull-through values or welding of membranes with isoweld",
    "not_intended": "asks whether a named product can be used on a substrate it is not made for",
    "select": "asks which fastener or sleeve to choose for a build-up thickness on a substrate",
    "same_material": "asks which products are made of the same material",
    "compare": "asks the difference between two products or systems",
    "by_substrate": "asks which products exist for a substrate (steel, timber, concrete)",
    "combinations": "asks what goes together with a product (sleeve with fastener, accessories)",
    "predrill": "asks about pre-drilling hard boards (Aquapanel, DensDeck, Fermacell, Solarrock)",
    "open_question": "any other question about the products that the documents answer",
}
QUESTIONS = {
    "intent": {"type": "choice", "instructions": "What does the roofer want from the SFS flat-roof fastening assistant?",
               "criteria": INTENT_DESC},
    "missing_slot": {"type": "choice",
                     "instructions": "If the question cannot be answered without more information, what is missing first?",
                     "criteria": {"none": "nothing is missing, the question is complete",
                                  "product_code": "which product or product code is meant",
                                  "fastening_system": "which fastening system is meant",
                                  "sleeve_code": "which sleeve / Tülle is meant",
                                  "fastener_code": "which screw / fastener is meant",
                                  "substrate": "the substrate (steel, timber, concrete) is not stated",
                                  "buildup_mm": "the insulation build-up thickness in mm is not stated"}},
    "risk": {"type": "choice", "instructions": "How risky is it to answer this question?",
             "criteria": {"structural_safety": "a wrong answer could make the roof unsafe: wind load, fastener design, "
                                               "product on the wrong substrate, pull-through values, fastener selection",
                          "policy": "price, EAN, delivery or a non-SFS product: must not be answered from the documents",
                          "low": "a plain product fact or instruction"}},
    "route": {"type": "choice", "instructions": "How should the assistant answer?",
              "criteria": {"system0": "fixed rule or table lookup, no document search needed (policy refusals, "
                                      "clarifying questions, material-number lookups, pull-through tables)",
                           "fast_8b": "a short answer from known product facts (lengths, installation, selection)",
                           "main_70b": "an open question that needs document search and careful reasoning"}},
    "products": {"type": "choice", "instructions": "Does the question name a product code, item or material number?",
                 "criteria": {"yes": "names a product code, item or material number", "no": "no product is named"}},
}
assert all(set(QUESTIONS[d]["criteria"]) == set(LABELS[d]) for d in DECISIONS)
assert STRUCTURAL <= set(INTENT_DESC)


def zero_shot(agent, questions: list[str], langs: list[str | None] | None = None) -> list[dict]:
    out = []
    for k, q in enumerate(questions):
        lang = (langs[k] or "").lower() if langs else None
        res = agent.predict(q, QUESTIONS, lang=lang if lang in ("de", "en", "fr", "it") else None)["answers"]
        out.append({d: {"label": res[d]["choice"], "prob": float(res[d]["probabilities"][res[d]["choice"]])}
                    for d in DECISIONS})
    return out
