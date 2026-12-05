# Retrieval misses FS-X01 and FS-X08 (dev extra, analysed 2026-12-05 ~03:30)

No index change made (Session 2's ladder run uses the index until ~04:30). Ranks from `eval/recall.py`-style probes,
cached translations only. Page text is not reproduced here (SFS documents stay out of git).

## FS-X01 — "Which screws and sleeve can I use to fix a TPO membrane to concrete?" (EN, open_question)

Gold: Product Sheet FI-R-20n p.3 ("Products to combine with" list) and Flachdach-Katalog 2025 p.192
(system header "Beton / TI-T25-6,3 / FI-P-16,0 / FI-R-20n" above a table of Art.-Nr. rows). The plate variant for
TPO/FPO (FI-P-16,0-TPO) is on p.191, the system header is on the page before.

| record | BM25 (EN q) | BM25 (DE translation) | dense (q + translation) | reranker (EN / DE) |
|---|---|---|---|---|
| FI-R-20n sheet p.3 | not in top 500 | 417 | 601 | 0.502 / 0.500 |
| catalogue p.192 (page) | not in top 500 | not in top 500 | 202 | 0.500 / 0.501 |
| catalogue p.192 section 1 | not in top 500 | 170 | 123 | 0.500 / 0.502 |

Why the document is found but not the page:
- **Scoring (main cause):** the reranker gives 0.50 (no signal) to both gold pages in both languages: they are
  tables / code lists with almost no running text. Final top-8 = other concrete system pages of the same catalogue
  (pp.185/186/204, same layout) and 2017 catalogue chapters, all ~0.48–0.64. The right document wins on layout, the
  right page has nothing that separates it from its neighbours except the codes FI-R-20n / FI-P-16,0.
- **Language/vocabulary:** the question names no product; "screws" never occurs (documents say "fastener"), "TPO"
  occurs only on p.191 (as FPO/TPO plate variant), not on p.192 or the sheet. BM25 is an OR over 7 common words.
- **Chunking:** p.192's meaning is one header line on a 2.6k-char number table; a simulated header-only record
  ("System: substrate concrete; fastener TI-T25-6,3; stress plate FI-P-16,0; sleeve FI-R-20n") still ranks 392 by
  dense similarity, so better chunking alone does not fix it. The system header also does not carry over to p.191.

Proposed fix:
1. *(registry, allowed before 04:30)* Route "which fastener/sleeve for <membrane> on <substrate>" to registry facts:
   system_matrix already knows the concrete sleeve systems (FI-R-20n + BSA-P-50, RP50n, TPA50n …, overview p.1);
   add the catalogue system tables (substrate, fastener, plate, sleeve, page) to the registry so the facts point at
   catalogue p.190/192 and the FI-R-20n sheet's "Products to combine with" page. Membrane → plate variant
   (FI-P-16,0-TPO for TPO/FPO) from the catalogue's plate table.
2. *(index, after 04:30)* carry a catalogue system header over continuation pages (p.191 inherits p.190's system).
3. *(index, after 04:30)* the reranker cannot score tables: rerank table pages / sections on their header + section
   title + codes instead of the number rows.

## FS-X08 — "Sind auch lackierte SFS Flachdachbefestiger erhältlich?" (DE, open_question)

Gold: ETA 23-0859 p.4 (§3.4 durability: carbon-steel fasteners have the Durocoat® corrosion protection, stainless
grades named). Our answer already says "not documented" (scored 2); only the source page is missed.

| | BM25 (DE) | BM25 (EN translation) | dense | fused (RRF) | reranker (DE / EN) |
|---|---|---|---|---|---|
| ETA p.4 | not in top 500 | 477 | 124 | 275 | 0.531 / 0.572 |

Why: **candidate generation**, not scoring. The page never says painted / lackiert / colour; it says corrosion
protection + Durocoat. It reaches fused rank 275, far outside the 24-candidate rerank pool. If it were in the pool it
would be ranked first (0.572 × ETA prior 0.8 = 0.46 > current top score 0.41).

Proposed fix (after 04:30, retrieval code): glossary expansion lackiert / painted / coated / farbig / colour →
"durocoat corrosion protection coating". Simulated: the expansion query alone ranks ETA p.4 at 55 in BM25 and the
fused rank goes 275 → 76; with a 24-pool that is still not enough, so also: for open questions, add the top-10 of each
single list (BM25 per variant, dense) to the rerank pool, not only the fused top-24 (+~0.3 s reranker time).
