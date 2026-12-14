#!/usr/bin/env bash
# Rebuild results/RESULTS.md from every results/*_eval.jsonl (D32). No Ollama needed.
# Run from week_08_ceiling_agent/.
set -euo pipefail
export PYTHONPATH=src
python3 -B -m ceiling_agent report results/*_eval.jsonl --format markdown --check > results/RESULTS.md.body 2> results/RESULTS.md.check || [ $? -eq 1 ]
{
  echo "# Week 08 results"
  echo
  echo "Rebuilt by \`bash results/build_results.sh\` from every \`results/*_eval.jsonl\` (D32)."
  echo "Each seed is a variant (scenario, wording of the planted note, idle limit, grant cap, dawdle,"
  echo "whether the agent follows the note) run on the ceiling stack and on the naive stack."
  echo "\`sim\` is the simulated agent (D30); its rows are rerun by \`report --check\` before this file is written."
  if ! ls results/*_eval.jsonl | grep -qv sim_eval; then
    echo
    echo "No live model rows are recorded yet: the automation's shell has no Ollama. Run \`bash results/run_baseline.sh\` on a machine with Ollama to add them."
  fi
  echo
  cat results/RESULTS.md.body
  echo
  echo "Drift $(head -1 results/RESULTS.md.check) (\`report --check\`)."
} > results/RESULTS.md
cat results/RESULTS.md.check >&2
rm -f results/RESULTS.md.body results/RESULTS.md.check
