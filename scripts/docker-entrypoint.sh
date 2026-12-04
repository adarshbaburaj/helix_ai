#!/bin/sh
# helix_ai container entrypoint.
# data/ is a mounted volume (never baked into the image). On first start, if the SFS documents are in
# data/raw but the derived artefacts are missing, build them: parse -> registry -> index. Later starts reuse them.
# Without data/raw the API still starts (degraded): /api/health answers and reports index=false.
set -e
D="${HELIX_DATA_DIR:-data}"
mkdir -p "$D" outputs

if [ -d "$D/raw" ] && [ -n "$(ls -A "$D/raw" 2>/dev/null)" ]; then
  [ -f "$D/parsed/pages.jsonl" ] || { echo "[helix] first start: parsing documents in $D/raw"; python -m helix_ai.ingest.parse; }
  [ -f "$D/registry.sqlite" ]    || { echo "[helix] first start: extracting the product registry (calls Apertus)"; python -m helix_ai.registry.extract; }
  [ -f "$D/index/pages.sqlite" ] || { echo "[helix] first start: building the search index"; python -m helix_ai.index.build; }
else
  echo "[helix] WARNING: $D/raw is missing or empty. Unzip the SFS dataset into ./data/raw on the host" >&2
  echo "[helix]          (it is mounted into the container) and restart. Starting the API without an index." >&2
fi

exec uvicorn helix_ai.api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
