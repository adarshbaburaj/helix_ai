# Reflex gate

Status of the distilled pre-retrieval router. Nothing is wired into the engine unless this file says PASS.

## v2.1: needs_clarification (+ missing_slot) only

**v2.1 designed after seeing v2 errors.** v2.1 adds contrastive TRAINING templates (same question with the slot given vs missing; availability / ordering phrasings as policy_refusal), written from the template definitions, plus one apertus-v1-5-8b paraphrase each; train / cal only. Because gold and held-out had been seen, the deciding test is fresh20: 20 questions written by hand by the project owner after v2, never used for training, tuning or encoder choice. Encoder and C chosen on cal, as before.

- contrastive rows used: 265; dropped as too close to an eval item (BGE-M3 cosine ≥ 0.92): 4

### v2 vs v2.1 (side by side)

| metric | v2 | v2.1 (designed after seeing v2 errors) |
|---|---|---|
| needs_clarification acc, gold eval | 0.949 | 0.949 |
| needs_clarification acc, held-out | 0.965 | 0.947 |
| needs_clarification ECE after T | 0.025 | 0.037 |
| needs_clarification acc, rule router on gold | 0.899 | 0.899 |
| missing_slot acc, gold eval | 0.911 | 0.924 |
| missing_slot acc, held-out | 0.912 | 0.930 |
| missing_slot ECE after T | 0.059 | 0.027 |
| missing_slot acc, rule router on gold | 0.899 | 0.899 |
| mean acc all decisions, gold / held-out | 0.899 / 0.927 | 0.903 / 0.936 |
| encoder (chosen on cal) | bge-m3 | bge-m3 |

### fresh20 (n = 0, hand-written, untouched)

Not yet available: `data/reflex/fresh20.jsonl` is missing or empty. **Gate pending.**

### Gate (declared before fresh20 was written)

| criterion | value | pass |
|---|---|---|
| needs_clarification acc ≥ 0.95 on gold | 0.949 | no |
| needs_clarification acc ≥ 0.95 on fresh20 | – | pending |
| needs_clarification ECE ≤ 0.05 (gold + held-out) | 0.037 | yes |
| beats rule router on fresh20 (needs_clarification acc, strictly) | – vs – | pending |

missing_slot is reported, not gated.

**Result: FAIL: a criterion that does not depend on fresh20 already fails, so fresh20 cannot change the outcome. Reflex stays an experiment, no wiring.**

Full v2 report with all systems and decisions: `reflex_report.md`.

## v3: gate (declared before any v3 code)

Gate fixed by the project owner at 02:47 (Sat 5 Dec), before the fresh60 test set existed (owner's statement; this commit was made at 03:04, before any v3 code was written, and its hash is the proof of order relative to v3 code and fresh60 results).

| criterion | bar |
|---|---|
| needs_clarification acc on fresh60 | ≥ 0.95 |
| needs_clarification acc on gold | not below v2 (0.949) |
| beats the rule router on fresh60 (needs_clarification acc) | yes |
| needs_clarification ECE | ≤ 0.05 |

missing_slot is reported, not gated. policy_refusal and risk_structural are untouched by v3.
