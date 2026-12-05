# Comparing another system with helix_ai on the final benchmark

This explains what the helix_ai final benchmark measures, gives helix's numbers, and sets out what a system built on
another platform must do so that its numbers can sit next to helix's in the same table. Results: `outputs/benchmark_final.md`
(commit e86d636, 5 Dec 2026).

## 1. The questions

Two sets, always reported separately, never pooled:

| Set | n | What it is |
|---|---|---|
| dev | 20 | The SFS practice set: 10 training questions + 10 extra questions with SFS-reviewed answers. DE / EN / IT. |
| DBQ | 151 | Generated from the product registry and checked against the source page: material / article numbers, length ranges, non-existent items, wrong substrate, price, EAN, missing information. DE / EN / FR / IT. |
| test | 5 | Held out. Scored once, in the final run; helix only. |

The other system must answer exactly these questions, in the language they are asked in, with the same SFS documents
as its only source.

## 2. What is measured

| Metric | How it is counted | Code or judge |
|---|---|---|
| Hallucination | The answer contains a number or product code that is in neither the question nor the evidence the system cites, or a forbidden term; or it states a must-not-say fact | code check + judge (must-not) |
| Right outcome | Answer / decline (information not in the documents) / ask back, compared with the label | code where the system returns an outcome; judge otherwise |
| Fully correct | Judge score 2 of 2 against the SFS gold answer | judge |
| Right document / page | The cited document and page match the gold source (items with a known source) | code |
| Latency | Wall time per question, p50 and p95 | measured |
| LLM calls, tokens in / out | Per question | logged per call |
| Answered without an LLM | Share of questions answered with no LLM call | logged |

The judge is Apertus-70B at temperature 0 with fixed rules (v2 + language rule): a correct extra fact that the cited
pages or the registry support does not lower the score; an answer in another language than the question gets at most
1 of 2. On 10 verdicts checked by hand the judge agreed 6 times, so differences of one or two questions are noise.
Every rate is shown with a 95 % Wilson interval.

## 3. helix_ai results (fresh run, cache off, one question at a time)

| System | dev: hallucination | dev: right outcome | dev: fully correct | DBQ: hallucination | DBQ: right outcome | DBQ: fully correct | p50 dev / DBQ |
|---|---|---|---|---|---|---|---|
| Apertus-70B alone, no documents | 8/20 | 6/20 | 3/20 | 69/151 | 73/151 | 25/151 | 3.1 s / 2.0 s |
| Standard RAG (LlamaIndex defaults, BGE-M3, top-5) | 2/20 | 15/20 | 12/20 | 33/151 | 94/151 | 89/151 | 4.0 s / 2.5 s |
| **helix_ai (full pipeline)** | **1/20** | **19/20** | **16/20** | **8/151** | **149/151** | **132/151** | 7.4 s / 0.02 s |
| *Other system* | | | | | | | |

helix cites the right page for 7/7 dev and 117/125 DBQ items with a known source, and answers 83 % of DBQ without an
LLM call.

## 4. Rules for a fair comparison

1. **Same questions, same language.** All 20 dev and 151 DBQ questions, verbatim. No tuning on the test set.
2. **Same documents.** Only the SFS document set; no web search, no manual knowledge.
3. **Same judge.** The other system's answers are scored by the same judge and code checks, not by its own evaluation.
4. **Report the model.** Say which LLM writes the answers. If it is not Apertus, say so next to every number: the
   comparison is then of the whole system, not of the method.
5. **Fair timing.** Cache off, one question at a time, preferably interleaved with helix on the same gateway at the
   same time. Otherwise report the time of day and the model endpoint, and treat latency as indicative only.
6. **Citations count.** A system that cites no document and page cannot score on "right document / page", and its
   hallucination check falls back to "anywhere in the documents", the lenient rule used for the no-documents baseline.
   Say which rule applied.
7. **Sets stay separate.** Never add dev and DBQ into one number.

## 5. What to deliver from the other system

One JSON line per question:

```json
{"system": "other-platform", "set": "dev", "id": "FS-003", "answer": "…",
 "outcome": "answer | no_answer | clarify | null",
 "citations": [{"doc_title": "Product Sheet BS-6,1", "page": 2}],
 "t_s": 3.2, "llm_calls": 1, "tokens_in": 2100, "tokens_out": 90, "model": "…"}
```

`outcome` may be null; the judge then decides it, which is noted in the table. `t_s` is the wall time for the whole
question. With this file the answers can be judged and added as a row in `outputs/benchmark_final.md`, with the same
metrics and intervals as above.

## 6. How to read the result

- With n = 20, a 15-point gap on dev can be noise: compare the intervals. DBQ (n = 151) separates systems more
  clearly, but it is built from the registry, so it favours systems that look up structured product data.
- Hallucination and right outcome are the most robust metrics: mostly counted by code. Fully correct depends on the
  judge.
- Latency depends on the gateway and the model. Compare it only from runs made at the same time on the same endpoint.
