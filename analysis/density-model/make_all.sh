#!/usr/bin/env bash
# Regenerate everything under out/ from a fetch_inputs.sh data directory: the fit, its report, the retrospective
# corpus-only checks, the warm-up check and the E24 planning runs (E15's calibrations standing in for E24's).
#   DMODEL_DATA=/path/to/data analysis/density-model/make_all.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
: "${DMODEL_DATA:?set DMODEL_DATA to the fetch_inputs.sh directory}"
export DMODEL_DATA
(cd schedule && go build -o schedule .)
C="$DMODEL_DATA/corpora/analysis/tracelab/data/corpora"
python3 -I fit.py --reps 200
python3 -I report.py >/dev/null
mkdir -p out/predict-check out/planning
for arm in sbx resident-inf resident-300; do
  python3 -I predict.py --corpus "$C/default/corpus.jsonl.gz" --arm "$arm" --zeta-from "e15-metal/default/$arm" \
    --n 32,40,48,56,64,80,96,128,160,192 --members 12 --reps 50 --out "out/predict-check/e15-default-$arm.json"
done
python3 -I predict.py --corpus "$C/default/corpus.jsonl.gz" --arm sbx --zeta-from e17b/default/sbx \
  --n 56,64,80,96,128 --members 12 --reps 50 --out out/predict-check/e17b-sbx.json
python3 -I predict.py --corpus "$C/default/corpus.jsonl.gz" --arm ship-300 --zeta-from e17b/default/ship-300 \
  --n 80,96,128,160,192 --members 12 --reps 50 --out out/predict-check/e17b-ship-300.json
for arm in sbx resident-inf; do
  python3 -I predict.py --corpus "$DMODEL_DATA/lowduty/corpus.jsonl" --arm "$arm" --zeta-from "e16/lowduty/$arm" \
    --n 256,384,512,640,768,896,1024,1280,1536 --members 6 --reps 30 --out "out/predict-check/e16-$arm.json"
done
python3 -I warmup_check.py
for arm in sbx resident-inf resident-300 ship-300; do
  z="e15-metal/default/$arm"
  [ "$arm" != ship-300 ] || z=e17b/default/ship-300
  python3 -I predict.py --corpus "$C/long/corpus.jsonl.gz" --arm "$arm" --zeta-from "$z" --warmup 3600 \
    --n 64,80,96,128,160,192,256,320,384 --members 12 --reps 40 --out "out/planning/long-w3600-$arm.json"
done
