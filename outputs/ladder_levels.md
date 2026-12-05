# Benchmark ladder by capability level

`uv run python -m helix_ai.eval.levels` · judge apertus-v1-5-70b · LLM cache reads on, writes off · test split never used

- **L0** 70B alone, no documents
- **L1** naive RAG (BM25 top-5, simple prompt)
- **L2** hybrid search + reranker, simple prompt
- **L3** + registry, router, templates
- **L4** full pipeline incl. verifier
- **L5** + Reflex: `TODO` (added once the Reflex is wired)

Code / index version per level (git HEAD, dense rows, catalogue section records):

- L0: a9060c3 dense=7194 sections=608
- L1: b129563 dense=7194 sections=608
- L2: b129563 dense=7194 sections=608
- L3: b129563 dense=7194 sections=608
- L4: b129563 dense=7194 sections=608

## dev

| level | n | fully correct | hallucination | right outcome | right doc + page | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| L0 | 20 | 20% | 60% | 35% | 0% | 2.01 | 4.48 |
| L1 | 20 | 40% | 35% | 45% | 14% | 2.78 | 13.73 |
| L2 | 20 | 45% | 40% | 65% | 43% | 6.88 | 23.57 |
| L3 | 20 | 70% | 25% | 80% | 100% | 40.07 | 89.19 |
| L4 | 20 | 75% | 10% | 85% | 100% | 21.89 | 89.18 |

## dbq

| level | n | fully correct | hallucination | right outcome | right doc + page | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| L0 | 151 | 15% | 59% | 46% | 0% | 1.46 | 20.8 |
| L1 | 151 | 62% | 20% | 82% | 19% | 2.22 | 6.01 |
| L2 | 151 | 73% | 29% | 76% | 43% | 16.89 | 101.54 |
| L3 | 151 | 55% | 16% | 86% | 92% | 0.05 | 82.77 |
| L4 | 151 | 58% | 8% | 96% | 86% | 0.04 | 31.82 |

dev n=20, dbq ~150: small samples. LLM cache reads on, so repeated LLM calls are fast; halluc = unsupported number/code vs cited evidence (L0: vs all documents) or must-not-say hit.
