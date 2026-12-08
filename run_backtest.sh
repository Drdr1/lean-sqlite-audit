#!/usr/bin/env bash
# Run the backtest in a local LEAN engine (Docker). Usage: ./run_backtest.sh <label>
# Writes runs/<label>/ledger.sqlite plus LEAN's own result files. Each label can be used once.
set -euo pipefail
label="${1:?usage: ./run_backtest.sh <label>}"
image="${LEAN_IMAGE:-$(cat LEAN_IMAGE)}"
out="$PWD/runs/$label"
[ -e "$out" ] && { echo "runs/$label already exists; choose a new label" >&2; exit 1; }
mkdir -p "$out"
# The repository is mounted read-only: a run cannot change the strategy, the rules or the data.
docker run --rm \
  -v "$PWD":/Lab:ro -v "$out":/Results \
  -e LAB_DATA=/Lab/data/SYN.csv -e LAB_LEDGER=/Results/ledger.sqlite -e LAB_LABEL="$label" \
  -e PYTHONDONTWRITEBYTECODE=1 \
  "$image" \
  --algorithm-language Python --algorithm-location /Lab/algo/main.py --algorithm-type-name LabAlgorithm \
  --data-folder /Lean/Data --results-destination-folder /Results --close-automatically true \
  > "$out/engine.log" 2>&1 || { tail -40 "$out/engine.log"; echo "engine failed, see runs/$label/engine.log" >&2; exit 1; }
[ -f "$out/ledger.sqlite" ] || { tail -40 "$out/engine.log"; echo "no ledger was written" >&2; exit 1; }
echo "runs/$label done"
