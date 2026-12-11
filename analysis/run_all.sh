#!/bin/bash
# Runs every analysis and writes its output to results/<name>.txt (figures and CSV files in results/).
set -e
cd "$(dirname "$0")/.."
mkdir -p results
for s in params footprint interrupt slowdown polling strategies methods; do
    echo "== $s"
    python3 analysis/$s.py > results/$s.txt
done
echo "done: results/"
