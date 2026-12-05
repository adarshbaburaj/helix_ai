"""Knowledge auditor: findings with provenance, labelled for review, never auto-resolved."""
from __future__ import annotations

from helix_ai.engine import auditor as A


def test_findings_have_provenance_and_review_labels():
    d = A.findings()
    assert d["findings"]
    for f in d["findings"]:
        assert "needs review" in f["label"] and f["resolution"].startswith("not resolved")
        assert len(f["evidence"]) >= 2 and all(e["doc_id"] and e["page"] for e in f["evidence"])


def test_it_catalogue_rp48_rp50_numbers():
    d = A.findings()
    c = {f["summary"].split()[0]: f for f in d["findings"] if f["kind"] == "number_collision"}
    assert {"1814915", "1814916"} <= set(c)
    ev = c["1814915"]["evidence"]
    assert any(e["doc_title"] == "Catalogo 2025" and "RP48" in e["value"] for e in ev)
    assert any("RP50" in e["value"] for e in ev)


def test_numbering_convention_and_packing_unit():
    d = A.findings()
    num = [f for f in d["findings"] if f["kind"] == "numbering"]
    assert any(f["item"] == "BS-6,1×90" for f in num)  # 2155014 (sheet) vs 1747710 (catalogue)
    pu = {f["item"]: f for f in d["findings"] if f["kind"] == "packing_unit"}
    assert "BS-4,8×60" in pu and {e["value"] for e in pu["BS-4,8×60"]["evidence"]} == {1000, 500}
