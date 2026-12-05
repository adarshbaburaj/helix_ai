"""Field Copilot: demo project memory, OCR → registry identity, references, zone context, turns through the engine."""
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from helix_ai.field import copilot as FC
from helix_ai.field import refs as R
from helix_ai.field.memory import Memory


def label(*lines) -> bytes:
    im = Image.new("RGB", (900, 120 + 90 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 48)
    for i, t in enumerate(lines):
        d.text((30, 40 + 90 * i), t, fill="black", font=f)
    b = io.BytesIO()
    im.save(b, format="JPEG")
    return b.getvalue()


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    m = Memory(tmp_path / "p.sqlite")
    monkeypatch.setattr(FC, "_mem", m)
    return m


def test_demo_project_is_marked_and_has_two_zones(mem):
    p = mem.project()
    assert p["demo"] is True and "DEMO" in p["note"] and p["name"] == "Basel Roof A"
    assert [(z["id"], z["substrate"], z["membrane"], z["buildup_mm"]) for z in p["zones"]] == [
        ("A", "steel", "PVC", 150), ("B", "concrete", "TPO", 250)]


def test_capture_confirms_identity_only_from_a_registry_label(mem):
    c = FC.capture(label("SFS BS-6,1x300", "Mat.-Nr. 2156413"), "test")
    assert [x["item"] for x in c["confirmed"]] == ["BS-6,1×300"] and c["decision"] == "exact"
    blank = FC.capture(label(""), "test")  # a photo without readable label: nothing is confirmed
    assert blank["confirmed"] == [] and blank["decision"] == "unknown"
    fake = FC.capture(label("XYZ-9,9x999", "Mat.-Nr. 1234567"), "test")
    assert fake["confirmed"] == []


def test_compatibility_per_zone(mem):
    c = FC.capture(None, "test", label_text="BS-6,1×300 2156413")
    assert c["compatibility"][0]["status"] == "documented"  # zone A: steel
    mem.set_zone("B")
    c = FC.capture(None, "test", label_text="BS-6,1×300 2156413")
    comp = c["compatibility"][0]
    assert comp["status"] == "not documented" and comp["membrane_status"] == "not assessed"
    assert "TIA-T25-6,3" in comp["alternatives"] or comp["alternatives"]


def test_references_resolve_to_confirmed_products_only():
    hist = [{"item": "TIA-T25-6,3×90", "capture_id": 2}, {"item": "BS-6,1×300", "capture_id": 1}]
    q, refs = R.resolve("Does the previous screw fit and what about this component?", hist, "en")
    assert q == "Does the BS-6,1×300 fit and what about the TIA-T25-6,3×90?"
    q, _ = R.resolve("Welche Mat.-Nr. hat die vorherige Schraube?", hist, "de")
    assert "die BS-6,1×300" in q
    q, refs = R.resolve("Does this screw fit?", [], "en")
    assert q == "Does this screw fit?" and refs[0]["resolved"] is None  # engine asks back


def test_turns_use_memory_zone_and_engine(mem):
    FC.capture(None, "test", label_text="BS-6,1×300 2156413")
    t = FC.turn("What is the material number of this screw?", "en", speak=False)
    assert "2156413" in t["result"]["answer"] and t["zone_context"] is None
    mem.set_zone("B")
    t = FC.turn("Welche TIA und Tülle brauche ich hier?", "de", speak=False)
    assert t["zone_context"] and "Beton" in t["zone_context"] and "250 mm" in t["zone_context"]
    assert "TIA-T25-6,3×90" in t["result"]["answer"]
    rows = mem.turns()
    assert rows[0]["zone"] == "B" and rows[0]["answer"] and rows[1]["references_json"][0]["resolved"] == "BS-6,1×300"


def test_unresolved_reference_keeps_uncertainty(mem):
    t = FC.turn("Does this screw fit on concrete?", "en", speak=False)
    assert t["references"][0]["resolved"] is None
    assert t["result"]["outcome"] in ("clarify", "no_answer")


def test_spoken_line_keeps_abbreviations_and_drops_parentheses():
    a = ("Für 250 mm Aufbau auf Beton: Befestiger TIA-T25-6,3×90 (Mat.-Nr. 1748379, VPE 250 Stk.) mit Tülle RP50n "
         "(RP50×210n, Mat.-Nr. 1814916) oder RP75n, Tüllenlänge 210 mm; deckt 220–255 mm ab. Alternative: TIA-T25-6,3×120.")
    line = FC.spoken_line(a, "de")
    assert line.startswith("Für 250 mm Aufbau auf Beton: Befestiger TIA-T25-6,3×90 mit Tülle RP50n oder RP75n")
    assert "Mat.-Nr." not in line and line.endswith("Details auf dem Dashboard.")


def test_local_whisper_transcribes_a_recording(tmp_path):
    import subprocess
    from helix_ai.field import stt_local
    aiff, wav = tmp_path / "q.aiff", tmp_path / "q.wav"
    subprocess.run(["say", "-v", "Samantha", "-o", str(aiff), "What is the material number of this screw?"], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)], check=True)
    r = stt_local.transcribe(wav.read_bytes(), "en")
    assert r["text"].lower().startswith("what is the material number of this screw")


def test_video_data_comes_from_the_registry_only():
    from helix_ai.field import video
    from helix_ai.registry import tools as T
    d = video.data_for_zone("B")
    sel = T.select_for_buildup("concrete", 250)["data"]["best"]
    assert d["selection"]["clamp_min_mm"] == sel["clamp_min_mm"] and d["selection"]["clamp_max_mm"] == sel["clamp_max_mm"]
    v = next(x for x in T.variants_raw("TIA-T25-6,3") if x["item"] == d["product"]["item"])
    assert d["product"]["matno"] == v["mat_no"] and d["product"]["pu"] == f"{v['packing_unit']} pcs"
    assert "fictional" in d["selection"]["zone"]
