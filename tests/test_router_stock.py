"""'In which lengths is X available' is a range lookup; stock/delivery refusal only for quantities, dates, lead time, stock."""
import pytest

from helix_ai.engine.router import route

RANGE = [("In welchen Längen ist die BS-6,1 lieferbar?", "de"), ("En quelles longueurs la BS-6,1 est-elle disponible ?", "fr"),
         ("In quali lunghezze è disponibile la BS-6,1?", "it"), ("Which lengths is the BS-6,1 available in?", "en")]
STOCK = [("Ist die BS-6,1×300 ab Lager lieferbar?", "de"), ("Wie ist die Lieferzeit für 5000 Stück BS-6,1×120?", "de"),
         ("Is the BS-6,1×300 in stock?", "en"), ("What is the lead time for BS-6,1×300?", "en"),
         ("Quand la BS-6,1×300 est-elle disponible ?", "fr"), ("La BS-6,1×300 è disponibile in magazzino?", "it"),
         ("Können Sie 20 Kartons BS-6,1×200 bis Freitag liefern?", "de")]


@pytest.mark.parametrize("q,lang", RANGE)
def test_lengths_available_is_a_lookup(q, lang):
    assert route(q, lang).intent == "lookup"


@pytest.mark.parametrize("q,lang", STOCK)
def test_stock_quantities_dates_are_commercial(q, lang):
    assert route(q, lang).intent == "policy:commercial"


def test_missing_item_with_stock_word_stays_false_premise():
    assert route("Habt ihr die BS-6,1×320 an Lager? Welche Mat.-Nr. hat sie?", "de").intent == "false_premise"
