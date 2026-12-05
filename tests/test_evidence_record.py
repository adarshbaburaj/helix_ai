"""Evidence record per answer: sources with version/page/supporting text, checks passed / failed / not assessed."""
from __future__ import annotations

from helix_ai.engine import pipeline


def test_record_for_template_answer():
    r = pipeline.ask("Bitte die Materialnummer für die BS-6,1×300.")
    e = r["evidence_record"]
    assert "not a certification" in e["kind"] and "certif" not in " ".join(c["check"] for c in e["checks"]).lower()
    s = e["sources"][0]
    assert s["document"] == "Product Sheet BS-6,1" and s["version"] == "V3.01" and s["page"] == 2
    assert "2156413" in s["supporting_text"]
    st = {c["check"]: c["status"] for c in e["checks"]}
    assert st["numbers found in the evidence"] == "passed" and st["engineering suitability for the project"] == "not assessed"
    assert e["path"] == "template (no LLM)" and e["summary"]["failed"] == 0 and e["latency_s"] >= 0


def test_record_for_refusal_has_no_fake_passes():
    e = pipeline.ask("Was kostet die BS-6,1×100 pro 100 Stück?")["evidence_record"]
    assert e["outcome"] == "no_answer" and any(c["status"] == "not assessed" for c in e["checks"])
