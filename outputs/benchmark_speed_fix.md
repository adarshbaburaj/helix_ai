# Speed fixes: L4 before vs after

Before: L4 rows of the final benchmark run (`data/benchmark_final/answers.jsonl`). After: L4 re-run on 3f2ca93+dirty dense=7194 sections=608 (`data/benchmark_final/speed_l4.jsonl`). Both cache off, concurrency 1, same gateway; the gateway's own speed varies over the day, so compare totals and LLM share first, single times second.

Fixes measured: (2) ask-backs (clarify) from a 4-language template (1a31b7f); (3) range lookups ('which lengths does X come in') and item lookups whose name contains a membrane (FI-P-6,8-TPO) use the lookup template (a27ed02).

**Open-question rows: rejected variant.** This run also had a concise-answer prompt with max_tokens 600 on open questions. It made them slower (output tokens up: dev 2,804 → 4,046, DBQ 6,433 → 8,348, consistent with JSON cut off at 600 tokens and retried), and the same prompt without the cap lost quality on identical evidence (`outputs/concise_ab.md`: fully correct 14 → 10 of 20, must-not 3 → 5). It is not in the engine; ignore those rows. Adopted: the template rows (lookup, clarify).

## dev

| route | n | LLM before → after | p50 s before → after | total s before → after | output tokens before → after | same answer |
|---|---|---|---|---|---|---|
| open_question | 5 | 5 → 5 | 16.69 → 15.71 | 84.3 → 105.5 | 2804 → 4046 | 1/5 |
| compare | 3 | 3 → 3 | 18.08 → 18.8 | 55.0 → 53.6 | 1851 → 1791 | 2/3 |
| install | 1 | 1 → 1 | 8.99 → 7.99 | 9.0 → 8.0 | 1127 → 1127 | 1/1 |
| predrill | 1 | 1 → 1 | 7.42 → 7.05 | 7.4 → 7.0 | 1155 → 1155 | 1/1 |
| clarify | 1 | 1 → 0 | 7.01 → 0.0 | 7.0 → 0.0 | 1162 → 0 | 0/1 |
| select | 1 | 0 → 0 | 0.09 → 0.07 | 0.1 → 0.1 | 0 → 0 | 1/1 |
| lookup_matno | 1 | 0 → 0 | 0.05 → 0.02 | 0.1 → 0.0 | 0 → 0 | 1/1 |
| lookup | 1 | 0 → 0 | 0.03 → 0.15 | 0.0 → 0.1 | 0 → 0 | 1/1 |
| not_intended | 1 | 0 → 0 | 0.03 → 0.02 | 0.0 → 0.0 | 0 → 0 | 1/1 |
| policy:price | 2 | 0 → 0 | 0.02 → 0.01 | 0.0 → 0.0 | 0 → 0 | 2/2 |
| out_of_scope | 1 | 0 → 0 | 0.02 → 0.01 | 0.0 → 0.0 | 0 → 0 | 1/1 |
| by_substrate | 1 | 0 → 0 | 0.01 → 0.01 | 0.0 → 0.0 | 0 → 0 | 1/1 |
| policy:design | 1 | 0 → 0 | 0.0 → 0.0 | 0.0 → 0.0 | 0 → 0 | 1/1 |
| **all** | 20 | 11 → 10 | 7.42 → 7.05 | 163.0 → 174.4 | | |

p95 s: 24.47 → 34.87

## dbq

| route | n | LLM before → after | p50 s before → after | total s before → after | output tokens before → after | same answer |
|---|---|---|---|---|---|---|
| open_question | 11 | 11 → 11 | 17.83 → 23.34 | 208.4 → 256.1 | 6433 → 8348 | 0/11 |
| lookup | 72 | 8 → 0 | 0.02 → 0.02 | 152.2 → 1.2 | 7992 → 0 | 62/72 |
| clarify | 7 | 7 → 0 | 6.13 → 0.0 | 39.4 → 0.0 | 6487 → 0 | 0/7 |
| not_intended | 20 | 0 → 0 | 0.03 → 0.02 | 0.5 → 0.4 | 0 → 0 | 20/20 |
| false_premise | 23 | 0 → 0 | 0.02 → 0.02 | 0.4 → 0.4 | 0 → 0 | 23/23 |
| policy:ean | 12 | 0 → 0 | 0.01 → 0.01 | 0.2 → 0.1 | 0 → 0 | 12/12 |
| policy:price | 6 | 0 → 0 | 0.01 → 0.01 | 0.1 → 0.1 | 0 → 0 | 6/6 |
| **all** | 151 | 26 → 11 | 0.02 → 0.02 | 401.2 → 258.3 | | |

p95 s: 18.18 → 16.5

