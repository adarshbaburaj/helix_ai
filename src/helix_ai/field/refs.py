"""Resolve spoken references to confirmed products: "this component" / "diese Schraube" → the product confirmed on the
current photo; "the previous screw" / "die vorherige Schraube" → the one confirmed on the photo before.

Only registry-confirmed identities (read from a label) are substituted. If nothing is confirmed, the reference stays
in the question and the engine's own ask-back rule (deictic + part → clarify) asks which product is meant.
"""
from __future__ import annotations

import re

PART_EN = r"(?:screw|fastener|sleeve|plate|stress plate|component|part|product|one|item)"
PART_DE = r"(?:Schraube|Befestiger|Tülle|Teller|Lastverteilteller|Bauteil|Komponente|Teil|Produkt|Artikel)"

PREVIOUS = [
    re.compile(rf"\bthe\s+(?:previous|last|earlier|other)\s+{PART_EN}\b", re.I),
    re.compile(rf"\b(?:die|der|das|den|dem)\s+(?:vorherige[nrsm]?|letzte[nrsm]?|vorige[nrsm]?|andere[nrsm]?)\s+{PART_DE}\b", re.I),
]
CURRENT = [
    re.compile(rf"\b(?:this|that)\s+{PART_EN}\b", re.I),
    re.compile(rf"\b(?:the\s+{PART_EN}\s+(?:here|in the photo|on the photo))\b", re.I),
    re.compile(rf"\b(?:diese[nrsm]?|dieses)\s+{PART_DE}\b", re.I),
    re.compile(rf"\b(?:die|der|das|den|dem)\s+{PART_DE}\s+(?:hier|da|auf dem Foto)\b", re.I),
]
# bare pronouns ("Can I use it on concrete?", "Kann ich das auf Beton verwenden?"): only as the object of a verb or
# right before a preposition, so "das Teil" / "this screw" keep the rules above and "it is raining" is untouched
_VERBS_EN = ["use", "install", "fit", "put", "mount", "fix", "set", "is", "does", "will", "can"]
PRONOUN = [re.compile(rf"(?<=\b{v} )(?:it|this|that)\b(?!\s+{PART_EN}\b)", re.I) for v in _VERBS_EN] + [
    # not "Was ist das für eine Schraube?" ("what kind of"): the label on the photo answers that as a lookup
    re.compile(r"\b(?:es|das|diese[ns]?)\b(?=\s+(?:auf|in|für|bei|mit|im|am)\b)(?!\s+für\s+ein)", re.I),
    re.compile(r"(?<=\bist )(?:das|es)\b(?=\s*\?)", re.I),
]
ARTICLE = {"en": "the {x}", "de": "die {x}"}


def resolve(question: str, history: list[dict], lang: str) -> tuple[str, list[dict]]:
    """history: confirmed products newest first ({'item' or 'code', 'capture_id', ...}). Returns (question, refs)."""
    refs: list[dict] = []
    current = history[0] if history else None
    previous = history[1] if len(history) > 1 else None

    def name(p):
        return p.get("item") or p.get("code")

    def sub(pats, target, kind, q):
        for rx in pats:
            for m in list(rx.finditer(q)):
                if target is None:
                    refs.append({"phrase": m.group(0), "kind": kind, "resolved": None})
                    continue
                rep = ARTICLE.get(lang, "{x}").format(x=name(target))
                refs.append({"phrase": m.group(0), "kind": kind, "resolved": name(target), "capture_id": target.get("capture_id")})
                q = q.replace(m.group(0), rep, 1)
        return q

    q = sub(PREVIOUS, previous, "previous", question)  # first: 'the previous screw' must not be read as 'this screw'
    q = sub(CURRENT, current, "current", q)
    if current is not None and not refs:  # a bare pronoun only when nothing more specific matched
        q = sub(PRONOUN, current, "current", q)
    return q, refs
