"""Registry + routing tests (SPEC P4). Need the locally built data/ (gitignored); skipped otherwise."""
import json

import pytest

from helix_ai.config import settings

pytestmark = pytest.mark.skipif(not settings.registry_path.exists(), reason="registry not built (data/ is local only)")


def test_false_premise_item():
    from helix_ai.registry import tools as T
    d = T.exists("BS-6,1×320")["data"]
    assert d["exists"] is False
    assert d["longest"]["item"] == "BS-6,1×300" and d["longest"]["mat_no"] == "2156413"


def test_matno_reverse_lookup():
    from helix_ai.registry import tools as T
    rows = T.lookup_matno("1814780")["data"]
    assert rows and rows[0]["item"] == "FI-R-20×70n"


def test_pullthrough_not_tested():
    from helix_ai.registry import tools as T
    d = T.pullthrough("PVC", 2.0)["data"]
    assert d["tested"] is False
    assert d["tested_thicknesses_mm"] == [1.2, 1.5, 1.6, 1.8]


def test_bs61_range_page2():
    from helix_ai.registry import tools as T
    rows = T.variants_raw("BS-6,1")
    assert len(rows) == 17
    r300 = next(r for r in rows if r["length_mm"] == 300)
    assert r300["mat_no"] == "2156413" and r300["packing_unit"] == 500 and r300["src_page"] == 2
    assert next(r for r in rows if r["length_mm"] == 70)["packing_unit"] == 1000


def test_parsed_page_contains_matno():
    for line in (settings.parsed_dir / "pages.jsonl").open():
        r = json.loads(line)
        if r["doc_title"] == "Product Sheet BS-6,1" and r["doc_type"] == "product_sheet" and r["page"] == 2:
            assert "2156413" in r["text"]
            return
    pytest.fail("BS-6,1 product sheet page 2 not parsed")


def test_false_premise_suffix_naming():
    from helix_ai.registry import tools as T
    d = T.exists("TPA50×250n")["data"]
    assert d["exists"] is False and d["code"] == "TPA50n"
    assert T.exists("TPA50×230n")["data"]["exists"] is True


def test_overview_substrate_keys_match_product_sheets():
    from helix_ai.registry import tools as T
    keys = {r["substrate"] for r in T.q("SELECT DISTINCT substrate FROM substrate_support")}
    assert "aerated" not in keys and "aerated_concrete" in keys


def test_select_for_buildup_concrete_250():
    from helix_ai.registry import tools as T
    b = T.select_for_buildup("concrete", 250)["data"]["best"]
    assert b["fastener_item"] == "TIA-T25-6,3×90"
    assert b["sleeve_length_mm"] == 210 and (b["clamp_min_mm"], b["clamp_max_mm"]) == (220, 255)


def test_not_intended_bs61_concrete():
    from helix_ai.registry import tools as T
    d = T.not_intended("BS-6,1", "concrete")["data"]
    assert d["status"] == "not_documented" and set(d["documented_substrates"]) == {"steel", "timber"}
    assert "DT-4,8" in d["alternatives"]


@pytest.mark.parametrize("q,intent", [
    ("Was kostet die BS-6,1×100 pro 100 Stück?", "policy:price"),
    ("What is the EAN for the BS-6,1×80?", "policy:ean"),
    ("Welche Windsoglast habe ich in Zone 2?", "policy:design"),
    ("Passt die Tülle auf unsere Schraube?", "clarify"),
    ("Bitte die Materialnummer für die BS-6,1×320.", "false_premise"),
    ("Suche mir die Bezeichnung für diese Artikelnummer 1814780", "lookup_matno"),
    ("Welche Drehzahl für BS-6,1 in Holz?", "install"),
    ("Qual è il valore di estrazione della BS-6,1 su calcestruzzo?", "not_intended"),
    ("Welche TIA und Tüllenlänge brauche ich für 250 mm Aufbau auf Beton?", "select"),
    ("Quel est le numéro de matériel de la BS-6,1×80 ?", "lookup"),
    ("Qual è il numero di materiale della BS-6,1×80?", "lookup"),
    ("Il me faut le numéro de matériel de la TPA50×250n.", "false_premise"),
])
def test_router(q, intent):
    from helix_ai.engine.router import route
    assert route(q).intent == intent


def test_verifier_rejects_matno_of_other_item():
    from helix_ai.engine import verify as V
    facts = [{"id": "r1", "text": "BS-6,1×300 has material no. 2156413", "quote": "BS-6,1×300 300 500 2156413"}]
    ok = V.check({"answer": "Die BS-6,1×300 hat die Materialnummer 2156413.", "claims": []}, facts, [], "BS-6,1×300?", "de")
    bad = V.check({"answer": "Die BS-6,1×300 hat die Materialnummer 2156412.", "claims": []}, facts, [], "BS-6,1×300?", "de")
    assert ok["ok"] and not bad["ok"] and bad["bad_matnos"] == ["2156412"]


def test_predrill_aquapanel_isotak():
    from helix_ai.registry import tools as T
    d = T.predrill("Knauf Aquapanel", "isotak", 12.5)["data"]
    solo = {(r["membrane"], r["value"]) for r in d["rows"] if r["roof_board"] == "-"}
    assert solo == {("without", "Yes"), ("with", "Yes")}
    six = {(r["membrane"], r["value"]) for r in T.predrill("Knauf Aquapanel", "isotak", 6.0)["data"]["rows"] if r["roof_board"] == "-"}
    assert six == {("without", "No"), ("with", "Yes*")}


def test_predrill_route_and_strip_ids():
    from helix_ai.engine.pipeline import strip_evidence_ids
    from helix_ai.engine.router import route
    r = route("Muss ich bei einer 12,5 mm Knauf Aquapanel Deckplatte mit dem isotak Tüllensystem vorbohren?")
    assert r.intent == "predrill" and r.ent["board"] == "Knauf Aquapanel"
    assert strip_evidence_ids("DT-4,8 und TS-6,0 (siehe r1/r2).") == "DT-4,8 und TS-6,0."


def test_verifier_rejects_catalogue_number_for_lookup():
    """Catalogues use other article numbers (BS-6,1×90: 1747710) than the product sheet (2155014)."""
    from helix_ai.engine import verify as V
    facts = [{"id": "r1", "kind": "registry", "text": "BS-6,1×90 (90 mm): material no. 2155014, packing unit 500 pieces."}]
    pages = [{"id": "e2", "text": "BS-6,1×90 90 1747710", "plain": ""}]
    bad = V.check({"answer": "BS-6,1×90: 1747710.", "claims": []}, facts, pages, "BS-6,1×90?", "de", "lookup")
    ok = V.check({"answer": "BS-6,1×90: 2155014.", "claims": []}, facts, pages, "BS-6,1×90?", "de", "lookup")
    assert not bad["ok"] and "1747710" in bad["bad_matnos"] and ok["ok"]


def test_matno_both_types():
    from helix_ai.registry import tools as T
    kinds = {(h["kind"], h["item"]) for h in T.lookup_matno("1747710")["data"]}
    assert ("catalogue_artno", "BS-6,1×90") in kinds
    sheet = T.lookup_matno("2155014")["data"]
    assert sheet[0]["kind"] == "sheet_matno" and sheet[0]["item"] == "BS-6,1×90"


def test_catalogue_number_routing_and_facts():
    from helix_ai.engine import facts as F
    from helix_ai.engine.router import route
    ro = route("Was ist die Nummer 1747710?")
    assert ro.intent == "lookup_matno"
    txt = " ".join(f["text"] for f in F.build(ro).items)
    assert "catalogue article no." in txt and "2155014" in txt
    assert F.number_type_asked("Katalognummer der BS-6,1×90?") == "catalogue"
    assert F.number_type_asked("Materialnummer der BS-6,1×90?") == "sheet"
    assert F.number_type_asked("Artikelnummer der BS-6,1×90?") == "unclear"
    assert not any("1747710" in f["text"] for f in F.build(route("Materialnummer der BS-6,1×90?")).items)  # sheet asked
    fb = F.build(route("Artikelnummer der BS-6,1×90?"))
    assert any("1747710" in f["text"] for f in fb.items)  # unclear: mentioned, sheet number first
    assert fb.items[[i for i, f in enumerate(fb.items) if "1747710" in f["text"]][0] - 1]["text"].startswith("BS-6,1×90: material no. 2155014")


def test_templates_certain_and_render():
    from helix_ai.engine import facts as F
    from helix_ai.engine import templates as TP
    from helix_ai.engine.router import route

    def tpl(q):
        ro = route(q)
        return TP.render(ro, F.build(ro), q)

    t = tpl("Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die 300 mm?")
    assert t and "2156413" in t["answer"] and "35 mm" in t["answer"] and "VPE 500 Stk. für 80–300 mm" in t["answer"]
    t = tpl("Bitte die Materialnummer für die BS-6,1×320.")
    assert t["outcome"] == "no_answer" and "2156413" in t["answer"] and "320" in t["answer"]
    t = tpl("Was ist 1747710?")
    assert "1747710" in t["answer"] and "2155014" in t["answer"]
    t = tpl("Quel est le numéro de matériel de la BS-6,1x90 ?")
    assert "2155014" in t["answer"] and "1747710" not in t["answer"]  # sheet number asked: no catalogue mention
    assert tpl("What is the EAN / GTIN for the BS-6,1x80?")["outcome"] == "no_answer"
    # not certain → LLM path
    assert tpl("Welche Drehzahl für die BS-6,1 in Stahl?") is None
    assert tpl("Warum ist die BS-6,1×300 die längste Ausführung?") is None


def test_llm_hard_deadline(monkeypatch):
    import time

    import httpx

    from helix_ai import llm

    class Slow:
        def post(self, *a, timeout=None, **k):
            time.sleep(min(timeout, 0.3))
            raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(llm, "_http", lambda: Slow())
    monkeypatch.setattr(llm, "READ_CACHE", False)
    t0 = time.monotonic()
    try:
        llm.chat([{"role": "user", "content": "x"}], "m", use_cache=False, deadline=time.monotonic() + 0.5,
                 base_url="https://gateway.keera.ch/api/v1", api_key="")
        raise AssertionError("no timeout")
    except llm.LLMTimeout:
        pass
    assert time.monotonic() - t0 < 1.5


def test_label_number_misread_confirmation():
    from helix_ai.engine.pipeline import confirm_numbers
    from helix_ai.vision.perceive import confirm_question, misread_numbers
    m = misread_numbers("SFS BS-6,1x300 2158413 500 St.", ["BS-6,1"])
    assert m and m[0]["candidates"][0]["number"] == "2156413" and m[0]["candidates"][0]["item"] == "BS-6,1×300"
    assert "Meinten Sie 2156413 (BS-6,1×300)?" in confirm_question(m, "de")
    assert misread_numbers("2156413", ["BS-6,1"]) == []  # exact and consistent with the code on the label
    assert misread_numbers("9999999", []) == []  # nothing near: no prompt
    r = confirm_numbers("Was ist das?", m)
    assert r["outcome"] == "clarify" and r["confidence"] == "medium" and "2158413" not in r["claims"][0]["text"]


def test_outcome_label_as_answer_is_violation():
    from helix_ai.engine import verify as V
    v = V.check({"answer": "no_answer", "claims": []}, [], [], "Qual è il valore di estrazione della BS-6,1?", "it", "not_intended")
    assert not v["ok"] and V.severity(v) >= 10


def test_not_intended_pullout_question_is_template():
    from helix_ai.engine import facts as F
    from helix_ai.engine import templates as TP
    from helix_ai.engine.router import route
    q = "Qual è il valore di estrazione della BS-6,1 su calcestruzzo?"
    ro = route(q)
    t = TP.render(ro, F.build(ro), q)
    assert ro.intent == "not_intended" and t and t["outcome"] == "no_answer" and "BS-6,1" in t["answer"]


def test_cite_index_page_detection_and_question_values():
    from helix_ai.engine import cite as C
    toc = "\n".join(f"{l} - Declaration{'.' * 40}{i}" for i, l in enumerate(["EN", "DE", "FR", "IT", "CZ"], 3))
    assert C.is_index_page(toc)
    assert not C.is_index_page("Anwendung\nLastverteilteller, konvex\nMaterial: Stahl\n82\n40\nØ 7\n5.8\n1.0")
    strong, weak = C.answer_values("Use IF/IG-C-82×40 for BS-6,1 (EAD 030351).", [], question="Which plate for BS-6,1?")
    assert ("code", "IF/IG-C-82×40") in strong and all(v != "BS-6,1" for _, v in strong)
    assert "82" in weak


def test_cite_assign_prefers_value_page():
    from helix_ai.engine import cite as C
    from helix_ai.index import search as S
    rec = S.db().execute("SELECT doc_id, page FROM pages WHERE doc_title='Flachdach-Katalog 2025' AND page IN (108,124)").fetchall()
    pages = [{"doc_id": r["doc_id"], "page": r["page"]} for r in rec]
    out = C.assign("Für harte Untergründe ist IF/IG-C-82×40 vorgesehen (EAD 030351-00-0402, FM 4470).", [], [], pages, "de",
                   question="Welchen Lastverteilteller auf Aquapanel?")
    assert out and out[0]["page"] == 124 and out[0]["assigned"] == "deterministic"


def test_star_marker_follows_each_sheets_legend():
    """RP50n: '*' = with hexagon inner shaft (not discontinued); FI-P-16,0 / FI-P-6,8: '*' = discontinued."""
    from helix_ai.registry import tools as T
    rp = {r["item"]: r for r in T.variants_raw("RP50n")}
    assert not any(r["discontinued"] for r in rp.values())
    assert rp["RP50×730n"]["description"] == "With hexagon inner shaft"
    disc = {r["item"] for r in T.q("SELECT item FROM variant WHERE discontinued=1")}
    assert disc == {"FI-P-16,0-EPDM", "FI-P-6,8-EPDM"}
