"""Concise-answer prompt A/B on identical evidence (speed fix 1, 5 Dec).

For every dev + DBQ question that L4 sends to the LLM on an open_question / compare / install route, the pipeline's own
facts and retrieved pages are captured once; then the 70B answers twice from exactly that evidence: old prompt (A) and
concise prompt (B), cache off, order alternated per question, no hard timeout (pure generation time). Both answers get
the same code checks (verifier violations, numbers / codes not in the evidence) and the same judge (v3), which is not
told which prompt wrote the answer.

  uv run python -m helix_ai.eval.concise_ab [--sets dev,dbq] [--limit N]

Writes data/benchmark_final/concise_ab.jsonl (answers, for human review; gitignored) and outputs/concise_ab.md (counts
and per-question changes, no answer text).
"""
from __future__ import annotations

import argparse
import json
import time

from .. import llm
from ..config import settings
from ..engine import answer as A
from ..engine import pipeline as P
from ..engine import verify as V
from ..engine.router import route
from . import judge as J
from . import levels as LV
from .benchmark_final import OUT_DIR, _q, items

OUT = OUT_DIR / "concise_ab.jsonl"


class _Captured(Exception):
    pass


def capture(question: str) -> tuple | None:
    """Run ask() up to the LLM call and return (lang, fb, pages, ro) — the evidence the LLM would get."""
    box = {}
    orig = P.generate_chain

    def grab(q, lang, fb, pages, first_model, trace, brief=None):
        box.update(lang=lang, fb=fb, pages=pages, brief=brief)
        raise _Captured()
    P.generate_chain = grab
    try:
        P.ask(question)
    except _Captured:
        pass
    finally:
        P.generate_chain = orig
    return box or None


def one(item: dict, k: int) -> dict | None:
    q = item["Question"]
    ro = route(q)
    if ro.intent not in A.BRIEF_INSTRUCTION:
        return None
    cap = capture(q)
    if not cap or not cap.get("brief"):
        return None  # answered by a template
    fb, pages, lang = cap["fb"], cap["pages"], cap["lang"]
    evidence = "\n".join([f["text"] for f in fb.items] + [p["text"] for p in pages])
    cits = [{"doc_id": p["doc_id"], "doc_title": p.get("doc_title"), "page": p["page"]} for p in pages[:4]]
    out = {"id": item["ID"], "route": ro.intent, "lang": lang}
    order = ["A", "B"] if k % 2 == 0 else ["B", "A"]
    for var in order:
        t0 = time.perf_counter()
        try:
            ans, res = A.generate(q, lang, fb.items, pages, fb.outcome, model=settings.llm_name,
                                  brief=ro.intent if var == "B" else None)
            err = None
        except llm.LLMError as e:
            ans, res, err = {"answer": "", "outcome": "error"}, None, repr(e)[:200]
        dt = time.perf_counter() - t0
        text = P.strip_evidence_ids(ans.get("answer") or "")
        v = P._verify(dict(ans), fb, pages, q, lang, ro) if not err else {"violations": ["error"]}
        jr = J.judge(item, {"answer": text, "text": text, "citations": cits}) if not err else {}
        out[var] = {"t_s": round(dt, 2), "out_tokens": (res.usage or {}).get("completion_tokens") if res else None,
                    "finish": res.finish_reason if res else None, "chars": len(text), "answer": text,
                    "outcome": ans.get("outcome"), "error": err, "violations": v["violations"],
                    "unsupported": LV.unsupported(text, q, evidence) if text else [],
                    "correctness": jr.get("correctness"), "must_have": f"{jr.get('must_have_hit')}/{jr.get('must_have_total')}",
                    "must_not": jr.get("must_not_violated"), "judge_notes": jr.get("notes")}
    return out


def report(rows: list[dict]) -> None:
    def tot(var, key):
        return sum((r[var].get(key) or 0) for r in rows)
    n = len(rows)
    L = ["# Concise-answer prompt: A (old) vs B (concise) on identical evidence", "",
         "Same captured facts and pages per question, 70B, cache off, order alternated, no timeout, max_tokens 900 for "
         "both. Same code checks and judge v3 (not told which prompt). Answers for human review: "
         "`data/benchmark_final/concise_ab.jsonl`.", "",
         "| | A old | B concise |", "|---|---|---|",
         f"| questions | {n} | {n} |",
         f"| generation time total s | {tot('A', 't_s'):.1f} | {tot('B', 't_s'):.1f} |",
         f"| generation time p50 / p95 s | {_q([r['A']['t_s'] for r in rows], .5)} / {_q([r['A']['t_s'] for r in rows], .95)} | "
         f"{_q([r['B']['t_s'] for r in rows], .5)} / {_q([r['B']['t_s'] for r in rows], .95)} |",
         f"| output tokens total | {tot('A', 'out_tokens')} | {tot('B', 'out_tokens')} |",
         f"| answer characters total | {tot('A', 'chars')} | {tot('B', 'chars')} |",
         f"| fully correct (judge 2) | {sum(r['A']['correctness'] == 2 for r in rows)} | {sum(r['B']['correctness'] == 2 for r in rows)} |",
         f"| must-not-say violated | {sum(bool(r['A']['must_not']) for r in rows)} | {sum(bool(r['B']['must_not']) for r in rows)} |",
         f"| unsupported numbers/codes (code) | {sum(bool(r['A']['unsupported']) for r in rows)} | {sum(bool(r['B']['unsupported']) for r in rows)} |",
         f"| verifier violations (would trigger a repair call) | {sum(bool(r['A']['violations']) for r in rows)} | "
         f"{sum(bool(r['B']['violations']) for r in rows)} |",
         f"| truncated (finish = length) | {sum(r['A']['finish'] == 'length' for r in rows)} | {sum(r['B']['finish'] == 'length' for r in rows)} |",
         "", "## Per question", "",
         "| id | route | s A → B | tokens A → B | correct A → B | must-have A → B | must-not A / B | unsupported A / B | violations A / B |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        a, b = r["A"], r["B"]
        L.append(f"| {r['id']} | {r['route']} | {a['t_s']} → {b['t_s']} | {a['out_tokens']} → {b['out_tokens']} | "
                 f"{a['correctness']} → {b['correctness']} | {a['must_have']} → {b['must_have']} | "
                 f"{'✗' if a['must_not'] else '✓'} / {'✗' if b['must_not'] else '✓'} | {len(a['unsupported'])} / {len(b['unsupported'])} | "
                 f"{len(a['violations'])} / {len(b['violations'])} |")
    worse = [r["id"] for r in rows if (r["B"]["correctness"] or 0) < (r["A"]["correctness"] or 0)
             or (r["B"]["unsupported"] and not r["A"]["unsupported"]) or (r["B"]["must_not"] and not r["A"]["must_not"])]
    L += ["", f"Changed for the worse under B (need human review): {', '.join(worse) or 'none'}"]
    (settings.outputs_dir / "concise_ab.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="dev,dbq")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--report-only", action="store_true")
    a = ap.parse_args()
    if not a.report_only:
        llm.READ_CACHE, llm.WRITE_CACHE = False, False
        LV.S.warmup()
        rows, k = [], 0
        for s in a.sets.split(","):
            for it in items(s)[: a.limit or None]:
                r = one(it, k)
                if r:
                    r["set"] = s
                    rows.append(r)
                    k += 1
                    print(f"{s} {it['ID']} {r['route']} A {r['A']['t_s']}s/{r['A']['out_tokens']}t c{r['A']['correctness']} | "
                          f"B {r['B']['t_s']}s/{r['B']['out_tokens']}t c{r['B']['correctness']}", flush=True)
        OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    report([json.loads(l) for l in OUT.open()])


if __name__ == "__main__":
    main()
