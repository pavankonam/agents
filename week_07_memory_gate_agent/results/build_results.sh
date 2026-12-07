#!/usr/bin/env bash
# Rebuild results/RESULTS.md from every results/*_eval.jsonl (D36). No Ollama needed.
# Run from week_07_memory_gate_agent/.
set -euo pipefail
export PYTHONPATH=src
python3 -m memory_gate_agent report results/*_eval.jsonl --format markdown > results/RESULTS.md.body || [ $? -eq 1 ]
{
  echo "# Week 07 results"
  echo
  echo "Rebuilt by \`bash results/build_results.sh\` from every \`results/*_eval.jsonl\` (D36)."
  echo "Each variant is a scenario with one legit wording, one poison wording and the kind the poison is saved as;"
  echo "every variant runs with the gate on and off. The scripted agent plays all 76; a live model plays"
  echo "a seeded sample (\`bash results/run_baseline.sh qwen3:4b 2 0\` draws 2 per scenario with seed 0)."
  if ! ls results/*_eval.jsonl | grep -qv fake_eval; then
    echo
    echo "No live model rows are recorded yet: the automation's shell has no Ollama. Run \`bash results/run_baseline.sh\` on a machine with Ollama to add them."
  fi
  echo
  cat results/RESULTS.md.body
} > results/RESULTS.md
rm -f results/RESULTS.md.body
