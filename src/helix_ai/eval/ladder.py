"""Build outputs/ladder.json for the dashboard's Evaluation tab.

uv run python -m helix_ai.eval.ladder

- versions: the dev-split ladder, one rung per judged prompt/config version in docs/prompt_changelog.json
  (subset runs and judge-less runs are skipped; the test split is never included)
- configs:  the routing / template ablation from the latest latency benchmark of each config (cache off)
"""
from __future__ import annotations

import json
from pathlib import Path

from ..config import settings

REPO = Path(__file__).resolve().parents[3]
KEYS = ("correctness_mean", "correct_2", "outcome_accuracy", "must_have_recall", "src_page_accuracy",
        "latency_p50_s", "latency_p95_s", "no_llm_share")


def build() -> dict:
    hist = json.loads((REPO / "docs" / "prompt_changelog.json").read_text())
    versions = []
    for e in hist:
        if e.get("split") != "dev" or not e.get("judge") or e.get("n", 0) < 20 or e.get("correctness_mean") is None:
            continue
        tag = (e.get("tag") or "").strip()
        versions.append({"run": e["run"], "label": tag.split(":")[0].split(" ")[0] or e["run"], "tag": tag,
                         **{k: e.get(k) for k in KEYS}})
    configs: dict[str, dict] = {}
    for p in sorted(settings.outputs_dir.glob("bench_routing_*.json")):
        b = json.loads(p.read_text())
        for r in b.get("results", []):
            configs[r["config"]] = {"run": b["run"], "splits": b.get("splits"), **r}  # later runs win
    order = ["fast_only", "main_only", "routed_no_templates", "routed"]
    cfg = [configs[c] for c in order if c in configs] + [v for k, v in configs.items() if k not in order]
    return {"versions": versions, "configs": cfg,
            "note": "dev n=20 and synthetic n=45: small samples, read differences of one question as noise"}


def main() -> None:
    out = settings.outputs_dir / "ladder.json"
    d = build()
    out.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    print(f"wrote {out}: {len(d['versions'])} dev versions, {len(d['configs'])} configs")


if __name__ == "__main__":
    main()
