# Hack Apertus Basel — Challenge Partner: SFS

**Team tiktik** — Adarsh Baburaj, Joel

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions.
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## ⚡ helix_ai: SFS Product Knowledge Assistant

**Team tiktik:** Adarsh Baburaj, Joel · **Report:** [technical_report.md](technical_report.md) ([PDF](TeamName_Report.pdf)) · **Architecture:** [docs/architecture.svg](docs/architecture.svg)

**What it does**
1. Answers SFS flat-roof fastening questions (fasteners, sleeves, stress plates, tools) in DE/EN/FR/IT.
2. Every answer cites document, version and page in SFS format, and the dashboard shows the cited page with the row highlighted.
3. Numbers, material numbers and lengths come from a deterministic product registry or quoted evidence and are checked by code.
4. It says clearly when the documents do not contain the answer (price, EAN, wind-load design, untested values) and asks back when the question is ambiguous.
5. Every answer sentence is written by **Apertus v1.5** (70B / 8B); 62 % of questions are answered from verified registry templates without an LLM call.

### Where to put the SFS data

Download the SFS zip (link in [📂 SFS Dataset](#-sfs-dataset)) and unzip it into `data/raw/`, so that you get
`data/raw/SFS_HackApertus_Basel_2026/…`. `data/` is gitignored and is never copied into the Docker image: documents,
extracted text, the registry, embeddings and caches stay on your machine.

### Quick start: Docker (one container: API + dashboard)

```bash
cp .env.example .env              # fill LLM_API_KEY; LLM_NAME / LLM_BASE_URL / LLM_FAST_NAME are preset for the Keera gateway
docker compose build              # needs no SFS data; bakes in BGE-M3 + bge-reranker-v2-m3 (CPU)
docker compose up -d              # first start with data/raw present: parse → registry → index (one-off, can take a while)
docker compose logs -f helix      # watch the first-start build
curl http://localhost:8000/api/health   # {"ok": true, "index": true, ...}; index=false means data/raw was empty
open http://localhost:8000              # dashboard
```

Tested on 5 Dec 2026 from a clean checkout with no `data/` and no `.env`: `docker compose build` succeeds, the image contains
no `/app/data`, and `docker compose up -d` serves the dashboard on `/` and `{"ok": true, "index": false, …}` on
`/api/health`. The image is large (≈ 4.3 GB of baked-in retrieval models plus a 1.6 GB Python env; Docker reports
11.5 GB on disk), and the first build takes about 20 min, mostly the Hugging Face downloads.

Without `data/raw` the container still starts and `/api/health` answers with `"index": false`; add the data and run
`docker compose restart` to build the index. To rebuild from scratch, delete `data/parsed`, `data/registry.sqlite` and
`data/index`, then restart.

### Quick start: local (uv)

```bash
# prerequisites: Python 3.11+, uv, Node 22, the SFS zip unpacked into data/raw
cp .env.example .env                                         # fill LLM_API_KEY
uv sync --extra ml
uv run python scripts/smoke_gateway.py                       # checks the gateway, tells you LLM_JSON_MODE
uv run python -m helix_ai.preflight                          # end-to-end readiness check, exit 1 on FAIL (--no-llm: skip LLM)

uv run python -m helix_ai.ingest.parse                       # build once; all output goes to data/ (gitignored)
uv run python -m helix_ai.registry.extract
HF_HUB_OFFLINE=0 uv run python -m helix_ai.index.build      # downloads BGE-M3 + reranker on the first run

cd src/web && npm ci && npm run build && cd ../..
uv run uvicorn helix_ai.api.main:app --port 8000             # dashboard + API on http://localhost:8000
```

### Answer a question set (batch, what SFS scores)

The input is an xlsx with a column named like `Question` / `Frage` (optional `ID`). The output xlsx has a sheet
"Answers" (`ID | Question | Language | Answer | Sources | Confidence | Outcome | Response time (s)`) and a sheet
"Timing" (per-question time breakdown and answer path).

```bash
# local
uv run python -m helix_ai.eval.batch --in final_questions.xlsx --out answers_tiktik.xlsx --concurrency 3

# Docker: put the xlsx into ./outputs (mounted at /app/outputs); needs the index built by a first `docker compose up`
docker compose run --rm helix python -m helix_ai.eval.batch \
    --in outputs/final_questions.xlsx --out outputs/answers_tiktik.xlsx --concurrency 3
```

### Evaluate

```bash
uv run python -m helix_ai.eval.run_eval --split dev          # dev = training 10 + extra 10, Apertus-70B judge
uv run python -m helix_ai.eval.synth && uv run python -m helix_ai.eval.run_eval --split synthetic --no-judge
uv run python -m helix_ai.eval.bench_routing                 # routed vs 70B-only vs 8B-only
uv run python -m helix_ai.eval.ladder                        # → outputs/ladder.json, shown on the dashboard's Evaluation tab
uv run pytest -q
```

Configuration: every environment variable is listed with a comment in [.env.example](.env.example). Required:
`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_NAME` (70B), `LLM_FAST_NAME` (8B). Optional: a second Apertus endpoint
(`LLM_FALLBACK_*`, `LLM_DOWN_S`), `HELIX_OFFLINE=1` (no LLM calls; registry, templates and safety checks still answer),
`TTS_PROVIDER` (default `none`), and tuning flags (`LLM_JSON_MODE`, timeouts, `HELIX_ROUTING`, `HELIX_TEMPLATES`,
`LLM_CACHE_READ`, `HELIX_CITE_DETERMINISTIC`).

## 🎯 The Challenge

SFS Product Knowledge Assistant -
Trusted answers from technical product documentation

## 🔧 Resources & Tools

Check our resources & tools page for detailed information:
[Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Models           | URL                                      |
|------------------|------------------------------------------|
| Apertus v1.5 8B  | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B)  |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

## 📂 SFS Dataset

Download: **https://we.tl/t-kNrVE1Boqb4Vxx0g** (zip, 1.05 GB, 819 files; link valid until 10 Dec 2026)

- PDF, Word, Excel and PowerPoint documents in their original format; training videos are provided as transcripts (.txt/.srt).
- Personal and commercial data are blacked out in the documents.
- Read `DISCLAIMER_READ_FIRST.txt` in the zip before use: Hack Apertus use only, no other use without written approval of SFS Group Schweiz AG.
- **Do not commit the documents, extracted text or embeddings to your repository.** Link to this download instead.

### Workshop slides

`slides/SFS_Challenge_DeepDive_2026-12-04.pdf`: the SFS deep-dive deck from Friday (products, dataset walkthrough, gotchas, questions and judging).

### Practice set: training and test questions with golden answers

15 real questions in DE, EN, FR and IT, each with a golden answer, must-have facts, must-not-say facts and the source document + page. They include "not in the documents", out-of-scope and clarifying-question cases.

- `practice_set/SFS_training_set_10.xlsx` (+ `.jsonl`): 10 questions to build and tune your assistant
- `practice_set/SFS_test_set_5.xlsx` (+ `.jsonl`): 5 questions to test it; do not tune on them
- `practice_set/SFS_extra_training_set_10.xlsx` (+ `.jsonl`): 10 more real questions with answers reviewed as correct by SFS experts (no must-have facts or page references)

### Final assessment

SFS keeps a separate final question set that is not shared. At the end of the hackathon, when your bot is ready, you receive the final questions without answers. Run them through your bot and hand the answers (with sources and response time) back to the SFS mentor, who scores them for the final presentation.

## The structure

Keep the files and directories as shown below — don't rename or move them.

| Path | What it is |
| --- | --- |
| `README.md` | The submission requirements |
| `technical_report.md` | The deeper write-up: architecture, evaluation, limitations |
| `challenge_description.md` | Complete Challenge description incl. deliverables 
| `LICENSE` | Apache-2.0 |
| `src/` | Your code |

## Environment

- Include instructions for running the project in your technical report.
- Use the following environment variables:
```
LLM_NAME — name and version of the model
LLM_BASE_URL — endpoint base URL
LLM_API_KEY — your API key
```

## 📦 Submission Requirements & Deliverables

The submission must:
1. follow the template repo and include all prerequisite files and definitions
2. run end-to-end when judges try to run it

### Git repo (URL)
- Create your repo from this template (**Use this template**).
- Keep the layout as it is: don't rename or move its files.
- Set the repo to PUBLIC (Settings --> Collaborators --> Manage Visibility)
- Submit the URL of YOUR Git repo.

### Technical Report (pdf)
- Update [technical_report.md](technical_report.md) in this repository with all the details for your submission.
- Upload a pdf of your technical report to the root of the repo, named as `TeamName_Report.pdf`.
- Format: pdf, max. 6 pages w/o references
- Submit the pdf of the technical report.

### Demo video (URL)
- Max. 2 min demo video of your prototype
- Add the link to the **Demo** field at the top of [technical_report.md](technical_report.md)
- Submit the URL of the video.

### Pitch deck (pdf)
- Max. 10 slides

## Getting started

1. Click **Use this template** to create your own repository.

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions

## Support

### FAQ
💡 https://hackapertus.ch/faq

### Contact

💬 In case you have questions, join the conversation on Discord. Alternatively, send an email to “hello@hackapertus.ch”.
