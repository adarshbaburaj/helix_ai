"""Hidden-set batch runner (SPEC §8.4). This output is what SFS scores.

uv run python -m helix_ai.eval.batch --in final_questions.xlsx --out answers_helix_ai.xlsx [--workers 1]

Input: .xlsx / .csv / .jsonl with a column named like Question / Frage / Domanda (+ optional ID).
Output: xlsx with  ID | Question | Language | Answer | Sources | Confidence | Outcome | Response time (s)
plus <out>.jsonl with full traces. Predictions are never edited by hand.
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


def run_one(qid, q: str) -> dict:
    t0 = time.perf_counter()
    try:
        res = pipeline.ask(str(q))
        err = None
    except Exception as e:  # noqa: BLE001
        res, err = {"outcome": "error", "text": "", "answer": "", "citations": [], "confidence": "low"}, repr(e)
    t = time.perf_counter() - t0
    return {"ID": qid, "Question": q, "res": res, "t": t, "error": err}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=1,
                    help="parallel questions; response time is measured per question either way")
    a = ap.parse_args()
    qs = read_questions(Path(a.inp))
    print(f"{len(qs)} questions from {a.inp}")
    from ..index import search as _search
    _search.warmup()  # model loading must not count towards the first question's response time
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        results = list(ex.map(lambda r: run_one(r[0], r[1]), qs[["ID", "Question"]].itertuples(index=False)))
    rows = []
    for r in results:
        res = r["res"]
        rows.append({
            "ID": r["ID"], "Question": r["Question"], "Language": (res.get("lang") or "").upper(),
            "Answer": res.get("text") or res.get("answer") or "",
            "Sources": "; ".join(c.get("citation", "") for c in res.get("citations") or []),
            "Confidence": res.get("confidence_label") or res.get("confidence") or "",
            "Outcome": res.get("outcome"), "Response time (s)": round(r["t"], 2),
        })
        print(f"[{r['ID']}] {res.get('outcome')} {r['t']:.1f}s  {(res.get('answer') or '')[:90]!r}" + (f"  ERROR {r['error']}" if r["error"] else ""))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Answers")
        ws = xw.sheets["Answers"]
        for col, width in zip("ABCDEFGH", (10, 50, 9, 90, 60, 12, 12, 16)):
            ws.column_dimensions[col].width = width
    with out.with_suffix(".jsonl").open("w") as f:
        for r in results:
            f.write(json.dumps({"ID": r["ID"], "Question": r["Question"], "t": r["t"], "error": r["error"],
                                **r["res"]}, ensure_ascii=False, default=str) + "\n")
    ts = sorted(r["t"] for r in results)
    print(f"\nWrote {out} and {out.with_suffix('.jsonl')}. p50={ts[len(ts)//2]:.1f}s  max={ts[-1]:.1f}s")


if __name__ == "__main__":
    main()
