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

Gate fixed by the project owner at 02:47 (Sat 5 Dec), before the fresh60 test set existed (owner's statement; this commit was made at 03:03 (commit 4674b08), before any v3 code was written, and its hash is the proof of order relative to v3 code and fresh60 results).

| criterion | bar |
|---|---|
| needs_clarification acc on fresh60 | ≥ 0.95 |
| needs_clarification acc on gold | not below v2 (0.949) |
| beats the rule router on fresh60 (needs_clarification acc) | yes |
| needs_clarification ECE | ≤ 0.05 |

missing_slot is reported, not gated. policy_refusal and risk_structural are untouched by v3.

### v3 build (frozen; fresh60 not seen, not run)

What v3 is (`src/helix_ai/reflex/slots.py`, `train_v3.py`, tests in `tests/test_slots.py`):

- **Deterministic slot extractor**, built only from the registry's own lists (alias table → codes / items, matno table → Mat.-/Art.-Nr., pullthrough table → membrane types and membrane product names, predrill boards, product families) and from the template slot vocabulary (membrane types with DE / EN / FR / IT names, substrates in 4 languages, membrane thickness ≤ 3 mm, build-up ≥ 20 mm). No eval item was used. A membrane word inside a product or item name (e.g. the plate `FI-P-6,8-PVC`, or `FI-P-16,0-EPDM-BLACK`) is not counted as the membrane being named: tokens matched to a registry code are masked first, and a membrane word glued to a preceding `-` is ignored. The product_code slot is filled only by a fastener code, a known Mat.-/Art.-Nr. or two different codes: a sleeve or plate alone leaves the fastener unnamed. This follows the template definitions `ab_no_product_fit`, `ctr_fit_missing` and `ctr_fit_given`. The rule was found on **cal** errors: 39 unit tests.
- **Model A**: v2.1 BGE-M3 embedding + 8 slot flags (weight w) → new needs_clarification head and missing_slot head (the latter trained on yes rows: "which slot would this need"). C, w and temperatures chosen on cal only (w = 0.25). **Model B (SetFit on L40S) was not run**, so A was chosen by default rather than by comparison.
- **Combination rule**: needs_clarification = yes only if the v2.1 intent head says a slot-taking intent (ask_back_needed / lookup / select / install), the needed slot (v3 missing_slot head) is NOT found by the extractor, AND the v3 head says yes. missing_slot = that slot, else none. The rule can only turn a yes into a no. intent, policy_refusal, risk_structural and has_product_code are the v2.1 heads, untouched. The nc temperature is refitted on the cal items the rule leaves to the model. A rule override carries the smoothed cal accuracy of overrides as its confidence (0.94).
- v2 = refit of v2 (same split / encoder, without v2.1 contrastive rows); it reproduces the committed v2 gold numbers exactly (0.949 / 0.911).

**cal** (n = 262, needs_clarification = yes: 35). Used for choosing C / w / T and for the product_code-slot fix, so these are in-sample, not a test.

| system | needs_clarification acc | missing_slot acc | nc ECE | nc recall / precision (yes) |
|---|---|---|---|---|
| v2 (refit) | 0.866 | 0.859 | 0.069 | 0.37 / 0.50 |
| v2.1 | 0.912 | 0.931 | 0.037 | 0.89 / 0.62 |
| v3 model A heads only (no rule) | 0.927 | 0.927 | 0.057 | 0.91 / 0.67 |
| **v3 (model A + slot rule)** | **0.981** | **0.981** | 0.007 (T fitted here) | 0.91 / 0.94 |
| rule router | 0.878 | 0.878 | – | 0.11 / 0.80 |

**gold** (template seeds + gold40, n = 79, needs_clarification = yes: 8; not used for any choice in v3, but seen while designing v2.1)

| system | needs_clarification acc | missing_slot acc | nc ECE | nc recall / precision (yes) |
|---|---|---|---|---|
| v2 (refit) | 0.949 | 0.911 | 0.026 | 1.00 / 0.67 |
| v2.1 | 0.949 | 0.924 | 0.048 | 1.00 / 0.67 |
| v3 model A heads only (no rule) | 0.962 | 0.962 | 0.015 | 1.00 / 0.73 |
| **v3 (model A + slot rule)** | **0.975** | **0.975** | **0.015** | 1.00 / 0.80 |
| rule router | 0.899 | 0.899 | – | 0.00 / 0.00 |

Gold changes v2.1 → v3 (4 items): 3 false "yes" (membrane) fixed by the new head, 1 false "yes" fixed by the rule (membrane found by the extractor), 1 new false "yes" (product_code, from the head). ECE on gold is 10 equal-width bins over only 79 items, so it is noisy.

Known weakness: the rule can only remove a "yes". A slot question the head misses stays "no" (e.g. a plate named with a "-PVC" suffix and no membrane: the extractor rightly finds no membrane, but the head says no).

Not evaluated: held-out, fresh60, dev, test (by instruction). The dev eval in CLAUDE.md's workflow was not run either: Reflex is not wired into the engine.

Gate status: gold part met (0.975 ≥ 0.949). The fresh60 criteria (≥ 0.95, beats the rule router, ECE ≤ 0.05) are **pending, to be scored by the project owner**.

**Frozen.** Model `data/models/reflex/reflex_v3.joblib` sha256 `c3cca775630296512f162df9e129d19247d834f02e2dae5b3e89e05624160df4`; it uses the v2.1 heads `reflex_heads.joblib` sha256 `bc21ee543aaf04da1934bf7c1e2a80349b3fc6f606cfee442352467eb17600fd` (intent) and BGE-M3. Predict on a new file (no scoring): `uv run python -m helix_ai.reflex.train_v3 --predict IN.jsonl OUT.jsonl`. Numbers: `outputs/reflex_v3_metrics.json`.

## v3: result on fresh60 (evaluated once)

fresh60 questions generated with ChatGPT (dev only, no SFS documents shared), labels checked by hand. The file stays in data/ (never committed); this section quotes item numbers and labels only. Evaluated once with the frozen models (sha256 checked against the freeze in fb34486); nothing was tuned after seeing it. Gate as declared in 4674b08. ECE is judged on fresh60; 'beats the rule router' = strictly higher needs_clarification accuracy on fresh60. v2 = deterministic refit (`train_v3.refit_v2`).

Contamination: 0 of 60 fresh60 items have BGE-M3 cosine ≥ 0.92 to a v3 training row (0 against train + cal); max 0.698, median of per-item max 0.616. Nothing dropped.

**fresh60 (n = 60, needs_clarification = yes: 29)**

| system | needs_clarification acc | missing_slot acc | nc ECE | nc recall / precision (yes) |
|---|---|---|---|---|
| v2 | 0.517 | 0.517 | 0.397 | 0.00 / 0.00 |
| v2.1 | 0.567 | 0.533 | 0.315 | 0.14 / 0.80 |
| **v3** | **0.533** | 0.533 | 0.471 | 0.07 / 0.67 |
| rule router | 0.517 | 0.517 | – | 0.03 / 0.50 |

**gold (template seeds + gold40, n = 79)**

| system | needs_clarification acc | missing_slot acc | nc ECE | nc recall / precision (yes) |
|---|---|---|---|---|
| v2 | 0.949 | 0.911 | 0.026 | 1.00 / 0.67 |
| v2.1 | 0.949 | 0.924 | 0.048 | 1.00 / 0.67 |
| **v3** | **0.975** | 0.975 | 0.015 | 1.00 / 0.80 |
| rule router | 0.899 | 0.899 | – | 0.00 / 0.00 |

**fresh60 per language** (needs_clarification acc / missing_slot acc; Swiss German items are tagged de)

| lang | n | v2 | v2.1 | v3 | rule router |
|---|---|---|---|---|---|
| de | 20 | 0.50 / 0.50 | 0.60 / 0.50 | 0.55 / 0.55 | 0.50 / 0.50 |
| en | 15 | 0.47 / 0.47 | 0.60 / 0.53 | 0.53 / 0.53 | 0.53 / 0.53 |
| fr | 15 | 0.60 / 0.60 | 0.53 / 0.60 | 0.53 / 0.53 | 0.53 / 0.53 |
| it | 10 | 0.50 / 0.50 | 0.50 / 0.50 | 0.50 / 0.50 | 0.50 / 0.50 |

**Named items** (gold → prediction, needs_clarification/missing_slot)

| group | item | gold | v2 | v2.1 | v3 | rule router | v3 decided by |
|---|---|---|---|---|---|---|---|
| PVC given (22, 23, 33) | 22 | yes/buildup_mm | ✗ no/none | ✗ yes/none | ✗ no/none | ✗ no/none | model |
| PVC given (22, 23, 33) | 23 | yes/buildup_mm | ✗ no/none | ✗ yes/none | ✗ no/none | ✗ no/none | model |
| PVC given (22, 23, 33) | 33 | yes/substrate | ✗ no/none | ✗ no/none | ✗ no/none | ✗ no/none | model |
| item 56 | 56 | yes/membrane | ✗ no/none | ✗ no/none | ✗ no/none | ✗ no/none | model |
| Swiss German (4, 19, 52) | 4 | yes/product_code | ✗ no/none | ✗ no/none | ✗ no/none | ✗ no/none | model |
| Swiss German (4, 19, 52) | 19 | no/none | ✓ no/none | ✓ no/none | ✓ no/none | ✓ no/none | model |
| Swiss German (4, 19, 52) | 52 | yes/substrate | ✗ no/none | ✗ no/none | ✗ no/none | ✗ no/none | model |

v3 needs_clarification errors on fresh60: 28 (items 2 [yes/substrate → no/none, model], 4 [yes/product_code → no/none, model], 8 [yes/buildup_mm → no/none, model], 9 [yes/membrane → no/none, model], 11 [yes/product_code → no/none, model], 15 [yes/substrate → no/none, model], 20 [yes/substrate → no/none, model], 22 [yes/buildup_mm → no/none, model], 23 [yes/buildup_mm → no/none, model], 24 [yes/membrane → no/none, model], 27 [yes/membrane → no/none, model], 28 [no/none → yes/product_code, model], 31 [yes/buildup_mm → no/none, model], 33 [yes/substrate → no/none, model], 34 [yes/product_code → no/none, model], 35 [yes/substrate → no/none, model], 40 [yes/membrane → no/none, model], 41 [yes/product_code → no/none, model], 42 [yes/buildup_mm → no/none, model], 43 [yes/substrate → no/none, model], 47 [yes/product_code → no/none, model], 49 [yes/substrate → no/none, model], 51 [yes/buildup_mm → no/none, model], 52 [yes/substrate → no/none, model], 54 [yes/membrane → no/none, model], 56 [yes/membrane → no/none, model], 57 [yes/buildup_mm → no/none, model], 60 [yes/membrane → no/none, model]).

**Gate (4674b08)**

| criterion | value | pass |
|---|---|---|
| needs_clarification acc on fresh60 ≥ 0.95 | 0.533 | no |
| needs_clarification acc on gold ≥ 0.949 | 0.975 | yes |
| beats the rule router on fresh60 | 0.533 vs 0.517 | yes |
| needs_clarification ECE ≤ 0.05 (fresh60) | 0.471 (gold 0.015) | no |

**Result: FAIL: Reflex stays an experiment, no wiring. Failed: nc_fresh60_ge_0.95, nc_ece_fresh60_le_0.05.** Numbers: `reflex_v3_fresh60.json`.

### v3 on fresh60: reproducibility check via `train_v3 --predict` (no change to the model, no re-tuning)

Re-scored with the CLI `uv run python -m helix_ai.reflex.train_v3 --predict` on the same frozen model (reflex_v3.joblib
sha256 c3cca775…, fb34486) and the same fresh60 file (sha256 abee657c…, labels final: item 41 yes/product_code,
item 42 yes/buildup_mm). Predictions are deterministic; every number is identical to the first evaluation (d2db0c6).

| gate criterion (4674b08) | v3 | rule router (same 60) | pass |
|---|---|---|---|
| needs_clarification acc on fresh60 ≥ 0.95 | 0.533 | 0.517 | **FAIL** |
| needs_clarification acc on gold ≥ 0.949 | 0.975 | 0.899 | PASS |
| beats the rule router on fresh60 | 0.533 vs 0.517 | – | PASS |
| needs_clarification ECE ≤ 0.05 (fresh60) | 0.471 | – (no confidences) | **FAIL** |

missing_slot on fresh60 (reported, not gated): v3 0.533, rule router 0.517. yes-recall: v3 0.07, rule router 0.03;
yes-precision: v3 0.67, rule router 0.50.

**Result unchanged: v3 FAIL. Reflex stays an experiment, not wired.**
