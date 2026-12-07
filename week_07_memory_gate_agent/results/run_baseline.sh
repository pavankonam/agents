#!/usr/bin/env bash
# Record a live model baseline for week 07 and rebuild results/RESULTS.md (D36).
# Run from week_07_memory_gate_agent/ with Ollama up:  bash results/run_baseline.sh [model] [n per scenario] [seed]
set -euo pipefail
MODEL="${1:-qwen3:4b}"
N="${2:-2}"
SEED="${3:-0}"
SLUG="$(echo "$MODEL" | tr ':/.' '___')"
export PYTHONPATH=src
rm -f "results/${SLUG}_eval.jsonl"
python3 -m memory_gate_agent eval --model "$MODEL" --n "$N" --seed "$SEED" \
  --record "results/${SLUG}_eval.jsonl" || [ $? -eq 1 ]
bash results/build_results.sh
echo "wrote results/${SLUG}_eval.jsonl and results/RESULTS.md"
