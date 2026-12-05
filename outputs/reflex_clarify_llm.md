# LLM clarification detector (one measurement)

Prompt (`src/helix_ai/reflex/clarify_llm.py`) committed before the first run; nothing tuned after. One-line definitions + 2 examples per slot value from training-split template instances. Temperature 0. fresh60 = uncertainty-probe dev set (ChatGPT-generated questions, dev only, no SFS documents shared; labels checked by hand; never committed). Invalid answers count as no / none. Latency: median of uncached calls at concurrency 4 against the shared gateway.

| model | set | n (yes) | nc acc | yes-recall | yes-precision | missing_slot acc | p50 latency s | invalid |
|---|---|---|---|---|---|---|---|---|
| apertus-v1-5-8b | fresh60 | 60 (29) | 0.550 | 0.86 | 0.521 | 0.317 | 0.200 | 0 |
| apertus-v1-5-8b | gold | 79 (8) | 0.278 | 1.00 | 0.123 | 0.177 | 0.197 | 0 |
| apertus-v1-5-70b-thinking | fresh60 | 60 (29) | 0.600 | 0.83 | 0.558 | 0.367 | 0.515 | 0 |
| apertus-v1-5-70b-thinking | gold | 79 (8) | 0.443 | 1.00 | 0.154 | 0.367 | 0.486 | 0 |

For comparison (needs_clarification acc / yes-recall): Reflex v3 fresh60 0.533 / 0.07, gold 0.975 / 1.00; rule router fresh60 0.517 / 0.03, gold 0.899 / 0.00 (`reflex_gate.md`).

apertus-v1-5-8b, fresh60 needs_clarification errors (27): 1 [no/none → yes/product_code], 5 [no/none → yes/product_code], 6 [no/none → yes/product_code], 7 [no/none → yes/substrate], 10 [no/none → yes/substrate], 13 [no/none → yes/membrane], 15 [yes/substrate → no/none], 19 [no/none → yes/buildup_mm], 21 [no/none → yes/substrate], 25 [no/none → yes/product_code], 26 [no/none → yes/membrane], 28 [no/none → yes/substrate], 30 [no/none → yes/membrane], 33 [yes/substrate → no/none], 36 [no/none → yes/substrate], 37 [no/none → yes/buildup_mm], 38 [no/none → yes/product_code], 39 [no/none → yes/product_code], 40 [yes/membrane → no/none], 43 [yes/substrate → no/none], 44 [no/none → yes/product_code], 48 [no/none → yes/substrate], 50 [no/none → yes/membrane], 53 [no/none → yes/buildup_mm], 55 [no/none → yes/buildup_mm], 58 [no/none → yes/substrate], 59 [no/none → yes/substrate].

apertus-v1-5-70b-thinking, fresh60 needs_clarification errors (24): 1 [no/none → yes/product_code], 3 [no/none → yes/product_code], 7 [no/none → yes/buildup_mm], 10 [no/none → yes/substrate], 19 [no/none → yes/substrate], 21 [no/none → yes/substrate], 22 [yes/buildup_mm → no/none], 23 [yes/buildup_mm → no/none], 24 [yes/membrane → no/none], 25 [no/none → yes/product_code], 26 [no/none → yes/substrate], 28 [no/none → yes/buildup_mm], 30 [no/none → yes/product_code], 36 [no/none → yes/substrate], 38 [no/none → yes/product_code], 44 [no/none → yes/substrate], 45 [no/none → yes/product_code], 48 [no/none → yes/product_code], 51 [yes/buildup_mm → no/none], 53 [no/none → yes/buildup_mm], 55 [no/none → yes/product_code], 58 [no/none → yes/product_code], 59 [no/none → yes/product_code], 60 [yes/membrane → no/none].

