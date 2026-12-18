#!/usr/bin/env bash
# Download the raw archives the density model reads, verify each sha256 against data/MANIFEST.md, and unpack each
# into its own directory under $1 (the model's DMODEL_DATA). Then regenerate E16's lowduty corpus from the default
# one and check it against E16's record hash.
#   analysis/density-model/fetch_inputs.sh /path/to/data
set -euo pipefail
DATA="${1:?usage: fetch_inputs.sh DATA_DIR}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GH_REPO="${MOCA_EXPERIMENTS_REPO:-rossoctl/moca-experiments}"
mkdir -p "$DATA/dl"
fetch() { # name tag asset sha
  local name="$1" tag="$2" asset="$3" sha="$4"
  gh release download "$tag" -R "$GH_REPO" -p "$asset" -D "$DATA/dl" --clobber
  echo "$sha  $DATA/dl/$asset" | shasum -a 256 -c -
  mkdir -p "$DATA/$name"
  tar -xzf "$DATA/dl/$asset" -C "$DATA/$name"
}
fetch e15-metal data-v1 moca-experiments-e15-metal-raw.tar.gz 99cfe2d0692600d264ea52d8c5e24c7bfdd4147b01dc02207bd50bb7f7b7dacb
fetch e16-sbx data-v1 moca-experiments-e16-sbx-raw.tar.gz 3fc449e171882cf1eabd43c0006226387b4c91ad3938c812f410c5dc2a35df81
fetch e16-resident-inf data-v1 moca-experiments-e16-resident-inf-raw.tar.gz 01719466c3716608e9db65a2dff068dc7c9f6965ebbd336ab825283eae7eb311
fetch baseline data-v4 moca-experiments-baseline-raw.tar.gz cb878d9d4eca74189b2efc44413b586bb69813980b16f7ceb32f3923db6c223e
fetch e17b data-v5 moca-experiments-e17b-raw.tar.gz c594c171edc54cf6382ac1c222eddac35566eac551c7654651d1eb797bcf7cba
fetch corpora data-v2 moca-experiments-tracelab-corpora.tar.gz 5a9ab88b51a2493f73680edaa8a05fad8bb941c34bb1ea805db8eee649a5e5a7
mkdir -p "$DATA/lowduty"
python3 -I "$REPO_ROOT/experiments/e16-low-duty/extract/duty_band.py" \
  --in "$DATA/corpora/analysis/tracelab/data/corpora/default/corpus.jsonl.gz" --out "$DATA/lowduty" \
  --duty-min 0.01 --duty-max 0.02
echo "0790d748aff79df6fc0f60897b41bbaabb238131d6b1cafb84b6cffce36a0588  $DATA/lowduty/corpus.jsonl" | shasum -a 256 -c -
