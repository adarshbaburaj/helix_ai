"""Normalisation of product codes, numbers and language detection (SPEC §6.1)."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

# ------------------------------------------------------------------ text

_MULT_RE = re.compile(r"(?<=\d)\s*[xX\*×]\s*(?=\d)")


def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def norm_text(s: str) -> str:
    """Matching form: NFKC, unify dashes/multiply signs/spaces, lowercase, decimal comma → dot."""
    s = nfkc(s)
    s = s.replace("‐", "-").replace("‑", "-").replace("‒", "-").replace("–", "-").replace("—", "-")
    s = s.replace("­", "")  # soft hyphen
    s = _MULT_RE.sub("×", s)
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)
    s = re.sub(r"\s+", " ", s)
    return s.lower().strip()


def code_key(code: str) -> str:
    """Canonical key for a product code / item: 'BS-6,1 × 300' → 'bs6.1×300', 'FI-R-20n' → 'fir20n'."""
    s = norm_text(code)
    s = s.replace(" ", "").replace("-", "").replace("_", "")
    s = s.replace("x", "×") if re.search(r"\d[x]\d", s) else s
    return s


def numbers_in(s: str) -> set[str]:
    """All numeric tokens in normalised form ('6,1' → '6.1', '1 000' → '1000')."""
    t = norm_text(s)
    t = re.sub(r"(?<=\d)[ '’](?=\d{3}\b)", "", t)  # thousands separators
    return set(re.findall(r"\d+(?:\.\d+)?", t))


MATNO_RE = re.compile(r"(?<![\d.,])(\d{5,7})(?![\d.,]\d)")  # SFS material numbers: 5–7 digits (validated against the registry)


def matnos_in(s: str) -> list[str]:
    return MATNO_RE.findall(nfkc(s))


def swiss_spelling(s: str) -> str:
    return s.replace("ß", "ss")


# ------------------------------------------------------------------ language

_STOP = {
    "de": "der die das und ist nicht mit für von den dem ein eine zu auf werden wird bei auch oder welche welcher welches "
          "gibt muss kann ich wir sie es im aus wie was wo sind bitte schraube tülle dach holz beton stahl vorbohren".split(),
    "en": "the and is not with for of to a an in on are be can which what how does do i we it this that there "
          "screw sleeve roof timber wood concrete steel".split(),
    "fr": "le la les et est pas avec pour de des du un une en sur sont peut quel quelle quels comment je nous il "
          "vis douille toiture bois béton acier".split(),
    "it": "il lo la gli le e è non con per di del della un una in su sono può quale quali come io noi "
          "vite tassello tetto legno calcestruzzo acciaio".split(),
}
_STOPSETS = {k: set(v) for k, v in _STOP.items()}
# words that occur in one language only (weight 2): short code-heavy questions often have just one or two words,
# and the shared articles (la / le / in / e) left FR and IT tied ("Esiste la BS-6,1×320? Che numero ha?" → French)
_DISTINCT = {
    "de": "habt hat haben gibt welche welchen welcher wie lang länge längen nummer lieferbar brauche passt passende".split(),
    "en": "there its is what which how length lengths number available need does fit".split(),
    "fr": "existe est-ce qu'est quel quelle quels quelles son sa ses numéro longueur longueurs disponible faut "
          "puis-je pouvez avez-vous combien".split(),
    "it": "esiste che ha hanno numero qual quale quali lunghezza lunghezze disponibile codice serve posso avete "
          "quanto quanti c'è dove questa questo della dello degli delle".split(),
}
_DISTINCTSETS = {k: set(v) for k, v in _DISTINCT.items()}


def detect_lang(text: str, default: str = "en") -> str:
    """Stopword vote over DE/EN/FR/IT. Returns 'de' | 'en' | 'fr' | 'it'."""
    words = re.findall(r"[a-zàâäçéèêëîïôöùûüßœ]+(?:[-'’][a-zàâäçéèêëîïôöùûüßœ]+)?", nfkc(text).lower())
    if not words:
        return default
    c = Counter()
    for w in words:
        w = w.replace("’", "'")
        for lang, st in _STOPSETS.items():
            if w in st or w.split("-")[0] in st:
                c[lang] += 1
        for lang, st in _DISTINCTSETS.items():
            if w in st:
                c[lang] += 2
    # German nouns / umlauts tip-break
    if any(ch in text for ch in "äöüß"):
        c["de"] += 1
    if not c:
        return default
    best, n = c.most_common(1)[0]
    return best if n > 0 else default
