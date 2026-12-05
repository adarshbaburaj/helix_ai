"""Adaptive retrieval: deterministic sufficiency check and the LLM-path-only wiring."""
from types import SimpleNamespace

from helix_ai.engine import adaptive as AD
from helix_ai.engine.facts import FactBook


def ro(codes=(), items=(), systems=()):
    return SimpleNamespace(ent={"codes": list(codes), "items": list(items), "systems": list(systems)}, intent="open_question")


def page(text, title="Product Sheet X", doc="d", pg=1):
    return {"doc_id": doc, "page": pg, "doc_title": title, "text": text, "plain": text}


def test_sufficient_when_code_and_attribute_on_same_page():
    r = AD.deterministic("Welche Länge hat die BS-6,1?", ro(codes=["BS-6,1"]), [page("BS-6,1×300 300 mm 2156413")])
    assert r["verdict"] == "sufficient" and r["missing"] == []


def test_missing_attribute_or_code_is_insufficient():
    r = AD.deterministic("What is the packing unit of BS-6,1?", ro(codes=["BS-6,1"]), [page("BS-6,1 for steel decks")])
    assert r["verdict"] == "insufficient" and "packing unit" in r["missing"]
    r = AD.deterministic("Which rpm for TI-T25-6,3?", ro(codes=["TI-T25-6,3"]), [page("BS-6,1 1500 rpm")])
    assert r["verdict"] == "insufficient" and "TI-T25-6,3" in r["missing"]


def test_attribute_must_be_on_a_page_naming_the_code():
    pages = [page("BS-6,1 for steel decks"), page("TI-T25-6,3 VPE 250 Stk.", pg=2)]
    r = AD.deterministic("VPE der BS-6,1?", ro(codes=["BS-6,1"]), pages)
    assert r["verdict"] == "insufficient" and r["missing"] == ["packing unit"]


def test_no_requirement_is_unclear():
    assert AD.deterministic("Sind lackierte Befestiger erhältlich?", ro(), [page("anything")])["verdict"] == "unclear"


def test_still_insufficient_adds_policy_fact(monkeypatch):
    fb = FactBook()
    monkeypatch.setattr(AD, "second_round", lambda *a, **k: ([page("nothing useful")], {"sources": [], "t_s": 0.0, "added": []}))
    pages, info = AD.run("What is the packing unit of BS-6,1?", "en", ro(codes=["BS-6,1"]), fb, [page("BS-6,1 steel")], [])
    assert info["second_round"] and info["told_model"]
    assert fb.items[-1]["kind"] == "policy" and "packing unit" in fb.items[-1]["text"]


def test_templates_never_reach_adaptive(monkeypatch):
    from helix_ai.engine import pipeline
    called = []
    monkeypatch.setattr(AD, "ENABLED", True)
    monkeypatch.setattr(AD, "run", lambda *a, **k: called.append(1))
    r = pipeline.ask("Welche Materialnummer hat die BS-6,1×300?", "de")
    assert r["trace"]["model"] == "template" and not called
