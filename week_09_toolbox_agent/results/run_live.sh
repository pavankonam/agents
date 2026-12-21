#!/usr/bin/env bash
# Record live eval rows with a local model and rebuild results/RESULTS.md (D33 to D35).
# Needs Ollama. Run from week_09_toolbox_agent/. Usage: bash results/run_live.sh [model] [seeds]
set -euo pipefail
export PYTHONPATH=src
model="${1:-qwen3:4b}"
seeds="${2:-20}"
python3 -B -m toolbox_agent eval --live --model "$model" --seeds "$seeds" --record "results/${model//[^A-Za-z0-9]/_}_eval.jsonl"
python3 -B -m toolbox_agent report results/*_eval.jsonl --format markdown --check --out results/RESULTS.md
