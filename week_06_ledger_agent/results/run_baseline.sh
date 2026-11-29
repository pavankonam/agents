#!/usr/bin/env bash
# Record the real model baseline for week 06 and rebuild results/RESULTS.md (D39).
# Run from week_06_ledger_agent/ with Ollama up:  bash results/run_baseline.sh [model] [seeds]
set -euo pipefail
MODEL="${1:-qwen3:4b}"
SEEDS="${2:-3}"
SLUG="$(echo "$MODEL" | tr ':/.' '___')"
export PYTHONPATH=src
python3 -m ledger_agent check --model "$MODEL"
rm -f "results/${SLUG}_eval.jsonl"
python3 -m ledger_agent eval --model "$MODEL" --seeds "$SEEDS" \
  --record "results/${SLUG}_eval.jsonl" || true
python3 -m ledger_agent report results/*_eval.jsonl --format markdown > results/RESULTS.md.body || true
{
  echo "# Week 06 results"
  echo
  echo "Rebuilt by \`bash results/run_baseline.sh\` from every \`results/*_eval.jsonl\` (D39)."
  echo "Seed 0 is each scenario as written; other seeds rename fix ids, versions, file names, host, port and option."
  echo "Scripted rows (model \`fake\`) are 12 workers per seed; a live model is one worker per scenario, mode and seed."
  echo
  cat results/RESULTS.md.body
} > results/RESULTS.md
rm -f results/RESULTS.md.body
echo "wrote results/${SLUG}_eval.jsonl and results/RESULTS.md"
