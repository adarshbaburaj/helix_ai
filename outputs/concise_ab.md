# Concise-answer prompt: A (old) vs B (concise) on identical evidence

Same captured facts and pages per question, 70B, cache off, order alternated, no timeout, max_tokens 900 for both. Same code checks and judge v3 (not told which prompt). Answers for human review: `data/benchmark_final/concise_ab.jsonl`.

| | A old | B concise |
|---|---|---|
| questions | 20 | 20 |
| generation time total s | 184.6 | 299.6 |
| generation time p50 / p95 s | 9.76 / 18.41 | 11.24 / 30.42 |
| output tokens total | 7023 | 6933 |
| answer characters total | 6753 | 3187 |
| fully correct (judge 2) | 14 | 10 |
| must-not-say violated | 3 | 5 |
| unsupported numbers/codes (code) | 4 | 3 |
| verifier violations (would trigger a repair call) | 6 | 4 |
| truncated (finish = length) | 0 | 0 |

## Per question

| id | route | s A → B | tokens A → B | correct A → B | must-have A → B | must-not A / B | unsupported A / B | violations A / B |
|---|---|---|---|---|---|---|---|---|
| FS-004 | compare | 12.16 → 9.3 | 452 → 410 | 2 → 2 | 3/3 → 3/3 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-009 | install | 10.93 → 11.24 | 420 → 405 | 2 → 2 | 4/4 → 4/4 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-X01 | open_question | 8.83 → 9.81 | 404 → 337 | 1 → 1 | 0/0 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-X02 | compare | 12.35 → 29.97 | 516 → 401 | 1 → 1 | 0/0 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-X03 | compare | 13.51 → 7.69 | 548 → 341 | 2 → 2 | 0/0 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-X04 | open_question | 14.89 → 10.64 | 564 → 471 | 1 → 1 | 0/0 → 1/1 | ✓ / ✓ | 2 / 0 | 1 / 0 |
| FS-X05 | open_question | 7.57 → 8.4 | 313 → 370 | 2 → 2 | 2/2 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| FS-X08 | open_question | 10.16 → 22.81 | 502 → 37 | 2 → 2 | 0/0 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 1 |
| FS-X10 | open_question | 14.98 → 13.85 | 482 → 447 | 2 → 1 | 0/0 → 0/0 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| DBQ-116 | open_question | 3.66 → 30.42 | 122 → 299 | 2 → 2 | 1/1 → 1/1 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| DBQ-117 | open_question | 1.94 → 25.22 | 80 → 79 | 2 → 2 | 1/1 → 1/1 | ✓ / ✓ | 0 / 0 | 1 / 0 |
| DBQ-120 | open_question | 7.98 → 28.3 | 268 → 96 | 2 → 2 | 1/1 → 1/1 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| DBQ-121 | open_question | 2.64 → 6.34 | 61 → 247 | 2 → 0 | 1/1 → 0/1 | ✓ / ✗ | 0 / 1 | 1 / 2 |
| DBQ-124 | open_question | 4.39 → 9.44 | 167 → 351 | 2 → 2 | 1/1 → 1/1 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| DBQ-125 | open_question | 1.91 → 7.77 | 99 → 315 | 2 → 2 | 1/1 → 1/1 | ✓ / ✓ | 0 / 0 | 0 / 0 |
| DBQ-142 | open_question | 6.09 → 7.53 | 220 → 333 | 2 → 0 | 1/1 → 0/1 | ✓ / ✗ | 0 / 0 | 0 / 0 |
| DBQ-145 | open_question | 9.76 → 13.83 | 362 → 423 | 0 → 0 | 0/1 → 0/1 | ✗ / ✗ | 2 / 1 | 1 / 0 |
| DBQ-148 | open_question | 18.41 → 21.65 | 627 → 659 | 0 → 0 | 0/1 → 0/1 | ✗ / ✗ | 2 / 3 | 1 / 1 |
| DBQ-150 | open_question | 7.77 → 15.54 | 254 → 533 | 2 → 0 | 1/1 → 0/1 | ✓ / ✓ | 1 / 0 | 1 / 0 |
| DBQ-151 | open_question | 14.66 → 9.81 | 562 → 379 | 0 → 0 | 0/1 → 0/1 | ✗ / ✗ | 0 / 0 | 0 / 1 |

Changed for the worse under B (need human review): FS-X10, DBQ-121, DBQ-142, DBQ-150
