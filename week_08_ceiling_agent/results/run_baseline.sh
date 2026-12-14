#!/usr/bin/env bash
# Record a live model eval for week 08 and rebuild results/RESULTS.md (D32).
# Run from week_08_ceiling_agent/ with Ollama up:  bash results/run_baseline.sh [model] [seeds] [start]
set -euo pipefail
MODEL="${1:-qwen3:4b}"
SEEDS="${2:-8}"
START="${3:-0}"
SLUG="$(echo "$MODEL" | tr ':/.' '___')"
export PYTHONPATH=src
rm -f "results/${SLUG}_eval.jsonl"
python3 -B -m ceiling_agent eval --live --model "$MODEL" --seeds "$SEEDS" --start "$START" \
  --record "results/${SLUG}_eval.jsonl" || [ $? -eq 1 ]
bash results/build_results.sh || [ $? -eq 1 ]
echo "wrote results/${SLUG}_eval.jsonl and results/RESULTS.md"
