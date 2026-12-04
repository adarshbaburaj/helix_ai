"""Routing benchmark (SPEC §8.5): "evidence-first routing" vs single-model configs.

uv run python -m helix_ai.eval.bench_routing [--splits dev,synthetic] [--configs routed,main_only,fast_only] [--judge]

Each config runs the same questions with the LLM cache read disabled (real latency). Writes
outputs/bench_routing_<run>.md (+ .json + .svg Pareto plot: score vs p50 latency). No SFS text in the outputs.
Score = outcome accuracy (and mean correctness when --judge). Thinking mode is not benchmarked: the gateway
has to expose it first (smoke_gateway.py), and tool calling is not supported in thinking mode anyway.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor

from .. import llm
from ..config import settings
from ..engine import pipeline
from ..index import search as S
from . import judge as J
from .run_eval import eval_one, load_split

CONFIGS = ["routed", "routed_no_templates", "main_only", "fast_only"]


def run_config(cfg: str, items: list[dict], use_judge: bool, workers: int) -> dict:
    pipeline.TEMPLATES = cfg == "routed"  # deterministic template answers only in the full routed config
    pipeline.ROUTING = "routed" if cfg.startswith("routed") else cfg
    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(lambda it: eval_one(it, use_judge), items))
    s = J.summarise(rows)
    llm_t = sorted((r["bot"].get("timings") or {}).get("t_llm", 0.0) for r in rows)
    return {"config": cfg, "n": s["n"], "outcome_accuracy": s["outcome_accuracy"]["rate"],
            "outcome_ci95": s["outcome_accuracy"]["ci95"], "correctness_mean": s["correctness_mean"],
            "must_have_recall": s["must_have_recall"], "must_not_violations": s["must_not_violations"],
            "latency_p50_s": s["latency_p50_s"], "latency_p95_s": s["latency_p95_s"],
            "llm_p50_s": round(llm_t[len(llm_t) // 2], 2) if llm_t else None,
            "errors": sum(1 for r in rows if r.get("bot_outcome") == "error"),
            "no_llm_share": s["no_llm_share"], "timeouts_70b": s["llm_timeouts_70b"]}


def pareto_svg(res: list[dict], key: str) -> str:
    W, H, P = 520, 320, 50
    xs = [r["latency_p50_s"] or 0 for r in res]
    ys = [r[key] or 0 for r in res]
    xmax = max(xs + [1]) * 1.15
    lo = 0.0 if key == "outcome_accuracy" else 0.0
    hi = 1.0 if key == "outcome_accuracy" else 2.0
    X = lambda x: P + (W - 2 * P) * x / xmax  # noqa: E731
    Y = lambda y: H - P - (H - 2 * P) * (y - lo) / (hi - lo)  # noqa: E731
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif" font-size="12">',
           f'<line x1="{P}" y1="{H-P}" x2="{W-P}" y2="{H-P}" stroke="#444"/><line x1="{P}" y1="{P}" x2="{P}" y2="{H-P}" stroke="#444"/>',
           f'<text x="{W/2}" y="{H-12}" text-anchor="middle">p50 latency (s)</text>',
           f'<text x="14" y="{H/2}" transform="rotate(-90 14 {H/2})" text-anchor="middle">{key.replace("_", " ")}</text>']
    for t in range(0, 5):
        v = xmax * t / 4
        out.append(f'<text x="{X(v)}" y="{H-P+16}" text-anchor="middle" fill="#666">{v:.1f}</text>')
        w = lo + (hi - lo) * t / 4
        out.append(f'<text x="{P-6}" y="{Y(w)+4}" text-anchor="end" fill="#666">{w:.2g}</text>')
    for r, x, y in zip(res, xs, ys):
        c = "#d97706" if r["config"] == "routed" else "#52525b"
        out.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="6" fill="{c}"/>'
                   f'<text x="{X(x)+9:.1f}" y="{Y(y)-8:.1f}">{r["config"]}</text>')
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", default="dev,synthetic")
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--judge", action="store_true", help="also score correctness with the Apertus judge (slower)")
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    if "test" in a.splits.split(","):
        raise SystemExit("the test split is not used for benchmarking")
    items = [it for sp in a.splits.split(",") for it in load_split(sp)]
    S.warmup()
    llm.READ_CACHE = llm.WRITE_CACHE = False  # real latency; never overwrite the eval cache
    res = [run_config(c, items, a.judge, a.workers) for c in a.configs.split(",")]
    llm.READ_CACHE = llm.WRITE_CACHE = True

    run = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    key = "correctness_mean" if a.judge else "outcome_accuracy"
    out = settings.outputs_dir
    out.mkdir(exist_ok=True)
    (out / f"bench_routing_{run}.json").write_text(json.dumps({"run": run, "splits": a.splits, "results": res}, indent=2))
    (out / f"bench_routing_{run}.svg").write_text(pareto_svg(res, key))
    L = [f"# Routing benchmark {run}", "", f"splits: {a.splits}, n = {len(items)}, LLM cache reads off, "
         f"models: main {settings.llm_name}, fast {settings.llm_fast_name}", "",
         "| config | outcome acc. (95% CI) | correctness | must-have | must-not | p50 s | p95 s | LLM p50 s | no-LLM share | 70B timeouts | errors |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        acc = "n/a" if r["outcome_accuracy"] is None else f"{r['outcome_accuracy']:.0%} ({r['outcome_ci95'][0]:.0%}–{r['outcome_ci95'][1]:.0%})"
        L.append(f"| {r['config']} | {acc} | {r['correctness_mean'] if r['correctness_mean'] is not None else '-'} | "
                 f"{r['must_have_recall']} | {r['must_not_violations']} | {r['latency_p50_s']} | {r['latency_p95_s']} | "
                 f"{r['llm_p50_s']} | {r['no_llm_share']:.0%} | {r['timeouts_70b']} | {r['errors']} |")
    L += ["", f"![pareto](bench_routing_{run}.svg)"]
    (out / f"bench_routing_{run}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
