#!/usr/bin/env bash
# Generic batch run.
#   TICKETS=data/tickets_dev.jsonl OUT=traces_dev.jsonl LIMIT=20 bash scripts/run_batch.sh
set -euo pipefail

REPO_ROOT=${REPO_ROOT:-repos}
TICKETS=${TICKETS:-data/tickets_dev.jsonl}
OUT=${OUT:-traces.jsonl}
LIMIT=${LIMIT:-0}
BACKEND=${BACKEND:-openai}
BASE_URL=${BASE_URL:-http://localhost:8000/v1}
MODEL=${MODEL:-Qwen/Qwen2.5-Coder-14B-Instruct-AWQ}
JSON_MODE=${JSON_MODE:-schema}

META="${OUT%.jsonl}.meta.txt"
{
  echo "date: $(date -Is)"
  echo "host: $(hostname)"
  echo "gpu: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null | head -1 || echo unknown)"
  echo "model: $MODEL"
  echo "model_hash: ${MODEL_HASH:-unknown}"
  echo "model_quant: ${MODEL_QUANT:-unknown}"
  echo "backend: $BACKEND"
  echo "base_url: $BASE_URL"
  echo "tickets: $TICKETS"
  echo "limit: $LIMIT"
  echo "json_mode: $JSON_MODE"
} > "$META"

ARGS=(--tickets "$TICKETS" --repo-root "$REPO_ROOT" --out "$OUT"
      --backend "$BACKEND" --base-url "$BASE_URL" --model "$MODEL"
      --json-mode "$JSON_MODE" --model-hash "${MODEL_HASH:-unknown}"
      --model-quant "${MODEL_QUANT:-unknown}")
if [ "$LIMIT" != "0" ]; then ARGS+=(--limit "$LIMIT"); fi

python -m m2agent.cli "${ARGS[@]}" | tee "${OUT%.jsonl}.summary.json"
echo "meta written to $META"
