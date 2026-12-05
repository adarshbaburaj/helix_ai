"""Short, code-heavy questions in all four languages (DBQ: Italian false-premise questions were answered in French)."""
import pytest

from helix_ai.normalize import detect_lang

CASES = [("it", "Esiste la BS-6,1×320? Che numero ha?"), ("fr", "Est-ce que la BS-6,1×320 existe ? Quel est son numéro ?"),
         ("en", "Is there a BS-6,1×320? What is its Mat. no.?"), ("de", "Habt ihr die BS-6,1×320 an Lager? Welche Mat.-Nr. hat sie?"),
         ("it", "Codice della RP50×210n?"), ("fr", "Numéro de la RP50×210n ?"), ("de", "Mat.-Nr. der RP50×210n?"),
         ("en", "Mat. no. of RP50×210n?"), ("it", "Qual è il numero della TI-T25-6,3×80?"),
         ("fr", "Quel est le numéro de la TI-T25-6,3×80 ?"), ("it", "In quali lunghezze è disponibile la BS-6,1?"),
         ("fr", "En quelles longueurs la BS-6,1 est-elle disponible ?"), ("it", "Posso posare la BS-6,1 su calcestruzzo?"),
         ("fr", "Puis-je poser la BS-6,1 sur béton ?"), ("de", "Darf ich die BS-6,1 auf Beton verwenden?"),
         ("en", "May I install the BS-6,1 on concrete?"), ("it", "La RP50n è disponibile?"), ("fr", "La RP50n existe-t-elle ?"),
         ("it", "Che lunghezza ha la RP50×210n?"), ("de", "Gibt es die RP50×730n?")]


@pytest.mark.parametrize("lang,q", CASES)
def test_short_questions(lang, q):
    assert detect_lang(q) == lang


@pytest.mark.parametrize("q,lang,start", [
    ("Posso posare la LBS-8,0 su un solaio in calcestruzzo?", "it", "No. La LBS-8,0 non è prevista"),
    ("Posso posare la TI-T25-6,3 su un tavolato in legno?", "it", "No. La TI-T25-6,3 non è prevista"),
    ("Puis-je poser la BS-6,1 sur béton ?", "fr", "Non. La BS-6,1 n'est pas prévue"),
    ("Darf ich die BS-6,1 auf Beton montieren?", "de", "Nein. Die BS-6,1 ist nicht"),
    ("May I install the BS-6,1 on concrete?", "en", "No. BS-6,1 is not intended")])
def test_wrong_substrate_install_verbs_use_the_template_in_the_question_language(q, lang, start):
    """DBQ-099/115: the install verb (posare / poser / montieren / install) vetoed the template; the 8B answered in English."""
    from helix_ai.engine.pipeline import ask
    r = ask(q)
    assert r["trace"]["model"] == "template" and r["lang"] == lang and r["answer"].startswith(start)
