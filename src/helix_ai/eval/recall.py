"""Retrieval recall on dev (train + extra) items with a known gold source. No LLM calls (cached translations only).

uv run python -m helix_ai.eval.recall [--tag note] [--no-translations]

For each item: rank of the gold document and of the gold document+page in the evidence list the pipeline would build
(registry-fact pages first, then hybrid search with k=20), and whether it is in the top 5 / 10 / 20.
Never run on the test split. Writes outputs/recall_<tag>.json (ids, ranks, titles of SFS docs: no SFS text).
"""
from __future__ import annotations

import argparse
import json

from .. import llm
from ..config import settings
from ..engine import adaptive as AD
from ..engine import facts as F
from ..engine import pipeline as P
from ..engine.router import route
from ..index import search as S
from . import judge as J
from .run_eval import load_split

KS = (5, 10, 20)


def evidence_list(question: str, lang: str | None, translations: bool = True, k: int = 20, adaptive: bool = True) -> tuple[list[dict], dict]:
    ro = route(question, lang)
    fb = F.build(ro)
    refs = [(f["doc_id"], f["page"]) for f in fb.items if f.get("doc_id") and f.get("page")]
    pages = S.page_evidence(list(dict.fromkeys(refs))[:3], ro.lang) if refs else []
    extra_q = P._translations(question, ro.lang) if translations else []
    sr = S.search(question, ro.lang, codes=ro.ent["codes"], k=k, extra_queries=extra_q, rerank_top=max(24, k * 2),
                  open_question=ro.intent == "open_question")
    have = {(p["doc_id"], p["page"]) for p in pages}
    pages += [p for p in sr["items"] if (p["doc_id"], p["page"]) not in have]
    info = {"intent": ro.intent, "translations": extra_q}
    if adaptive and AD.ENABLED and ro.intent not in P.DETERMINISTIC:  # same second round as the pipeline (k = 8 there)
        top, info["sufficiency"] = AD.run(question, ro.lang, ro, fb, pages[:8], extra_q, k=8)
        rest = [p for p in pages if (p["doc_id"], p["page"]) not in {(q["doc_id"], q["page"]) for q in top}]
        pages = top + rest
    return pages[:k], info


def gold_of(item: dict) -> list[dict]:
    return J.parse_source_of_truth(item.get("Source of truth")) or J.sources_from_answer(item.get("Reviewed answer"))


def ranks(gold: list[dict], ev: list[dict]) -> tuple[int | None, int | None]:
    doc_r = page_r = None
    for n, e in enumerate(ev, start=1):
        d, p = J._hits(gold, [e])
        if d and doc_r is None:
            doc_r = n
        if p and page_r is None:
            page_r = n
    return doc_r, page_r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    ap.add_argument("--no-translations", action="store_true")
    ap.add_argument("--no-adaptive", action="store_true")
    a = ap.parse_args()
    llm.CACHE_ONLY = a.no_adaptive  # the adaptive check may make (cached) 8B sufficiency calls
    rows = []
    for it in load_split("dev"):
        gold = gold_of(it)
        if not gold:
            continue
        ev, info = evidence_list(it["Question"], (it.get("Language") or "").lower() or None,
                                 translations=not a.no_translations, adaptive=not a.no_adaptive)
        d, p = ranks(gold, ev)
        rows.append({"id": it["ID"], "lang": it.get("Language"), "intent": info["intent"],
                     "n_translations": len(info["translations"]),
                     "sufficiency": info.get("sufficiency"),
                     "gold": "; ".join(f"{g['title']} p.{g['page']}" for g in gold), "doc_rank": d, "page_rank": p,
                     "top3": [f"{e['doc_title'][:40]} p.{e['page']}" for e in ev[:3]]})
    n = len(rows)
    summ = {f"page@{k}": sum(1 for r in rows if r["page_rank"] and r["page_rank"] <= k) for k in KS}
    summ |= {f"doc@{k}": sum(1 for r in rows if r["doc_rank"] and r["doc_rank"] <= k) for k in KS}
    print(f"| id | lang | intent | gold | doc rank | page rank | @5 | @10 | @20 |\n|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        pr = r["page_rank"]
        mk = lambda k: "✓" if pr and pr <= k else "✗"  # noqa: E731
        print(f"| {r['id']} | {r['lang']} | {r['intent']} | {r['gold'][:60]} | {r['doc_rank'] or '-'} | {pr or '-'} | "
              f"{mk(5)} | {mk(10)} | {mk(20)} |")
    print(f"\nn = {n}; " + ", ".join(f"{k} {v}/{n}" for k, v in summ.items()))
    out = settings.outputs_dir / f"recall_{a.tag or 'latest'}.json"
    out.write_text(json.dumps({"tag": a.tag, "n": n, "summary": summ, "rows": rows}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
