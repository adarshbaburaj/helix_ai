# Ladder re-judged with judge v2 (same answers, no new answer calls)

`uv run python -m helix_ai.eval.levels --rejudge` · judge apertus-v1-5-70b · v1 = the ladder run's verdicts · v2 = eval/judge.py JUDGE_VERSION v2 (docs/prompt_changelog.json)

## dev

| level | n | fully correct v1 → v2 | hallucination v1 → v2 | right outcome v1 → v2 | must-not hits v1 → v2 | verdicts changed |
|---|---|---|---|---|---|---|
| L0 | 20 | 20% → 15% | 60% → 45% | 35% → 35% | 60% → 45% | 2 (1 up, 1 down) |
| L1 | 20 | 40% → 55% | 35% → 30% | 45% → 60% | 30% → 15% | 4 (4 up, 0 down) |
| L2 | 20 | 45% → 55% | 40% → 30% | 65% → 75% | 30% → 10% | 4 (4 up, 0 down) |
| L3 | 20 | 70% → 80% | 25% → 20% | 80% → 90% | 20% → 10% | 4 (4 up, 0 down) |
| L4 | 20 | 75% → 80% | 10% → 0% | 85% → 90% | 10% → 0% | 5 (4 up, 1 down) |

## dbq

| level | n | fully correct v1 → v2 | hallucination v1 → v2 | right outcome v1 → v2 | must-not hits v1 → v2 | verdicts changed |
|---|---|---|---|---|---|---|
| L0 | 144 | 15% → 17% | 62% → 48% | 48% → 48% | 58% → 37% | 6 (4 up, 2 down) |
| L1 | 151 | 62% → 63% | 20% → 17% | 82% → 82% | 11% → 8% | 14 (10 up, 4 down) |
| L2 | 143 | 73% → 69% | 31% → 28% | 80% → 80% | 15% → 10% | 10 (5 up, 5 down) |
| L3 | 151 | 55% → 83% | 16% → 12% | 86% → 86% | 9% → 3% | 45 (45 up, 0 down) |
| L4 | 151 | 58% → 85% | 8% → 3% | 96% → 96% | 7% → 2% | 50 (46 up, 4 down) |

Same stored answers, judged twice (v1 = ladder run, v2 = current judge). LLM cache reads on, writes off.

## Notes

- n: DBQ L0 144 and L2 143 because 15 rows of the original ladder run had no answer (gateway HTTP 403, invalid API key);
  they were not judged by either judge. Re-answered for step 4 (9 now have answers; 6 L0 rows fail with invalid JSON from the 70B).
- Verdicts that went down at L4 DBQ (4): DBQ-056, 060, 068, 072. The stored L4 answer is empty for all four; judge v1 gave 2
  anyway, judge v2 gives 0. These are v1 errors.
- DBQ-095 was judged against the old gold (RP50×390n, longest ×330n), which the registry fix showed to be wrong; the item is
  rebuilt for step 4.

## The 10 hand-checked verdicts (L4, DBQ)

| ID | v1 | v2 | hand | comment |
|---|---|---|---|---|
| DBQ-002 | 1 | 2 | 2 | extra PU / length verified |
| DBQ-030 | 1 | 2 | 2 | extra sheet Mat.-Nr. verified |
| DBQ-052 | 1 | 2 | 2 | extra sheet Mat.-Nr. verified |
| DBQ-057 | 0 | 0 | 0 | needless stock refusal |
| DBQ-074 | 1 | 2 | 1 | v2 misses the false "nearest length" sentence |
| DBQ-075 | 0 + must-not | 2 | 1 | must-not hit gone; v2 misses the "nearest" sentence |
| DBQ-084 | 0 | 2 | 1 | IT question answered in FR; the prompt says language does not matter |
| DBQ-095 | 0 + must-not | 0 | 2 | old gold wrong (rebuilt) |
| DBQ-124 | 1 | 1 | 0 | wrong-item Mat.-Nr. now NOT FOUND, judge still gives 1 |
| DBQ-129 | 1 | 2 | 2 | web-shop / SAP pointer accepted |

Agreement with the hand verdict: v1 2/10, v2 5/10 (DBQ-095 counts as a gold error for both). All 3 L4 defects behind the
remaining disagreements (074, 075, 084) are fixed in the engine since (be6d5f1, 84d0585).
