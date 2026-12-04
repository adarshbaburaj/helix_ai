#!/bin/sh
# First start: build parsed pages, registry and index from data/raw (mounted). Later starts reuse them.
set -e
D="${HELIX_DATA_DIR:-data}"
if [ ! -d "$D/raw" ]; then
  echo "data/raw not found: unzip the SFS dataset into ./data/raw on the host (it is mounted into the container)." >&2
  exit 1
fi
[ -f "$D/parsed/pages.jsonl" ] || python -m helix_ai.ingest.parse
[ -f "$D/registry.sqlite" ]    || python -m helix_ai.registry.extract
[ -f "$D/index/pages.sqlite" ] || python -m helix_ai.index.build
exec uvicorn helix_ai.api.main:app --host 0.0.0.0 --port 8000
