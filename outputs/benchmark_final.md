# Final benchmark

`uv run python -m helix_ai.eval.benchmark_final` · 2026-12-05 06:23 · judge apertus-v1-5-70b, eval/judge.py v3 (v2 + language rule) · code 4cc9807+dirty dense=7194 sections=608

Each cell: count / n (rate, 95 % Wilson interval). Sets are never mixed. Fresh systems ran interleaved per question, concurrency 1, LLM cache off.

## dev: SFS practice set (training 10 + extra 10)

| system | hallucination | of which code check | right outcome | fully correct | right doc | right page | p50 s | p95 s | LLM calls / q | tokens in / out per q | no LLM |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L0 · 70B alone, no documents | 8/20 (40%, 22%–61%) | 1/20 (5%, 1%–24%) | 6/20 (30%, 14%–52%) (10 by judge) | 3/20 (15%, 5%–36%) | 0/7 (0%, 0%–35%) | 0/7 (0%, 0%–35%) | 3.1 | 8.01 | 1.0 | 123 / 119 | 0/20 (0%, 0%–16%) |
| Standard RAG (LlamaIndex defaults) | 2/20 (10%, 3%–30%) | 0/20 (0%, 0%–16%) | 15/20 (75%, 53%–89%) (20 by judge) | 12/20 (60%, 39%–78%) | 6/7 (86%, 49%–97%) | 5/7 (71%, 36%–92%) | 3.95 | 10.23 | 1.0 | 2813 / 95 | 0/20 (0%, 0%–16%) |
| L4 · helix full pipeline (now) | 1/20 (5%, 1%–24%) | 1/20 (5%, 1%–24%) | 19/20 (95%, 76%–99%) (10 by judge) | 16/20 (80%, 58%–92%) | 7/7 (100%, 65%–100%) | 7/7 (100%, 65%–100%) | 7.42 | 24.47 | 1.15 | 1981 / 405 | 9/20 (45%, 26%–66%) |
| L5 · helix + Reflex | planned, not measured (the Reflex is not wired into main) |||||||||||
| helix earliest (4 Dec 18:42) | 4/20 (20%, 8%–42%) | 3/20 (15%, 5%–36%) | 18/20 (90%, 70%–97%) (10 by judge) | 14/20 (70%, 48%–86%) | 7/7 (100%, 65%–100%) | 7/7 (100%, 65%–100%) | 11.28* | 64.03* | 1.1 | not logged | 0/20 (0%, 0%–16%) |
| helix mid-night (5 Dec 00:38) | 0/20 (0%, 0%–16%) | 0/20 (0%, 0%–16%) | 18/20 (90%, 70%–97%) (10 by judge) | 15/20 (75%, 53%–89%) | 7/7 (100%, 65%–100%) | 7/7 (100%, 65%–100%) | 4.07* | 8.06* | 0.7 | not logged | 8/20 (40%, 22%–61%) |
| helix current (5 Dec 05:07) | 0/20 (0%, 0%–16%) | 0/20 (0%, 0%–16%) | 19/20 (95%, 76%–99%) (10 by judge) | 16/20 (80%, 58%–92%) | 7/7 (100%, 65%–100%) | 7/7 (100%, 65%–100%) | 0.22* | 7.7* | 0.6 | not logged | 9/20 (45%, 26%–66%) |

## DBQ: 151 registry-generated questions

| system | hallucination | of which code check | right outcome | fully correct | right doc | right page | p50 s | p95 s | LLM calls / q | tokens in / out per q | no LLM |
|---|---|---|---|---|---|---|---|---|---|---|---|
| L0 · 70B alone, no documents | 69/151 (46%, 38%–54%) | 30/151 (20%, 14%–27%) | 73/151 (48%, 40%–56%) (3 by judge) | 25/151 (17%, 12%–23%) | 0/125 (0%, 0%–3%) | 0/125 (0%, 0%–3%) | 1.97 | 23.77 | 1.14 | 157 / 165 | 0/151 (0%, 0%–2%) |
| Standard RAG (LlamaIndex defaults) | 33/151 (22%, 16%–29%) | 21/151 (14%, 9%–20%) | 94/151 (62%, 54%–70%) (151 by judge) | 89/151 (59%, 51%–66%) | 113/125 (90%, 84%–94%) | 97/125 (78%, 70%–84%) | 2.52 | 5.16 | 1.0 | 2875 / 44 | 0/151 (0%, 0%–2%) |
| L4 · helix full pipeline (now) | 8/151 (5%, 3%–10%) | 6/151 (4%, 2%–8%) | 149/151 (99%, 95%–100%) | 132/151 (87%, 81%–92%) | 123/125 (98%, 94%–100%) | 117/125 (94%, 88%–97%) | 0.02 | 18.18 | 0.38 | 772 / 138 | 125/151 (83%, 76%–88%) |
| L5 · helix + Reflex | planned, not measured (the Reflex is not wired into main) |||||||||||

## test (5)

`pending`: added from the final test run (09:30), L4 only.

History rows: stored dev answers re-judged with the current judge (no new answers). Version, stored judge and stored scores for comparison:

| run | version (changelog tag) | stored judge | stored correct_2 | stored mean | stored p50 s |
|---|---|---|---|---|---|
| helix earliest (4 Dec 18:42) | v1: first Apertus run (routed 8B/70B, json_schema), 70B judge | v1 | 0.65 | 1.5 | 11.28 |
| helix mid-night (5 Dec 00:38) | v12 deterministic citations (value→page, sheet>overview>catalogue>other, question values ignored); ToC/index pages inherit their doc's code in retrieval | v1 | 0.75 | 1.65 | 4.07 |
| helix current (5 Dec 05:07) | not_intended template: install verbs no longer veto it (DBQ-099/115 IT answered in EN) | v3 | 0.85 | 1.8 | 0.22 |

\* latency as logged at the time (cache state and gateway load of that night, not re-measured).

## Gateway load during the fresh run

444 gateway calls, 1 failed.

| model | calls | p50 s | p95 s | p50 s in 1st / 2nd / 3rd third of the run |
|---|---|---|---|---|
| apertus-v1-5-70b | 394 | 1.9 | 13.8 | 2.1 / 1.62 / 1.99 |
| apertus-v1-5-8b | 49 | 0.97 | 5.52 | 1.2 / 1.03 / 0.82 |

## Notes

1. **Small n.** dev has 20 questions and test 5: one question moves a rate by 5 or 20 points. Read the Wilson intervals, not the point estimates; DBQ (151) is larger but generated from the registry, so it favours lookups the registry covers.
2. **Judge-based vs code-based.** Fully correct is the Apertus-70B judge (v2 rules + language cap in code). The code check part of hallucination (unsupported number / code, forbidden term) and right outcome on labelled items are counted by code. Must-not-say hits and right outcome on unlabelled dev items and on all RAG answers (no outcome field) come from the judge. On 10 hand-checked verdicts the judge agreed 6 times.
3. **Gateway load.** All systems share one gateway; latency includes its queueing. The per-call log (data/benchmark_final/gateway_calls.jsonl) and the thirds above show whether load drifted during the run. Interleaving per question spreads drift evenly over the systems.
4. **What the RAG baseline is.** LlamaIndex defaults on the same pages and the same embedding model (BGE-M3), top-5 chunks, default QA prompt, same 70B. It has no reranker, no product registry, no routing or templates, no verifier, no outcome field, and no citations beyond the retrieved chunks. One system line asks for the question's language. It is a standard baseline, not a tuned competitor.
5. **What "next" means.** L5 (Reflex router) is planned and not measured: it is not wired into main, so no number is shown. The test column comes only from the final 09:30 run.

