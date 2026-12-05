"""A/B of a pipeline flag on the DBQ set (eval/dbq.py, ~150 registry questions): right outcome, hallucination
(eval/levels.py `unsupported` + must-not-say + deterministic forbid), latency, and the adaptive-retrieval counters.

uv run python -m helix_ai.eval.ab_dbq [--workers 2]

Runs the full pipeline (ladder level L4) with HELIX_ADAPTIVE off and on; no judge; writes outputs/ab_dbq_adaptive.json
(scores only). Never touches data/ladder/rows.jsonl. The test split is never used.
"""
from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ThreadPoolExecutor

from ..config import settings
from ..engine import adaptive as AD
from . import dbq as DBQ
from . import levels as LV


def run(items: list[dict], on: bool, workers: int) -> dict:
    AD.ENABLED = on
    with ThreadPoolExecutor(workers) as ex:
        rows = list(ex.map(lambda it: LV._run_one("L4", "dbq", it, False), items))
    ts = [r["t_s"] for r in rows]
    tpl = [r["t_s"] for r in rows if r["template"]]
    return {"adaptive": on, "n": len(rows),
            "outcome_ok": sum(1 for r in rows if r["outcome_ok"]), "halluc": sum(1 for r in rows if r["halluc"]),
            "errors": sum(1 for r in rows if r["error"]), "templates": len(tpl),
            "p50_s": round(statistics.median(ts), 3), "p50_template_s": round(statistics.median(tpl), 3) if tpl else None,
            "bad_ids": sorted(r["id"] for r in rows if not r["outcome_ok"] or r["halluc"])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    items = DBQ.load()
    res = [run(items, False, a.workers), run(items, True, a.workers)]
    for r in res:
        print({k: v for k, v in r.items() if k != "bad_ids"}, "bad:", r["bad_ids"][:12])
    (settings.outputs_dir / "ab_dbq_adaptive.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
