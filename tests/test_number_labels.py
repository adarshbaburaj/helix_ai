"""Mat.-Nr. vs Art.-Nr. labels next to 7-digit numbers are fixed deterministically from the registry type."""
from helix_ai.engine.verify import fix_number_labels, number_kinds

K = {"2156413": {"sheet"}, "1747710": {"cat"}, "1814916": {"sheet", "cat"}, "1713511": {"sheet", "cat"}}
k = lambda n: K.get(n, set())  # noqa: E731


def test_wrong_label_fixed_all_languages():
    assert fix_number_labels("BS-6,1×300 hat die Art.-Nr. 2156413.", "de", k)[0] == "BS-6,1×300 hat die Mat.-Nr. 2156413."
    assert fix_number_labels("Die Materialnummer ist 1747710.", "de", k)[0] == "Die Art.-Nr. ist 1747710."
    assert fix_number_labels("The article no. 2156413 fits.", "en", k)[0] == "The material no. 2156413 fits."
    assert fix_number_labels("Le n° d'article 2156413 convient.", "fr", k)[0] == "Le n° de matériel 2156413 convient."
    assert fix_number_labels("Il n. articolo è 2156413.", "it", k)[0] == "Il n. materiale è 2156413."


def test_number_before_label():
    out, fx = fix_number_labels("Die Nummer 2156413 ist die Art.-Nr. der BS-6,1×300.", "de", k)
    assert out == "Die Nummer 2156413 ist die Mat.-Nr. der BS-6,1×300." and fx[0]["numbers"] == ["2156413"]


def test_two_labels_in_one_sentence():
    out, fx = fix_number_labels("The article no. 2156413 and material no. 1747710.", "en", k)
    assert out == "The material no. 2156413 and article no. 1747710." and len(fx) == 2


def test_left_alone_when_correct_both_mixed_or_unknown():
    for a in ("Material-Nr. 1814916 bzw. 1713511.",     # number is both types
              "Mat.-Nr. 2156413.",                       # correct
              "Art.-Nr.: 2156413, 1747710.",             # mixed under one label
              "Art.-Nr. 9999999.",                       # unknown number
              "Mat.-Nr. der BS-6,1×90 ist 2155014; im Katalog 1747710."):  # label not next to the number
        assert fix_number_labels(a, "de", k) == (a, [])


def test_registry_kinds():
    assert number_kinds("2156413") == {"sheet"}
    assert number_kinds("1814916") == {"sheet", "cat"}


# --- number attribution (dev FS-X09) ---
from helix_ai.engine.verify import attribution_check, sentences  # noqa: E402

V0 = {"ok": True, "violations": []}


def _viol(a):
    return attribution_check({"answer": a}, V0)["violations"]


def test_number_after_other_item_is_flagged():
    a = ("Für 250 mm Aufbau auf Beton benötigen Sie TIA-T25-6,3×90 mit Tülle RP50n, RP75n von 210 mm Länge "
         "(Material-Nr. 1814916). Die Packungseinheit beträgt 500 Stück.")
    v = _viol(a)
    assert len(v) == 1 and "1814916 belongs to RP50×210n, not to RP75n" in v[0]
    assert "belongs to RP50×210n, not to TIA-T25-6,3×90" in _viol("TIA-T25-6,3×90 hat die Mat.-Nr. 1814916.")[0]


def test_paired_groups_and_own_items_pass():
    assert _viol("Sie benötigen TIA-T25-6,3×90 und die Tüllen RP50n oder RP75n mit 210 mm (Art.-Nr. 1814916 bzw. 1713511).") == []
    assert _viol("TIA-T25-6,3×90 (Mat.-Nr. 1748379) mit RP50×210n (Mat.-Nr. 1814916).") == []
    assert _viol("Die Mat.-Nr. ist 1814916.") == []  # no item named: not judged


def test_sentences_keep_abbreviations():
    assert sentences("TIA-T25-6,3×90 hat die Mat.-Nr. 1814916. Siehe S. 3 und mehr.") == [
        "TIA-T25-6,3×90 hat die Mat.-Nr. 1814916.", "Siehe S. 3 und mehr."]


def test_strip_misattributed_keeps_sentence():
    from helix_ai.engine.verify import strip_misattributed
    a = {"answer": "TIA-T25-6,3×90 mit Tülle RP50n, RP75n von 210 mm Länge (Material-Nr. 1814916). Klemmlänge 220–255 mm."}
    v = attribution_check(a, V0)
    out = strip_misattributed(a, v)
    assert out["answer"] == "TIA-T25-6,3×90 mit Tülle RP50n, RP75n von 210 mm Länge. Klemmlänge 220–255 mm."
    assert out["confidence"] == "low"


def test_strip_removes_whole_phrase_no_fragment():
    """DBQ-124: '… und die Materialnummer 1808431, jedoch …' must not become '… und die, jedoch …'."""
    from helix_ai.engine.verify import strip_misattributed
    a = {"answer": "Die Preise für den Karton ASTL50/460-560 sind nicht angegeben. Die Produktinformationen enthalten die "
                   "Artikelbezeichnung ASTL50/460-560, die Clamping-Länge von 460 bis 560 mm und die Materialnummer 1808431, "
                   "jedoch keine Preisangaben."}
    out = strip_misattributed(a, {"misattributed": ["1808431"]})["answer"]
    assert "1808431" not in out and "und die," not in out and "und die ," not in out
    assert out.endswith("460 bis 560 mm, jedoch keine Preisangaben.")
    en = strip_misattributed({"answer": "It fits RP50n and its material no. 1814916, see p. 2."}, {"misattributed": ["1814916"]})
    assert en["answer"] == "It fits RP50n, see p. 2."
