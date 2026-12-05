# Benchmark ladder by capability level

`uv run python -m helix_ai.eval.levels` · judge apertus-v1-5-70b, eval/judge.py v3 · LLM cache reads on, writes off · test split never used

- **L0** 70B alone, no documents
- **L1** naive RAG (BM25 top-5, simple prompt)
- **L2** hybrid search + reranker, simple prompt
- **L3** + registry, router, templates
- **L4** full pipeline incl. verifier
- **L5** + Reflex: `TODO` (added once the Reflex is wired)

Code / index version per level (git HEAD, dense rows, catalogue section records):

- L0: 4b38edb+dirty dense=7194 sections=608, a9060c3 dense=7194 sections=608 (a9060c3 vs 4b38edb: L0 uses only the 70B and the gateway, unchanged; 9 rows re-answered after HTTP 403)
- L1: 4b38edb+dirty dense=7194 sections=608, b129563 dense=7194 sections=608 (b129563 vs 4b38edb: BM25 and the simple prompt unchanged; 1 row re-answered for the rebuilt DBQ-095)
- L2: 4b38edb+dirty dense=7194 sections=608, b129563 dense=7194 sections=608 (b129563 vs 4b38edb: only index/search.py query-vector memoisation (behaviour-neutral); 8 rows re-answered after HTTP 403, 1 for the rebuilt DBQ-095)
- L3: f584cf8+dirty dense=7194 sections=608
- L4: f584cf8+dirty dense=7194 sections=608

## dev

| level | n | fully correct | hallucination | right outcome | right doc + page | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| L0 | 20 | 15% | 45% | 35% | 0% | 2.01 | 4.48 |
| L1 | 20 | 55% | 30% | 60% | 14% | 2.78 | 13.73 |
| L2 | 20 | 55% | 30% | 75% | 43% | 6.88 | 23.57 |
| L3 | 20 | 75% | 20% | 90% | 100% | 2.48 | 6.71 |
| L4 | 20 | 80% | 0% | 95% | 100% | 0.06 | 4.63 |

## dbq

| level | n | fully correct | hallucination | right outcome | right doc + page | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| L0 | 151 | 17% | 46% | 46% | 0% | 1.46 | 10.74 |
| L1 | 151 | 59% | 17% | 82% | 19% | 2.22 | 6.01 |
| L2 | 151 | 62% | 30% | 81% | 50% | 10.43 | 101.54 |
| L3 | 151 | 84% | 9% | 96% | 96% | 0.01 | 7.38 |
| L4 | 151 | 87% | 3% | 99% | 94% | 0.02 | 3.78 |

dev n=20, dbq ~150: small samples. LLM cache reads on, so repeated LLM calls are fast; halluc = unsupported number/code vs cited evidence (L0: vs all documents) or must-not-say hit.
