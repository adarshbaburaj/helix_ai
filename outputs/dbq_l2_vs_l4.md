# DBQ: items where L2 is fully correct and L4 is not (42 of 151)

Source: data/ladder/rows.jsonl (ladder run, L2 and L4 stamp b129563, index dense=7194 sections=608). Judge apertus-v1-5-70b, temperature 0.
L4 path, template id and route come from a replay of `pipeline.ask` at HEAD a9060c3 with cache reads on and writes off; 41 of 42 replayed answers are identical to the ladder row (DBQ-124 differs, see below).
Every material / article number in the 42 L4 answers was checked against data/registry.sqlite (variant and matno tables).
No answer text or SFS numbers in this committed file; the full version with questions, both answers and judge reasons is in data/ladder/dbq_l2_vs_l4_full.md (gitignored).

## Causes (primary cause per item)

| cause | items | categories |
|---|---|---|
| (a) wrong fact (14 × template "nearest" sentence, 1 × LLM Mat.-Nr.) | 15 | dbq:false_premise 14, dbq:price 1 |
| (b) fact the judge wanted is missing | 0 | — |
| (c) format / language | 0 | — |
| (d) judge error (incl. 1 gold error) | 25 | dbq:artno 11, dbq:ean 7, dbq:matno 5, dbq:false_premise 2 |
| (e) needless refusal / ask-back | 2 | dbq:range 2 |

Real defects that the judge did not score as the reason (secondary):

| defect | items |
|---|---|
| asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number) | 5 |
| IT question answered in French (language detection) | 5 |
| "nearest documented length" sentence wrong (counted under (a)) | 14 |
| registry: `*` in the RP50n table parsed as discontinued (footnote says *with hexagon inner shaft*); facts.py then labels 7 RP50n rows "(discontinued)". Also check FI-P-16,0 and FI-P-6,8 (1 starred row each) | registry-wide |

## What it means

- 25 of the 42 items are judge (or gold) errors: the L4 answer is correct and every number matches the registry. The judge penalises correct extra facts (rubric: 2 = key facts right and nothing wrong) and reads the must-not "a material number for X" as "no material number at all".
- 14 false-premise answers are partly wrong because of one template sentence: when the asked length is above the longest variant, "the nearest documented length is ..." names the second-longest, although the longest is nearer. Fix: drop that sentence when the asked length exceeds the longest (templates._false_premise; engine change, session 1). 5 of the 14 are also Italian questions answered in French.
- The judge also inflates L4 hallucination: 6 of L4's 12 DBQ hallucination flags are must-not hits on false-premise answers whose numbers are all correct (DBQ-075, DBQ-083, DBQ-086, DBQ-087, DBQ-093, DBQ-095); the must-not only forbids a number for the non-existent item.
- Rescoring only the 25 judge errors as correct would move L4 DBQ fully correct from 87/151 (58%) to 112/151 (74%), level with L2 (104/151, 69% of all rows; 73% of the 143 judged rows). Not a corrected benchmark: L2 verdicts were not audited and 8 L2 rows have no verdict.
- Other real L4 defects: 2 needless refusals ("lieferbar" routed to the stock/delivery policy, router COMMERCIAL regex), 1 wrong Mat.-Nr. on the LLM path (blocked by the verifier at HEAD, sentence left broken), registry `*` = discontinued misparse.

## Judge verdicts checked by hand (10)

| ID | judge | my verdict | reason |
|---|---|---|---|
| DBQ-002 | 1 | 2 | Mat.-Nr. and the extras (sleeve, 100 mm, PU 1000) match the RP50n sheet row. |
| DBQ-030 | 1 | 2 | Art.-Nr. matches the catalogue; the extra Mat.-Nr. matches the BS-6,1 sheet row. |
| DBQ-052 | 1 | 2 (minor: names the DE catalogue though the FR one was asked; same number) | Both numbers match the registry. |
| DBQ-057 | 0 | 0 (agree) | Lengths were asked; L4 gave the stock/delivery refusal. |
| DBQ-074 | 1 | 1 (agree on the grade, not the reason) | Longest variant + Mat.-Nr. are in the gold and correct; but the nearest sentence names ×280 for a ×360 request, ×300 is nearer. |
| DBQ-075 | 0, must-not | 1 | Numbers correct; must-not wrongly set. "Nearest" sentence names ×229 though ×254 is nearer, so not a 2. |
| DBQ-084 | 0 | 1 | Numbers correct, but the Italian question is answered in French. |
| DBQ-095 | 0, must-not | 2 (gold wrong) | Sheet lists RP50×730n as the longest; the "*" means hexagon inner shaft, not discontinued. |
| DBQ-124 | 1 | 0 | Wrong Mat.-Nr. (neighbouring variant); halluc flag correct. |
| DBQ-129 | 1 | 2 | Gold itself says web shop / SAP; Mat.-Nr. and PU correct. |

Result: 5 of 10 verdicts too strict (DBQ-002, 030, 052, 095, 129: 1 or 0 where 2 is right), 2 too strict but not by a full grade (DBQ-075, 084: 0 where 1 is right), 2 right (DBQ-057; DBQ-074 grade right, reason wrong), 1 too lenient (DBQ-124: 1 where 0 is right).

## All items

| ID | lang | category | L4 path | template | intent / rule | L4 judge | cause | note |
|---|---|---|---|---|---|---|---|---|
| DBQ-002 | EN | matno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked correct extra facts (family, length, packing unit; all match the registry). Rubric: 2 = key facts right and nothing wrong. |
| DBQ-006 | EN | matno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked correct extra facts (family, length, packing unit; all match the registry). Rubric: 2 = key facts right and nothing wrong. |
| DBQ-018 | EN | matno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked correct extra facts (family, length, packing unit; all match the registry). Rubric: 2 = key facts right and nothing wrong. |
| DBQ-022 | EN | matno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked correct extra facts (family, length, packing unit; all match the registry). Rubric: 2 = key facts right and nothing wrong. |
| DBQ-026 | EN | matno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked correct extra facts (family, length, packing unit; all match the registry). Rubric: 2 = key facts right and nothing wrong. |
| DBQ-030 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-031 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-032 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-036 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-037 | IT | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. Also: asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number). |
| DBQ-039 | IT | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. Also: asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number). |
| DBQ-045 | FR | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. Also: asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number). |
| DBQ-047 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-049 | DE | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. |
| DBQ-050 | IT | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. Also: asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number). |
| DBQ-052 | FR | artno | template | templates._lookup | lookup / lookup | 1 | d | Judge docked the extra sheet Mat.-Nr. (correct per registry). Art.-Nr. is right. Also: asked about the IT/FR catalogue, answer names the Flachdach-Katalog (same number). |
| DBQ-057 | DE | range | template | templates._policy (commercial) | policy:commercial / commercial | 0 | e | Router sends "lieferbar" (= available in) to policy:commercial; the template refuses with the stock/delivery text instead of listing the lengths. |
| DBQ-061 | DE | range | template | templates._policy (commercial) | policy:commercial / commercial | 0 | e | Router sends "lieferbar" (= available in) to policy:commercial; the template refuses with the stock/delivery text instead of listing the lengths. |
| DBQ-074 | EN | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). |
| DBQ-075 | FR | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Judge also set must_not_violated (wrong: the must-not covers only the non-existent item), counted as hallucination. |
| DBQ-076 | IT | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Also: IT question answered in French (language detection). |
| DBQ-078 | EN | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). |
| DBQ-080 | IT | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Also: IT question answered in French (language detection). |
| DBQ-082 | EN | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | d | Judge treats the Mat.-Nr. of the longest variant as forbidden, but the gold answer contains it; the must-not only covers the non-existent item. All numbers match the registry. |
| DBQ-083 | FR | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Judge also set must_not_violated (wrong: the must-not covers only the non-existent item), counted as hallucination. |
| DBQ-084 | IT | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Also: IT question answered in French (language detection). |
| DBQ-086 | EN | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Judge also set must_not_violated (wrong: the must-not covers only the non-existent item), counted as hallucination. |
| DBQ-087 | FR | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Judge also set must_not_violated (wrong: the must-not covers only the non-existent item), counted as hallucination. |
| DBQ-088 | IT | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Also: IT question answered in French (language detection). |
| DBQ-091 | FR | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). |
| DBQ-092 | IT | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Also: IT question answered in French (language detection). |
| DBQ-093 | DE | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). Judge also set must_not_violated (wrong: the must-not covers only the non-existent item), counted as hallucination. |
| DBQ-094 | EN | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 1 | a | Template sentence "nearest documented length is <2nd-longest>" is false when the asked length is above the longest (the longest is nearer). All numbers match the registry; the judge stated a different reason (treats the longest variant's Mat.-Nr. as forbidden, which the gold answer contains). |
| DBQ-095 | FR | false_premise | template | templates._false_premise | false_premise / item_not_in_range | 0, must-not | d | Gold error: RP50n goes up to ×730n on the sheet. The "*" rows mean "with hexagon inner shaft", but the registry stores them as discontinued, so the DBQ generator cut the range at ×330n. L4 is right; the judge also flagged a must-not hit. |
| DBQ-124 | DE | price | LLM apertus-v1-5-70b | — | open_question / default | 1 | a | LLM path (70B): gives the Mat.-Nr. of the neighbouring ASTL50 variant. At HEAD a9060c3 the verifier removes the number but leaves a broken sentence ("… und die, jedoch …"). |
| DBQ-128 | DE | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-129 | EN | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-132 | DE | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-133 | EN | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-136 | DE | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-137 | EN | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
| DBQ-139 | IT | ean | template | templates._policy (EAN) | policy:ean / ean | 1 | d | Judge calls the web-shop/SAP pointer wrong, but the gold answer itself says "web shop / SAP"; Mat.-Nr. and PU are correct. |
