# Handover: state of helix_ai on Sat 5 Dec 2026, 06:30 CET

Read this first in a new session or after switching accounts, then CLAUDE.md and docs/SPEC.md.
**Latest full picture (09:05): `docs/system_overview.md`** (glasses runbook, architecture, all results, plan).
Deadline: submit on sprintd by **14:30** (target 14:00); pitch 15:00. Team tiktik (Adarsh Baburaj, Joel).

## 1. What a new session needs locally (not in git)

| Thing | Where | If missing |
|---|---|---|
| Gateway key and endpoints | `.env` (copy of `.env.example`, fill `LLM_API_KEY`) | ask Adarsh; never commit it |
| SFS documents | `data/raw/SFS_HackApertus_Basel_2026/` | unzip the SFS zip there; never commit |
| Parsed pages, registry, index | `data/parsed`, `data/registry.sqlite`, `data/index` | `uv run python -m helix_ai.ingest.parse && uv run python -m helix_ai.registry.extract && uv run python -m helix_ai.index.build` (Docker does this on first start) |
| BGE-M3 / reranker weights | `~/.cache/huggingface` | first run downloads them (`HF_HUB_OFFLINE=1` afterwards) |
| Benchmark answers, judged rows, RAG index | `data/benchmark_final/` | rerun: see §4 |
| Ladder rows | `data/ladder/rows.jsonl` | rerun: `uv run python -m helix_ai.eval.levels` |

Same machine, other account: all of the above is already there; `git pull` and go.
Check before anything else: `uv run python -m helix_ai.preflight` (15 readiness checks) and `uv run pytest -q`.

## 2. Where things stand (main, all pushed)

- **Engine:** evidence-first pipeline; all five audit fixes in (false-premise lengths, "lieferbar" range lookup,
  FR/IT language detection, verifier phrase removal, wrong-substrate template). Registry `*` legend fix in.
- **Judge:** `eval/judge.py` v3 = v2 prompt (correct, verified extra facts do not lower the score; web shop / SAP
  pointer allowed) + code-side language cap (an answer in another language gets at most 1). Logged in
  `docs/prompt_changelog.json`.
- **Dev eval (judge v2/v3):** 17/20 fully correct, mean 1.80, 18/20 right outcome, 0 must-not-say.
- **Ladder** (`outputs/ladder_levels.md`, L3 + L4 on f584cf8): L4 hallucination 0 % dev / 3 % DBQ, right outcome
  95 % / 99 %. L5 (Reflex) not wired.
- **Final benchmark** (`outputs/benchmark_final.{md,json,png}`, `outputs/benchmark_final_timing.md`): helix vs
  70B alone vs standard RAG (LlamaIndex defaults); helix best on all quality metrics on dev and DBQ.
- **Report:** `technical_report.md` + `TeamName_Report.pdf` (6 pages, limit 6).
- **Comparison guide for another system:** `docs/benchmark_comparison.md`.
- **Speed fixes (07:15):** clarify ask-backs and range / membrane-named lookups now use templates (1a31b7f, a27ed02):
  DBQ LLM calls 26 → 11, L4 DBQ total 401 → 258 s (`outputs/benchmark_speed_fix.md`). A concise-answer prompt was
  tested and **rejected** (`outputs/concise_ab.md`). Dev on the committed engine: 17/20, 18/20 outcome, 0 must-not.
  The final benchmark table (e86d636) predates these fixes. Field demo build plan: `docs/FIELD_FASTEST_PATH.md`.

## 3. Still to do (in order)

1. **09:30 final test run** (the human says "run test"; never otherwise). It uses judge v3:
   `uv run python -m helix_ai.eval.run_eval --split test`
   This is the 2nd and last of the 2 allowed test runs.
2. **Add the test column to the benchmark** (L4 only, reads `outputs/eval_latest_test.json` if its run is 09:30
   or later), then commit the outputs:
   `uv run --with llama-index-core --with matplotlib python -m helix_ai.eval.benchmark_final --report`
3. **Batch the secret questions** as soon as the file arrives (about 1.5–3 min for 50 questions, worst case ~7 min):
   `uv run python -m helix_ai.eval.batch --in X.xlsx --out outputs/answers_tiktik.xlsx --concurrency 3`
   If the gateway is down: `HELIX_OFFLINE=1` (registry + templates only).
4. **Report final pass (~13:00):** test numbers, demo video link (`TODO: demo video link` in the header), rebuild and
   check ≤ 6 pages: `uv run --with markdown python docs/make_report_pdf.py`.
5. Optional: show `outputs/benchmark_final.json` in the dashboard Evaluation tab (`api/main.py` `/api/eval/latest`
   does not read it yet; needs one line there plus a UI panel).

## 4. Commands

| What | Command |
|---|---|
| API + dashboard | `uv run uvicorn helix_ai.api.main:app --reload` (web dev: `cd src/web && npm run dev`) |
| Docker | `cp .env.example .env` (fill key), `docker compose up --build` → http://localhost:8000 |
| Dev eval | `uv run python -m helix_ai.eval.run_eval --split dev` (append result to `docs/prompt_changelog.json`) |
| Ladder | `uv run python -m helix_ai.eval.levels [--levels L3,L4] [--rejudge] [--report-only]` |
| Final benchmark | `uv run --with llama-index-core --with matplotlib python -m helix_ai.eval.benchmark_final --run --judge --report` (resumable; `--timing` for the timing log only) |
| DBQ set | `uv run python -m helix_ai.eval.dbq` (full regen reshuffles; `--refresh DBQ-095` rebuilds single items) |
| Report PDF | `uv run --with markdown python docs/make_report_pdf.py` |

## 5. Rules that bite

- Never commit `data/`, `.env`, SFS text, embeddings, `registry.sqlite` or answer traces. Commit explicit paths
  (`git add <paths>`, never `-A`), `git pull --rebase --autostash` before pushing.
- Only Apertus writes answers; temperature 0; test split only when the human says "run test".
- Local files not to commit: `outputs/eval_*.md` from runs, `outputs/tmp_*.log`, `src/web/tsconfig.tsbuildinfo`.
  `outputs/ladder_rejudge.{json,md}` show local changes from a re-run; the committed version (bdfd97b) is correct:
  `git checkout -- outputs/ladder_rejudge.json outputs/ladder_rejudge.md`.
- Known limits: dev n = 20 (wide intervals); judge agrees with hand checks 6/10; the RAG baseline's right outcome is
  judge-decided; L5 Reflex is planned, not measured.
