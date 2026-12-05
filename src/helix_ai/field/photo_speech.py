"""What the glasses say after a photo: a short read-out of the product on the label, in Swiss German (and English).

Built only from the registry: the item and material number read on the label, the product type and material from
the product sheet description, documented substrates, what it is combined with, the screwdriver speed per substrate
and the impact-tool warning. No LLM is involved, so no number can be invented, and it is fast enough to speak right
after the photo. It always ends with: if you have a question, ask in the chat.
"""
from __future__ import annotations

import re

SUB = {"gsw": {"steel": "Stahl", "timber": "Holz", "concrete": "Beton", "aerated_concrete": "Porebeton"},
       "en": {"steel": "steel", "timber": "timber", "concrete": "concrete", "aerated_concrete": "aerated concrete"}}
END = {"gsw": "Wenn du no Frage hesch, stell sie eifach im Chat.", "en": "If you have any questions, ask in the chat box."}


def _join(xs: list[str], lang: str) -> str:
    if not xs:
        return ""
    andw = " und " if lang == "gsw" else " and "
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + andw + xs[-1]


def _kind(desc: str, family: str | None, lang: str) -> str:
    """Product type + material from the product sheet description ("Self-drilling carbon steel fastener ...")."""
    d = (desc or "").lower()
    stainless = "stainless" in d
    if "peel rivet" in d:
        t = {"gsw": "e Blindniete", "en": "a peel rivet"}
    elif "impact anchor" in d:
        t = {"gsw": "en Schlaganker", "en": "an impact anchor"}
    elif "telescopic" in d and family == "sleeve":
        t = {"gsw": "e Teleskop-Tülle", "en": "a telescopic sleeve"}
    elif family == "sleeve":
        t = {"gsw": "e Tülle", "en": "a sleeve"}
    elif "self-drilling" in d:
        t = {"gsw": "en selbschtbohrende Befeschtiger", "en": "a self-drilling fastener"}
    elif "self-tapping" in d or "self-threading" in d:
        t = {"gsw": "en selbschtfurchende Befeschtiger", "en": "a self-tapping fastener"}
    else:
        t = {"gsw": "en Befeschtiger", "en": "a fastener"}
    if family == "sleeve":
        return t[lang]
    mat = {"gsw": " us Edelstahl" if stainless else " us Kohlestahl",
           "en": " made of stainless steel" if stainless else " made of carbon steel"}
    return t[lang] + (mat[lang] if ("steel" in d) else "")


def _combined(desc: str, lang: str) -> str | None:
    d = (desc or "").lower()
    m = re.search(r"to be combined with ([a-z ]+?)(?:\.|$)", d)
    if not m:
        return None
    w = m.group(1)
    parts = []
    if "sleeve" in w:
        parts.append({"gsw": "Tülle", "en": "sleeves"}[lang])
    if "stress plate" in w:
        parts.append({"gsw": "Teller", "en": "stress plates"}[lang])
    if not parts:
        return None
    orw = " oder " if lang == "gsw" else " or "
    return ({"gsw": "Mer kombiniert en mit {x}.", "en": "It is combined with {x}."}[lang]).format(x=orw.join(parts))


def _rpm(card: dict, lang: str) -> str | None:
    """Screwdriver speed per substrate; substrates with the same range are named together."""
    groups: dict[str, list[str]] = {}
    for p in card.get("params", []):
        if p.get("param") != "rpm_range":
            continue
        m = re.search(r"(\d{2,5})\s*[–-]\s*(\d{2,5})", p.get("value", ""))
        if not m:
            continue
        rng = f"{m.group(1)} bis {m.group(2)}" if lang == "gsw" else f"{m.group(1)} to {m.group(2)}"
        where = SUB[lang].get(p.get("substrate"), "")
        groups.setdefault(rng, [])
        if where and where not in groups[rng]:
            groups[rng].append(where)
    if not groups:
        return None
    pre = "uf " if lang == "gsw" else "in "
    bits = [(pre + _join(ws, lang) + " " if ws else "") + rng for rng, ws in groups.items()]
    if lang == "gsw":
        return "D Drehzahl isch " + _join(bits, lang) + " Umdrehige pro Minute."
    return "Screwdriver speed: " + _join(bits, lang) + " revolutions per minute."


def _impact(card: dict, lang: str) -> str | None:
    if any(p.get("param") == "no_impact_tool" for p in card.get("params", [])):
        return {"gsw": "Bitte kei Schlagschruuber bruuche.", "en": "Do not use an impact tool."}[lang]
    return None


def for_label(label: dict, lang: str = "gsw") -> str:
    """One label from live.labels_from_ocr -> spoken text."""
    st = label.get("status")
    if st == "unknown":
        what = " / ".join(label.get("unknown") or label.get("lines") or [])
        return {"gsw": f"Die Etikette kenn ich nöd: {what} isch i de SFS-Unterlage nöd dokumentiert. Verlass di nöd uf die Etikette.",
                "en": f"I don't know this label: {what} is not in the SFS documents. Please don't use it on that basis."}[lang]
    if st == "check":
        n = label["near"][0]
        cs = n["candidates"]
        if label.get("mat_no") and any(c["number"] == label["mat_no"] for c in cs):
            cs = [c for c in cs if c["number"] == label["mat_no"]]  # the number of the item printed on the same label
        cands = (" oder " if lang == "gsw" else " or ").join(f"{c['number']} ({c['item']})" for c in cs)
        return {"gsw": f"D Nummer {n['read']} gits nöd i de Unterlage. Meinsch {cands}? Bitte nomal nöcher fotografiere.",
                "en": f"The number {n['read']} is not documented. Did you mean {cands}? Please take the photo again, closer."}[lang]
    card = label.get("card") or {}
    out = []
    if st == "family":
        out.append({"gsw": f"Das isch e {label.get('code')}, aber d Längi han ich nöd chöne läse.",
                    "en": f"This is a {label.get('code')}, but I could not read the length."}[lang])
    else:
        mat = f", Materialnummer {label['mat_no']}" if label.get("mat_no") else ""
        mat_en = f", material number {label['mat_no']}" if label.get("mat_no") else ""
        out.append({"gsw": f"Das isch d {label.get('item')}{mat}.", "en": f"This is the {label.get('item')}{mat_en}."}[lang])
    if card:
        use = [SUB[lang].get(s, s) for s in card.get("use_on", [])]
        kind = _kind(card.get("summary", "") + " " + (card.get("description") or ""), card.get("family"), lang)
        if use:
            out.append({"gsw": f"Das isch {kind} für {_join(use, lang)}.", "en": f"It is {kind} for {_join(use, lang)}."}[lang])
        no = [SUB[lang].get(s, s) for s in card.get("not_documented_on", [])]
        if no:
            out.append({"gsw": f"Für {_join(no, lang)} isch es nöd dokumentiert, det also nöd bruuche.",
                        "en": f"It is not documented for {_join(no, lang)}, so don't use it there."}[lang])
        for s in (_combined(card.get("description") or card.get("summary", ""), lang), _rpm(card, lang), _impact(card, lang)):
            if s:
                out.append(s)
    return " ".join(out)


def for_photo(labels: list[dict], lang: str = "gsw") -> str:
    """The read-out for one photo: the best label (confirmed first), or what to do when nothing was read."""
    order = {"confirmed": 0, "family": 1, "check": 2, "unknown": 3}
    labels = sorted(labels or [], key=lambda l: order.get(l.get("status"), 9))
    if not labels:
        body = {"gsw": "Ich ha uf em Foti kei SFS-Nummer chöne läse. Halt d Etikette chli nöcher.",
                "en": "I couldn't read an SFS number on the photo. Hold the label a bit closer."}[lang]
    else:
        body = for_label(labels[0], lang)
        more = len({l.get("item") or l.get("code") for l in labels if l.get("status") == "confirmed"}) - 1
        if more > 0:
            body += {"gsw": f" Uf em Foti hets no {more} wiiteri Produkt, d Details sind im Chat.",
                     "en": f" There are {more} more products in the photo; details are in the chat."}[lang]
    return f"{body} {END[lang]}"
