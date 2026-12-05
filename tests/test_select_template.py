"""Build-up selection is answered from the registry combination table by a template (dev FS-X09), no LLM."""
from helix_ai.engine import facts as F
from helix_ai.engine import templates as TPL
from helix_ai.engine.router import route
from helix_ai.engine.verify import attribution_check


def _render(q, lang):
    ro = route(q, lang)
    return ro, TPL.render(ro, F.build(ro), q)


def test_select_template_names_each_number_next_to_its_item():
    ro, t = _render("Welche TIA und Tüllenlänge brauche ich für 250 mm Aufbau auf Beton?", "de")
    assert ro.intent == "select" and t is not None
    a = t["answer"]
    for s in ("TIA-T25-6,3×90 (Mat.-Nr. 1748379", "RP50×210n, Mat.-Nr. 1814916", "RP75×210n, Mat.-Nr. 1713511",
              "Tüllenlänge 210 mm", "220–255 mm"):
        assert s in a
    assert attribution_check(t, {"ok": True, "violations": []})["violations"] == []


def test_select_with_a_second_ask_goes_to_the_llm():
    _, t = _render("Welche TIA und Tülle für 250 mm Aufbau auf Beton, und warum nicht TI-T25?", "de")
    assert t is None
