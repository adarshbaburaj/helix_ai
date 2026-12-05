"""Non-existent length: above the range → longest, below → shortest, inside → nearest, tie → both (DBQ false_premise)."""
from helix_ai.engine.pipeline import ask
from helix_ai.registry import tools as T


def test_length_alternatives_cases():
    assert [(c, [r["item"] for r in rs]) for c, rs in [T.length_alternatives("BS-6,1", w) for w in (320, 30, 105, 95)]] == [
        ("above", ["BS-6,1×300"]), ("below", ["BS-6,1×35"]), ("inside", ["BS-6,1×100"]), ("tie", ["BS-6,1×90", "BS-6,1×100"])]


def test_pitch_example_names_the_longest_only():
    a = ask("Gibt es die BS-6,1×320? Welche Mat.-Nr.?", "de")["answer"]
    assert "BS-6,1×300 mit Mat.-Nr. 2156413" in a and "×280" not in a and "nächstliegende" not in a


def test_tie_names_both_and_below_names_shortest():
    a = ask("Is there a BS-6,1×95? Mat. no.?", "en")["answer"]
    assert "BS-6,1×90, material no. 2155014" in a and "BS-6,1×100, material no. 2155075" in a
    a = ask("Is there a BS-6,1×30? What is its Mat. no.?", "en")["answer"]
    assert "shortest version is BS-6,1×35" in a and "longest" not in a
