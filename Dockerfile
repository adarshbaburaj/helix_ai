# helix_ai: one container = API + dashboard. SFS documents are mounted at runtime (./data), never baked in.
# Build-time network: PyPI, npm, Hugging Face (retrieval models). Runtime network: only LLM_BASE_URL (+ optional TTS host).

# ---- 1. dashboard (static bundle, no CDN) ----
FROM node:22-slim AS web
WORKDIR /web
COPY src/web/package.json src/web/package-lock.json ./
RUN npm ci
COPY src/web/ ./
RUN npm run build

# ---- 2. python runtime ----
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH \
    HF_HOME=/opt/hf PYTHONUNBUFFERED=1
WORKDIR /app

# CPU-only torch on Linux (pyproject [tool.uv.sources]) keeps the image ~3 GB smaller; retrieval runs fine on CPU.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --extra ml --no-dev

# Open-weights retrieval models, baked in so the container runs air-gapped.
RUN HF_HUB_OFFLINE=0 HF_HUB_DISABLE_XET=1 python -c "\
from huggingface_hub import snapshot_download as d; \
d('BAAI/bge-m3', allow_patterns=['*.json','*.txt','*.model','pytorch_model.bin','1_Pooling/*']); \
d('BAAI/bge-reranker-v2-m3', allow_patterns=['*.json','*.txt','*.model','model.safetensors'])"

COPY src/helix_ai ./src/helix_ai
COPY scripts ./scripts
COPY practice_set ./practice_set
COPY docs ./docs
RUN uv sync --frozen --extra ml --no-dev
COPY --from=web /web/dist ./src/web/dist

ENV HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HELIX_DATA_DIR=data
EXPOSE 8000
CMD ["sh", "scripts/docker-entrypoint.sh"]
