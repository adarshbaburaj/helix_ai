# Final benchmark: timing log (why each question took its time)

From `data/benchmark_final/answers.jsonl` (fresh run: cache off, concurrency 1, interleaved). gateway = sum of the logged Apertus call latencies for that question; local = the rest (retrieval, rerank, embedding, templates, Python). Full per-call log: `data/benchmark_final/timing_log.json` and `gateway_calls.jsonl`.

## Where the time goes

| system | questions | total s | gateway share | local share |
|---|---|---|---|---|
| L0 · 70B alone, no documents | 171 | 708.0 | 100% | 0% |
| Standard RAG (LlamaIndex defaults) | 171 | 506.4 | 56% | 44% |
| L4 · helix full pipeline (now) | 171 | 564.1 | 83% | 17% |

## L4 by route (where to gain speed)

Routes sorted by total time spent. A route with a high LLM share and many questions is the next candidate for a template or a smaller model.

| route (intent) | questions | answered with LLM | p50 s | max s | total s |
|---|---|---|---|---|---|
| open_question | 16 | 100% | 17.83 | 40.43 | 292.6 |
| lookup | 73 | 11% | 0.02 | 43.27 | 152.2 |
| compare | 3 | 100% | 18.08 | 19.82 | 55.0 |
| clarify | 8 | 100% | 6.19 | 7.01 | 46.4 |
| install | 1 | 100% | 8.99 | 8.99 | 9.0 |
| predrill | 1 | 100% | 7.42 | 7.42 | 7.4 |
| not_intended | 21 | 0% | 0.03 | 0.05 | 0.6 |
| false_premise | 23 | 0% | 0.02 | 0.04 | 0.4 |
| policy:ean | 12 | 0% | 0.01 | 0.02 | 0.2 |
| policy:price | 8 | 0% | 0.01 | 0.02 | 0.1 |
| lookup_matno | 1 | 0% | 0.05 | 0.05 | 0.1 |
| select | 1 | 0% | 0.09 | 0.09 | 0.1 |
| policy:design | 1 | 0% | 0.0 | 0.0 | 0.0 |
| out_of_scope | 1 | 0% | 0.02 | 0.02 | 0.0 |
| by_substrate | 1 | 0% | 0.01 | 0.01 | 0.0 |

## Slowest 12: L0 · 70B alone, no documents

| set | id | s | route | why |
|---|---|---|---|---|
| dbq | DBQ-020 | 42.499 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{\\; 3 LLM calls (70b 42.49 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-016 | 42.304 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{\\; 3 LLM calls (70b 42.29 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-008 | 40.646 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{\\; 3 LLM calls (70b 40.64 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-019 | 39.476 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{"t; 3 LLM calls (70b 39.47 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-004 | 36.929 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{\\; 3 LLM calls (70b 36.93 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-090 | 32.275 | – | error: LLMError('could not obtain JSON output: ValueError(\'unbalanced JSON in: \\\'{\\; 3 LLM calls (70b 32.27 s); time = gateway wait; long answer (1500 tokens): generation time grows with length |
| dbq | DBQ-089 | 24.346 | – | 3 LLM calls (70b 24.34 s); time = gateway wait; long answer (1097 tokens): generation time grows with length |
| dbq | DBQ-082 | 23.765 | – | 3 LLM calls (70b 23.77 s); time = gateway wait; long answer (1068 tokens): generation time grows with length |
| dbq | DBQ-028 | 17.065 | – | 2 LLM calls (70b 17.06 s); time = gateway wait; long answer (554 tokens): generation time grows with length |
| dbq | DBQ-007 | 16.221 | – | 2 LLM calls (70b 16.22 s); time = gateway wait; long answer (572 tokens): generation time grows with length |
| dbq | DBQ-012 | 15.627 | – | 2 LLM calls (70b 15.62 s); time = gateway wait; long answer (568 tokens): generation time grows with length |
| dbq | DBQ-003 | 15.101 | – | 2 LLM calls (70b 15.1 s); time = gateway wait; long answer (555 tokens): generation time grows with length |

## Slowest 12: Standard RAG (LlamaIndex defaults)

| set | id | s | route | why |
|---|---|---|---|---|
| dbq | DBQ-150 | 10.473 | – | 1 call 70b 8.645 s, 254 tokens out (~29 tok/s); time = gateway wait; long answer (254 tokens): generation time grows with length |
| dev | FS-004 | 10.227 | – | 1 call 70b 8.317 s, 342 tokens out (~41 tok/s); time = gateway wait; long answer (342 tokens): generation time grows with length |
| dev | FS-X03 | 8.488 | – | 1 call 70b 6.501 s, 278 tokens out (~43 tok/s); long answer (278 tokens): generation time grows with length |
| dbq | DBQ-147 | 8.251 | – | 1 call 70b 7.661 s, 267 tokens out (~35 tok/s); time = gateway wait; long answer (267 tokens): generation time grows with length |
| dbq | DBQ-055 | 7.284 | – | 1 call 70b 3.667 s, 45 tokens out (~12 tok/s); 3.61 s local (retrieval / rerank / embedding) |
| dev | FS-X04 | 6.514 | – | 1 call 70b 4.588 s, 209 tokens out (~46 tok/s) |
| dbq | DBQ-143 | 6.42 | – | 1 call 70b 4.989 s, 214 tokens out (~43 tok/s) |
| dev | FS-X02 | 6.39 | – | 1 call 70b 4.505 s, 150 tokens out (~33 tok/s) |
| dbq | DBQ-141 | 6.029 | – | 1 call 70b 4.349 s, 205 tokens out (~47 tok/s) |
| dev | FS-027 | 5.985 | – | 1 call 70b 3.908 s, 148 tokens out (~38 tok/s); 2.08 s local (retrieval / rerank / embedding) |
| dbq | DBQ-054 | 5.742 | – | 1 call 70b 5.242 s, 75 tokens out (~14 tok/s); time = gateway wait |
| dbq | DBQ-142 | 5.424 | – | 1 call 70b 3.89 s, 148 tokens out (~38 tok/s) |

## Slowest 12: L4 · helix full pipeline (now)

| set | id | s | route | why |
|---|---|---|---|---|
| dbq | DBQ-054 | 43.266 | lookup | 1 failed gateway call(s), 25.0 s lost (LLMTimeout("hard timeout (apertus-v1-5-70b): ReadTimeout('Th); 1 call 8b 5.769 s, 888 tokens out (~154 tok/s); 12.49 s local (retrieval / rerank / embedding); long answer (888 tokens): generation time grows with length |
| dbq | DBQ-151 | 40.431 | open_question | 3 LLM calls (8b 0.42 s, 70b 36.23 s); time = gateway wait; 3.78 s local (retrieval / rerank / embedding); long answer (1347 tokens): generation time grows with length |
| dbq | DBQ-148 | 33.759 | open_question | 3 LLM calls (8b 0.27 s, 70b 30.05 s); time = gateway wait; 3.44 s local (retrieval / rerank / embedding); long answer (1118 tokens): generation time grows with length |
| dbq | DBQ-150 | 30.242 | open_question | 3 LLM calls (8b 0.27 s, 70b 24.45 s); time = gateway wait; 5.51 s local (retrieval / rerank / embedding); long answer (845 tokens): generation time grows with length |
| dev | FS-X04 | 24.473 | open_question | 3 LLM calls (8b 0.37 s, 70b 21.2 s); time = gateway wait; 2.91 s local (retrieval / rerank / embedding); long answer (893 tokens): generation time grows with length |
| dbq | DBQ-058 | 24.243 | lookup | 2 LLM calls (8b 2.02 s, 70b 20.03 s); time = gateway wait; 2.18 s local (retrieval / rerank / embedding); long answer (1011 tokens): generation time grows with length |
| dbq | DBQ-145 | 23.381 | open_question | 3 LLM calls (8b 0.37 s, 70b 19.46 s); time = gateway wait; 3.55 s local (retrieval / rerank / embedding); long answer (900 tokens): generation time grows with length |
| dbq | DBQ-070 | 23.103 | lookup | 3 LLM calls (8b 8.47 s, 70b 12.93 s); time = gateway wait; long answer (1983 tokens): generation time grows with length |
| dev | FS-X03 | 19.816 | compare | 2 LLM calls (8b 1.2 s, 70b 13.89 s); 4.73 s local (retrieval / rerank / embedding); long answer (746 tokens): generation time grows with length |
| dev | FS-X10 | 19.079 | open_question | 2 LLM calls (8b 0.3 s, 70b 14.61 s); 4.17 s local (retrieval / rerank / embedding); long answer (552 tokens): generation time grows with length |
| dbq | DBQ-142 | 18.18 | open_question | 2 LLM calls (8b 0.38 s, 70b 14.42 s); time = gateway wait; 3.38 s local (retrieval / rerank / embedding); long answer (715 tokens): generation time grows with length |
| dev | FS-X02 | 18.077 | compare | 2 LLM calls (8b 0.29 s, 70b 14.38 s); time = gateway wait; 3.41 s local (retrieval / rerank / embedding); long answer (589 tokens): generation time grows with length |
