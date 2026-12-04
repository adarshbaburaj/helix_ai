"""Every practice-set question (training + extra, never the test split) must get a sensible visualisation panel.
Panels are built deterministically (router → registry → viz_data), so no LLM is needed here."""
from __future__ import annotations

import json

import pytest

from helix_ai.config import settings
from helix_ai.engine import facts as F
from helix_ai.engine import render as R
from helix_ai.engine.router import route

FILES = ["SFS_training_set_10.jsonl", "SFS_extra_training_set_10.jsonl"]
ITEMS = {d["ID"]: d for f in FILES for d in map(json.loads, (settings.practice_dir / f).open()) if d.get("ID")}

# panel type per practice question; open questions without registry values get no panel (nothing to draw)
EXPECTED = {
    "FS-003": "product_table", "FS-004": "comparison", "FS-006": None, "FS-009": "range_chart",
    "FS-017": "not_documented", "FS-024": "not_documented", "FS-027": "not_documented", "FS-030": "not_documented",
    "FS-032": "compat_matrix", "FS-036": "checklist",
    "FS-X01": None, "FS-X02": "comparison", "FS-X03": "comparison", "FS-X04": None, "FS-X05": None,
    "FS-X06": "product_table", "FS-X07": "compat_matrix", "FS-X08": None, "FS-X09": "selection", "FS-X10": None,
}


def panel(q: str):
    ro = route(q)
    fb = F.build(ro)
    return fb.viz, R.viz_data(fb.viz, fb.data, ro)


def sourced(x) -> bool:
    return bool(x.get("doc_id")) and x.get("page") is not None


@pytest.mark.parametrize("qid", sorted(EXPECTED))
def test_practice_panel(qid):
    viz, d = panel(ITEMS[qid]["Question"])
    want = EXPECTED[qid]
    assert (viz.get("type") if viz.get("type") != "none" else None) == want, (qid, viz)
    if want == "product_table":
        assert d["rows"] and all(sourced(r) for r in d["rows"])
        assert set(d["highlight"]) & {r["item"] for r in d["rows"]}
        for r in d["rows"]:
            assert all(sourced(a) for a in r["art_nos"])
    if qid == "FS-X06":
        row = next(r for r in d["rows"] if r["item"] in d["highlight"])
        assert "1814780" in d["asked_numbers"]
        assert {(a["catalogue"], a["page"]) for a in row["art_nos"]} >= {("Flachdach-Katalog 2025", 139)}


def test_comparison_cards():
    _, d = panel(ITEMS["FS-004"]["Question"])
    cards = d["systems"]
    assert set(cards) == {"isofast", "isotak", "isoweld"}
    assert cards["isoweld"]["kind"] == "field" and cards["isofast"]["kind"] == "seam"
    for c in cards.values():
        assert c["substrates"] and c["materials"] and c["subsystems"] and sourced(c)
