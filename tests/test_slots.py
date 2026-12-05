"""Reflex v3 slot extractor. Sentences written for these tests (not eval items). Needs the local registry."""
import pytest

from helix_ai.config import settings

pytestmark = pytest.mark.skipif(not settings.registry_path.exists(), reason="registry not built (data/ is local only)")


def X(q):
    from helix_ai.reflex.slots import extract
    return extract(q)


# ---------------------------------------------------------------- product codes / numbers

def test_code_and_item():
    s = X("Gibt es die BS-6,1 auch in 300?")
    assert "BS-6,1" in s.codes and s.has("product_code")
    s = X("I need the BS-6,1×300 for tomorrow")
    assert "BS-6,1×300" in s.items and "BS-6,1" in s.codes


def test_matno():
    s = X("Was ist Mat.-Nr. 2156413?")
    assert s.matnos == ["2156413"] and s.has("product_code")


def test_unknown_number_is_not_a_code():
    s = X("What about number 9999999?")
    assert not s.matnos and not s.has("product_code")


def test_no_code_in_plain_question():
    assert not X("Welche Schraubenlänge brauche ich?").has("product_code")


# ---------------------------------------------------------------- membranes (incl. the product-name trap)

@pytest.mark.parametrize("q,typ", [
    ("Durchzugswert einer PVC-Bahn 1,5 mm mit isoweld?", "PVC"),
    ("pull-through on a 1.2 mm TPO membrane", "TPO/FPO"),
    ("membrane FPO de 1,8 mm avec isoweld", "TPO/FPO"),
    ("membrana EPDM da 1,5 mm", "EPDM"),
    ("une membrane en polychlorure de vinyle", "PVC"),
    ("eine Bahn aus thermoplastische Polyolefine", "TPO/FPO"),
    ("auf Bitumen geklebt", "BITUMEN"),
    ("membrana bituminosa", "BITUMEN"),
])
def test_membrane_types(q, typ):
    assert X(q).membrane == typ


def test_membrane_product_name_from_registry():
    s = X("Welchen Wert hat isoweld auf Sikaplan mit 1,5 mm?")
    assert s.membrane and s.membrane.startswith("product:")


def test_coating_suffix_in_plate_name_is_not_the_membrane():
    s = X("Welchen Durchzugswert hat isoweld mit dem FI-P-6,8-PVC Teller bei einer 1,5 mm Bahn?")
    assert s.membrane is None and not s.has("membrane")
    assert "FI-P-6,8-PVC" in s.items
    s = X("pull-through with plate FI-P-16,0-EPDM-BLACK on a 1.2 mm membrane")
    assert s.membrane is None


def test_spaced_item_name_still_masked():
    s = X("Is the FI-P-6,8 PVC plate right for a 1.5 mm membrane?")
    assert s.membrane is None and "FI-P-6,8-PVC" in s.items


def test_membrane_named_next_to_plate():
    s = X("FI-P-6,8-PVC auf einer EPDM-Bahn 1,2 mm?")
    assert s.membrane == "EPDM"


def test_no_membrane():
    s = X("Welchen Durchzugswert hat isoweld bei einer 1,8 mm Bahn?")
    assert s.membrane is None and s.membrane_thickness_mm == 1.8


# ---------------------------------------------------------------- substrates

@pytest.mark.parametrize("q,sub", [
    ("Schraube für Holz", "timber"), ("screw for timber", "timber"), ("vis pour le bois", "timber"),
    ("vite per legno", "timber"), ("auf Beton", "concrete"), ("dans le béton", "concrete"),
    ("in calcestruzzo", "concrete"), ("on steel deck", "steel"), ("auf Stahltrapezblech", "steel"),
    ("sur la tôle d'acier", "steel"), ("su lamiera d'acciaio", "steel"), ("auf Porenbeton", "aerated_concrete"),
    ("béton cellulaire", "aerated_concrete"), ("auf Stahlbeton", "concrete"),
])
def test_substrates(q, sub):
    assert X(q).substrate == sub


def test_no_substrate():
    assert X("What screw length do I need for 140 mm of insulation?").substrate is None


# ---------------------------------------------------------------- build-up vs thickness

def test_buildup_mm():
    s = X("Welche Tülle für 160 mm Aufbau auf Holz?")
    assert s.buildup_mm == 160 and s.substrate == "timber" and s.membrane_thickness_mm is None


def test_thickness_not_buildup():
    s = X("membrane PVC de 1,5 mm")
    assert s.membrane_thickness_mm == 1.5 and s.buildup_mm is None


def test_number_in_code_is_not_buildup():
    s = X("Welche Länge hat die BS-6,1×300 mm?")
    assert s.buildup_mm is None


def test_sleeve_size_without_mm_is_not_buildup():
    assert X("Passt die 100er Tülle zu unseren Schrauben?").buildup_mm is None


# ---------------------------------------------------------------- product_code slot = the fastener (template defs)

def test_sleeve_alone_leaves_fastener_missing():
    s = X("Geht die TPA50n mit den Schrauben vom letzten Auftrag?")
    assert s.codes == ["TPA50n"] and not s.has("product_code")


def test_fastener_fills_product_code():
    assert X("Mit welcher Drehzahl setze ich die BS-6,1?").has("product_code")


def test_sleeve_plus_fastener_fills_product_code():
    assert X("Geht die TPA50n mit der BS-6,1?").has("product_code")
