"""Dev/test evaluation harness (SPEC §8).

uv run python -m helix_ai.eval.run_eval --split dev [--no-judge] [--ids FS-003,FS-009] [--tag note]

Never run --split test unless the human says "run test".
Writes outputs/eval_<run>.md (summary, no SFS text), outputs/answers_<run>.jsonl (gitignored),
and appends a line to docs/prompt_changelog.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config import REPO_ROOT, settings
from ..engine import pipeline
from . import judge as J
from . import synth as S

SPLITS = {
    "dev": ["SFS_training_set_10.jsonl", "SFS_extra_training_set_10.jsonl"],
    "train": ["SFS_training_set_10.jsonl"],
    "extra": ["SFS_extra_training_set_10.jsonl"],
    "test": ["SFS_test_set_5.jsonl"],
}


def load_split(split: str) -> list[dict]:
    if split == "synthetic":
        p = settings.data_dir / "synthetic.jsonl"
        return [json.loads(l) for l in p.open()] if p.exists() else []
    rows = []
    for f in SPLITS[split]:
        rows += [json.loads(l) for l in (settings.practice_dir / f).open() if l.strip()]
    return rows


def eval_one(item: dict, use_judge: bool) -> dict:
    t0 = time.perf_counter()
    try:
        bot = pipeline.ask(item["Question"])
    except Exception as e:  # noqa: BLE001
        bot = {"outcome": "error", "text": f"ERROR {e!r}", "citations": [], "timings": {}}
    wall = time.perf_counter() - t0
    row = {"id": item.get("ID"), "lang": item.get("Language"), "question": item["Question"],
           "expected_outcome": J.expected_outcome(item), "bot_outcome": bot.get("outcome"),
           "t_total": (bot.get("timings") or {}).get("t_total", wall),
           "claims_dropped": (bot.get("verify") or {}).get("claims_dropped", 0),
           "repairs": (bot.get("verify") or {}).get("repairs", 0),
           "route": (bot.get("route") or {}).get("intent"), "model": (bot.get("route") or {}).get("model"),
           "no_llm": not ((bot.get("trace") or {}).get("llm_calls")) and bot.get("outcome") != "error",
           "timeout": bool((bot.get("verify") or {}).get("timeout"))}
    if row["expected_outcome"]:
        row["outcome_ok"] = row["expected_outcome"] == row["bot_outcome"]
    row.update(J.source_checks(item, bot))
    det = S.det_checks(item, bot.get("text") or "")
    if det:  # synthetic items: literal must-have / must-not checks, independent of the judge
        row.update(det)
        row.update({"must_have_hit": det["det_hit"], "must_have_total": det["det_total"],
                    "must_not_violated": det["det_forbid_violated"]})
    if use_judge and bot.get("outcome") != "error":
        jr = J.judge(item, bot)
        row.update({k: v for k, v in jr.items() if k != "detail"})
        row["judge_detail"] = jr.get("detail")
        if "outcome_ok" not in row and "outcome_match_llm" in jr:
            row["outcome_ok"] = jr["outcome_match_llm"]
        if "correctness" in row:
            row["correct2"] = row["correctness"] == 2
        if det:  # literal checks win over the judge's reading for synthetic items
            row.update({"must_have_hit": det["det_hit"], "must_have_total": det["det_total"],
                        "must_not_violated": det["det_forbid_violated"]})
    row["bot"] = bot
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=[*SPLITS, "synthetic"])
    ap.add_argument("--ids", default="")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    items = load_split(a.split)
    if a.ids:
        want = set(a.ids.split(","))
        items = [i for i in items if i.get("ID") in want]
    run = dt.datetime.now().strftime("%Y%m%d_%H%M%S") + f"_{a.split}"
    from ..index import search as _search
    _search.warmup()  # load dense + reranker once before the workers start
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        rows = list(ex.map(lambda it: eval_one(it, not a.no_judge), items))
    summ = J.summarise(rows)

    out_dir = settings.outputs_dir
    out_dir.mkdir(exist_ok=True)
    with (out_dir / f"answers_{run}.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")

    def fmt(m):
        if isinstance(m, dict):
            return "n/a" if m["rate"] is None else f"{m['k']}/{m['n']} = {m['rate']:.0%} (95% CI {m['ci95'][0]:.0%}–{m['ci95'][1]:.0%})"
        return str(m)

    L = [f"# Eval {run}", "", f"split: **{a.split}**, n = {summ['n']}, judge: {'Apertus ' + settings.llm_name if not a.no_judge else 'off'}"
         + (f", tag: {a.tag}" if a.tag else ""), "",
         "| metric | value |", "|---|---|"]
    for k, v in summ.items():
        L.append(f"| {k} | {fmt(v)} |")
    L += ["", "n is tiny: treat every rate as indicative (Wilson 95 % intervals shown).", "",
          "| ID | lang | expected | bot | outcome ok | correctness | must-have | must-not | src doc | src page | t (s) | route |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['id']} | {r['lang']} | {r.get('expected_outcome') or '-'} | {r.get('bot_outcome')} | "
                 f"{'✓' if r.get('outcome_ok') else ('✗' if 'outcome_ok' in r else '-')} | {r.get('correctness', '-')} | "
                 f"{r.get('must_have_hit', '-')}/{r.get('must_have_total', '-')} | {'✗' if r.get('must_not_violated') else '✓'} | "
                 f"{'-' if not r.get('src_applicable') else ('✓' if r.get('src_doc_hit') else '✗')} | "
                 f"{'-' if not r.get('src_applicable') else ('✓' if r.get('src_page_hit') else '✗')} | "
                 f"{r['t_total']:.1f} | {r.get('route') or '-'} |")
    # judge notes can paraphrase document content: they stay in answers_<run>.jsonl (gitignored), not in this summary
    (out_dir / f"eval_{run}.md").write_text("\n".join(L) + "\n")
    (out_dir / f"eval_latest_{a.split}.json").write_text(json.dumps(
        {"run": run, "split": a.split, "summary": summ, "tag": a.tag,
         "rows": [{k: v for k, v in r.items() if k not in ("bot", "judge_detail", "question")} for r in rows]},
        indent=2, ensure_ascii=False, default=str))

    cl = REPO_ROOT / "docs" / "prompt_changelog.json"
    hist = json.loads(cl.read_text()) if cl.exists() else []
    hist.append({"run": run, "split": a.split, "tag": a.tag, "judge": not a.no_judge,
                 **{k: (v["rate"] if isinstance(v, dict) else v) for k, v in summ.items()}})
    cl.write_text(json.dumps(hist, indent=2, ensure_ascii=False) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
