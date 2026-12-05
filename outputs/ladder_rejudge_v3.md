# Ladder re-judged with judge v3 (same answers, no new answer calls)

`uv run python -m helix_ai.eval.levels --rejudge` · judge apertus-v1-5-70b · prev = stored verdict (none, v2) · new = eval/judge.py JUDGE_VERSION v3 (docs/prompt_changelog.json)

## dev

| level | n | hallucination prev → v3 | right outcome prev → v3 | fully correct prev → v3 | must-not hits prev → v3 | verdicts changed |
|---|---|---|---|---|---|---|
| L0 | 20 | 45% → 45% | 35% → 35% | 15% → 15% | 45% → 45% | 0 (0 up, 0 down) |
| L1 | 20 | 30% → 30% | 60% → 60% | 55% → 55% | 15% → 15% | 0 (0 up, 0 down) |
| L2 | 20 | 30% → 30% | 75% → 75% | 55% → 55% | 10% → 10% | 0 (0 up, 0 down) |
| L3 | 20 | 20% → 20% | 100% → 90% | – → 75% | – → 10% | 0 (0 up, 0 down) |
| L4 | 20 | – → 0% | – → 95% | – → 80% | – → 0% | 0 (0 up, 0 down) |

## dbq

| level | n | hallucination prev → v3 | right outcome prev → v3 | fully correct prev → v3 | must-not hits prev → v3 | verdicts changed |
|---|---|---|---|---|---|---|
| L0 | 145 | 48% → 48% | 48% → 48% | 17% → 17% | 37% → 37% | 0 (0 up, 0 down) |
| L1 | 151 | 17% → 17% | 82% → 82% | 63% → 59% | 8% → 8% | 6 (0 up, 6 down) |
| L2 | 151 | 30% → 30% | 81% → 81% | 66% → 62% | 10% → 10% | 6 (0 up, 6 down) |
| L3 | 151 | 26% → 9% | 84% → 96% | – → 84% | – → 3% | 0 (0 up, 0 down) |
| L4 | 151 | 0% → 3% | 100% → 99% | – → 87% | – → 2% | 0 (0 up, 0 down) |

Same stored answers, judged twice (prev = the verdict stored with the row: none, v2; new = judge v3). Rows answered without a judge have no prev verdict. LLM cache reads on, writes off.

## Notes

- L3 and L4 were answered again on f584cf8 (after the engine fixes) and judged with v3 directly. Their "prev" column
  compares with the unjudged new row, not with an earlier verdict: read only the v3 values for L3 and L4.
- The language rule changed 12 stored verdicts on L1 and L2 (6 each, DBQ, English answers to French or Italian
  questions). On the earlier L4 answers it capped DBQ-099 and DBQ-115; the engine now answers those in Italian.
- DBQ L0 n = 145: 6 L0 answers are invalid JSON from the 70B (no verdict; counted as wrong outcome in ladder_levels).
