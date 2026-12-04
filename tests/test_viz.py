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
    "FS-003": "product_table", "FS-004": "comparison", "FS-006": "predrill_table", "FS-009": "range_chart",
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


def test_compat_matrix_states():
    _, d = panel(ITEMS["FS-032"]["Question"])  # BS-6,1 on concrete: not intended
    cell = next(c for c in d["cells"] if c["code"] == "BS-6,1" and c["substrate"] == "concrete")
    assert cell["status"] == "not_intended" and sourced(cell)
    assert d["highlight"] == {"code": "BS-6,1", "substrate": "concrete"}
    assert all(sourced(c) for c in d["cells"] if c["status"] != "not_documented")
    _, d = panel(ITEMS["FS-X07"]["Question"])  # all fasteners for concrete
    assert all(any(c["code"] == k and c["substrate"] == "concrete" and c["status"] == "documented" for c in d["cells"])
               for k in d["codes"])


def test_combinations_matrix():
    viz, d = panel("Welche Lastverteilteller kann ich mit der TI-T25-6,3 kombinieren?")
    if viz.get("mode") == "combinations":
        assert d["codes"] and all(sourced(c) for c in d["cells"] if c["status"] == "documented")


def test_selection_panel_and_render():
    from helix_ai.engine import fr_images
    _, d = panel(ITEMS["FS-X09"]["Question"])
    b = d["best"]
    assert b["clamp_min_mm"] <= d["buildup_mm"] <= b["clamp_max_mm"] and b["src_doc"] and b["f_doc"]
    assert all(sourced(s) for s in d["sleeve_items"])
    assert d["image"]["name"] == "PSI_Concrete_Thick insu_R50_TIA-T25-6,3.jpg" and "not to scale" in d["image"]["label"]
    assert fr_images.match("steel", "BS-6,1×60", "RP50n") is None  # no render for this combination: show none


def test_range_charts():
    _, d = panel(ITEMS["FS-009"]["Question"])  # rpm per substrate
    assert d["bars"] and all(sourced(b) and b["min"] < b["max"] for b in d["bars"])
    viz, d = panel("Quelle est la valeur d'arrachement d'une membrane PVC de 2,0 mm avec isoweld ?")
    assert viz["type"] == "range_chart" and viz["metric"] == "pullthrough"
    assert d["tested"] and all(p["products"] and all(x["doc_id"] for x in p["products"]) for p in d["tested"])
    assert d["asked_thickness_mm"] == 2.0 and 2.0 not in [p["thickness_mm"] for p in d["tested"]]  # gap, not a value


def test_checklist_quick_picks():
    _, d = panel(ITEMS["FS-036"]["Question"])  # 'Passt die Tülle auf unsere Schraube?'
    assert set(d["missing"]) == {"sleeve_code", "fastener_code"}
    assert "RP50n" in d["quick_picks"]["sleeve_code"] and "BS-6,1" in d["quick_picks"]["fastener_code"]
    assert d["questions"]["sleeve_code"].startswith("Welche Tülle")  # asked in German, ask-back in German


@pytest.mark.parametrize("qid", ["FS-017", "FS-024", "FS-027", "FS-030"])
def test_not_documented_panels(qid):
    _, d = panel(ITEMS[qid]["Question"])
    assert d["asked"] and d["redirect"] and d["why"]
    assert all(sourced(x) for x in d["documented"])
    if qid == "FS-017":  # price of BS-6,1×100: the Mat.-Nr. is what IS documented
        assert any(x["label"].startswith("BS-6,1×100 · Mat.-Nr.") for x in d["documented"])
    if qid == "FS-027":
        assert "Roof Calculator" in d["redirect"] and d["documented"]


def test_unknown_matno_near_numbers():
    viz, d = panel("Welches Produkt hat die Materialnummer 2156414?")
    assert viz["type"] == "not_documented"
    assert "2156413 = BS-6,1×300" in [x["value"] for x in d["documented"]] and all(sourced(x) for x in d["documented"])


def test_predrill_table():
    _, d = panel(ITEMS["FS-006"]["Question"])
    assert d["rows"] and all(sourced(r) for r in d["rows"]) and "Aquapanel" in d["board"]


def test_panels_render_in_react():
    """Server-render every practice question's panel with the real React components (esbuild + node)."""
    import json as _json
    import shutil
    import subprocess

    web = settings.data_dir.parent / "src" / "web"
    if not shutil.which("node") or not (web / "node_modules" / ".bin" / "esbuild").exists():
        pytest.skip("node / web dependencies not installed")
    tmp = settings.data_dir / "tmp"  # payloads hold registry values: data/ is gitignored
    tmp.mkdir(parents=True, exist_ok=True)
    pay = {q: dict(zip(("viz", "data"), panel(ITEMS[q]["Question"]))) for q in sorted(EXPECTED)}
    (tmp / "viz_payloads.json").write_text(_json.dumps(pay, ensure_ascii=False, default=str))
    subprocess.run([str(web / "node_modules" / ".bin" / "esbuild"), "scripts/render_check.tsx", "--bundle", "--platform=node",
                    "--jsx=automatic", f"--outfile={tmp / 'render_check.cjs'}", "--log-level=warning"], cwd=web, check=True)
    r = subprocess.run(["node", str(tmp / "render_check.cjs"), str(tmp / "viz_payloads.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
