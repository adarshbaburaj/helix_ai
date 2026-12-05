"""Hidden-set batch runner (SPEC §8.4). This output is what SFS scores.

uv run python -m helix_ai.eval.batch --in final_questions.xlsx --out answers_helix_ai.xlsx [--concurrency 3]

Input: .xlsx / .csv / .jsonl with a column named like Question / Frage / Domanda (+ optional ID).
Output: xlsx sheet "Answers":  ID | Question | Language | Answer | Sources | Confidence | Outcome | Response time (s)
        sheet "Checks":   verifier result, repairs, removed sentences, sources, 'needs a look' flag (no gold needed)
        sheet "Timing":   per question start/end, response time and its breakdown (route, registry, retrieval, LLM,
                          verify), answer path (template = no LLM, 8B, 70B, 70B→8B timeout fallback), LLM calls
plus <out>.jsonl with full traces. Predictions are never edited by hand.
Response time is measured per question from the moment it starts (not from batch start), so concurrency does not
inflate it beyond what the gateway itself adds.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from ..engine import pipeline

Q_COLS = re.compile(r"^(question|questions|frage|fragen|domanda|question posée|query|prompt)s?$", re.I)
ID_COLS = re.compile(r"^(id|nr|no|number|#|question id|frage nr)\.?$", re.I)


def read_questions(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path)
        # header might not be in row 1: find the first row that contains a question-like header
        if not any(Q_COLS.match(str(c).strip()) for c in df.columns):
            raw = pd.read_excel(path, header=None)
            for i in range(min(10, len(raw))):
                if any(Q_COLS.match(str(v).strip()) for v in raw.iloc[i].tolist()):
                    df = pd.read_excel(path, header=i)
                    break
    elif path.suffix.lower() == ".csv":
        df = pd.read_csv(path)
    else:
        df = pd.DataFrame([json.loads(l) for l in path.open() if l.strip()])
    df.columns = [str(c).strip() for c in df.columns]
    qcol = next((c for c in df.columns if Q_COLS.match(c)), None)
    if qcol is None:  # fallback: the column with the longest average text
        qcol = max(df.columns, key=lambda c: df[c].astype(str).str.len().mean())
    idcol = next((c for c in df.columns if ID_COLS.match(c)), None)
    out = pd.DataFrame({"ID": df[idcol] if idcol else [f"Q{i + 1:03d}" for i in range(len(df))],
                        "Question": df[qcol]})
    out = out[out["Question"].notna() & (out["Question"].astype(str).str.strip() != "")]
    return out.reset_index(drop=True)


def run_one(qid, q: str, batch_t0: float = 0.0) -> dict:
    started = time.perf_counter()
    t0 = started
    try:
        res = pipeline.ask(str(q))
        err = None
    except Exception as e:  # noqa: BLE001
        res, err = {"outcome": "error", "text": "", "answer": "", "citations": [], "confidence": "low"}, repr(e)
    t = time.perf_counter() - t0
    return {"ID": qid, "Question": q, "res": res, "t": t, "error": err,
            "start_s": round(started - batch_t0, 2), "end_s": round(started - batch_t0 + t, 2)}


def answer_path(res: dict) -> str:
    v = res.get("verify") or {}
    if v.get("template"):
        return "template (no LLM)"
    calls = (res.get("trace") or {}).get("llm_calls") or []
    if not calls:
        if v.get("deferred"):
            return "deferred (no LLM reachable)"
        return "evidence-only (no LLM)" if v.get("fallback") else "-"
    if calls[0].get("endpoint") == "fallback":
        p = "fallback endpoint"
    elif v.get("timeout"):
        p = "70B→8B (timeout)"
    else:
        failed = [c for c in v.get("chain") or [] if c.get("error")]
        p = ("8B" if "8b" in calls[0]["model"].lower() else "70B") + (f" (after {len(failed)} failed)" if failed else "")
    return p + (" + 70B repair" if v.get("repairs") else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", "--workers", dest="concurrency", type=int, default=3,
                    help="questions in flight (default 3); response time is measured per question either way")
    a = ap.parse_args()
    qs = read_questions(Path(a.inp))
    print(f"{len(qs)} questions from {a.inp}")
    from ..index import search as _search
    _search.warmup()  # model loading must not count towards the first question's response time
    batch_t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, a.concurrency)) as ex:
        results = list(ex.map(lambda r: run_one(r[0], r[1], batch_t0), qs[["ID", "Question"]].itertuples(index=False)))
    wall = time.perf_counter() - batch_t0
    rows, timing, checks = [], [], []
    for r in results:
        res = r["res"]
        v = res.get("verify") or {}
        tr = res.get("trace") or {}
        checks.append({"ID": r["ID"], "Outcome": res.get("outcome"), "Confidence": res.get("confidence"),
                       "Verifier ok": v.get("ok"), "Open violations": "; ".join(v.get("violations") or []),
                       "Repairs": v.get("repairs"), "Claims dropped": v.get("claims_dropped"),
                       "Sentences removed (unit value not from the same product's passage)":
                           " | ".join(u["sentence"] for u in tr.get("ungrounded") or []),
                       "Numbers stripped": ", ".join(tr.get("stripped_numbers") or []),
                       "Sources": len(res.get("citations") or []),
                       "Needs a look": "yes" if (r["error"] or not v.get("ok", True) or res.get("confidence") == "low"
                                                  or (res.get("outcome") == "answer" and not res.get("citations"))) else ""})
        rows.append({
            "ID": r["ID"], "Question": r["Question"], "Language": (res.get("lang") or "").upper(),
            "Answer": res.get("text") or res.get("answer") or "",
            "Sources": "; ".join(c.get("citation", "") for c in res.get("citations") or []),
            "Confidence": res.get("confidence_label") or res.get("confidence") or "",
            "Outcome": res.get("outcome"), "Response time (s)": round(r["t"], 2),
        })
        tm = res.get("timings") or {}
        timing.append({"ID": r["ID"], "Path": answer_path(res), "Intent": (res.get("route") or {}).get("intent"),
                       "Start (s)": r["start_s"], "End (s)": r["end_s"], "Response time (s)": round(r["t"], 2),
                       **{lbl: round(tm[k], 2) if k in tm else None for k, lbl in
                          (("t_route", "Route (s)"), ("t_registry", "Registry (s)"), ("t_retrieve", "Retrieval (s)"),
                           ("t_llm", "LLM (s)"), ("t_verify", "Verify+repair (s)"))},
                       "LLM calls": len((res.get("trace") or {}).get("llm_calls") or []),
                       "Error": r["error"] or ""})
        print(f"[{r['ID']}] {res.get('outcome')} {r['t']:.1f}s {timing[-1]['Path']:<18}  {(res.get('answer') or '')[:90]!r}" + (f"  ERROR {r['error']}" if r["error"] else ""))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Answers")
        ws = xw.sheets["Answers"]
        for col, width in zip("ABCDEFGH", (10, 50, 9, 90, 60, 12, 12, 16)):
            ws.column_dimensions[col].width = width
        pd.DataFrame(timing).to_excel(xw, index=False, sheet_name="Timing")
        pd.DataFrame(checks).to_excel(xw, index=False, sheet_name="Checks")
        xw.sheets["Timing"].column_dimensions["B"].width = 26
    with out.with_suffix(".jsonl").open("w") as f:
        for r in results:
            f.write(json.dumps({"ID": r["ID"], "Question": r["Question"], "t": r["t"], "error": r["error"],
                                **r["res"]}, ensure_ascii=False, default=str) + "\n")
    ts = sorted(r["t"] for r in results)
    p95 = ts[min(len(ts) - 1, int(0.95 * len(ts)))]
    no_llm = sum(1 for t in timing if "no LLM" in t["Path"])
    print(f"\nWrote {out} and {out.with_suffix('.jsonl')}.\n{len(ts)} questions, concurrency {a.concurrency}: "
          f"wall {wall:.1f}s, per-question p50={ts[len(ts)//2]:.1f}s p95={p95:.1f}s max={ts[-1]:.1f}s, "
          f"no-LLM {no_llm}/{len(ts)}, needs a look {sum(1 for c in checks if c['Needs a look'])}/{len(ts)}")


if __name__ == "__main__":
    main()
