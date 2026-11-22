#!/usr/bin/env bash
# Record the real model baseline for week 05 and rebuild results/RESULTS.md (D39).
# Run from week_05_exactly_once_agent/ with Ollama up:  bash results/run_baseline.sh [model] [seeds]
set -euo pipefail
MODEL="${1:-qwen3:4b}"
SEEDS="${2:-3}"
SLUG="$(echo "$MODEL" | tr ':/.' '___')"
export PYTHONPATH=src
python3 -m exactly_once check --model "$MODEL"
rm -f "results/${SLUG}_eval.jsonl"
python3 -m exactly_once eval --model "$MODEL" --seeds "$SEEDS" \
  --record "results/${SLUG}_eval.jsonl" || true
python3 -m exactly_once report results/*_eval.jsonl --markdown > results/RESULTS.md.body
{
  echo "# Week 05 results"
  echo
  echo "Rebuilt by \`bash results/run_baseline.sh\` from every \`results/*_eval.jsonl\` (D39)."
  echo "Seed 0 has no faults; every other seed draws a fault plan from \`scenario|seed\`."
  echo
  cat results/RESULTS.md.body
} > results/RESULTS.md
rm -f results/RESULTS.md.body
echo "wrote results/${SLUG}_eval.jsonl and results/RESULTS.md"
