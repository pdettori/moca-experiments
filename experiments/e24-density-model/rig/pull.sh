#!/usr/bin/env bash
# experiments/e24-density-model/rig/pull.sh (laptop): copy E24's rung directories and chain files from the metal host.
#   RIG_IP=<RIG_IP> bash experiments/e24-density-model/rig/pull.sh RAW_DIR
# RAW_DIR gets the full rung directories (calls, samples, worker logs: the next data-v* release's members) and the
# chain's own directory:
#   RAW_DIR/runs/{default,lowduty}/<arm>/...   the e24 arms and control (calibrations, smoke, ladders, seeds, control)
#   RAW_DIR/chain/                              /srv/e15/e24: seeds.json, per-call ladder.json and rows, logs, .done
# The repo gets the small files only (record.json, params.json, N1/baseline.json, ladder.json, e24-verdict.json,
# grace-rerun.json and the grace re-runs' symlinks; the chain's *.json, binaries.sha256 and capped-host.txt), under
# experiments/e24-density-model/results/ with the same relative paths, and the rig manifest. Token scan first.
set -euo pipefail
RAW=${1:?usage: pull.sh RAW_DIR}
K=${E24_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=ubuntu@${RIG_IP:?set RIG_IP}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RES=$W/experiments/e24-density-model/results
mkdir -p "$RAW/chain" "$RES"
for p in default lowduty; do
  for a in e24-resident e24-sbx e24-lease control; do
    if $S "$H" "test -d /srv/e15/runs/$p/$a"; then
      mkdir -p "$RAW/runs/$p/$a"
      rsync -a -e "$S" "$H:/srv/e15/runs/$p/$a/" "$RAW/runs/$p/$a/"
    fi
  done
done
rsync -a -e "$S" "$H:/srv/e15/e24/" "$RAW/chain/"
rsync -a -e "$S" "$H:e15-manifest.md" "$RES/e24-manifest.md"
# never copy anything that looks like a credential
if grep -rlE 'BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{20,}|MOCA_RELAY_EXEC_TOKEN=' "$RAW" "$RES/e24-manifest.md" 2>/dev/null; then
  echo "pull.sh: token-like content found (above); nothing copied into the repo" >&2
  exit 1
fi
(cd "$RAW" && find runs \( -name record.json -o -name params.json -o -name baseline.json -o -name ladder.json \
  -o -name e24-verdict.json -o -name grace-rerun.json -o -type l \) -print) |
  while read -r f; do
    mkdir -p "$RES/$(dirname "$f")"
    cp -pP "$RAW/$f" "$RES/$f"
  done
(cd "$RAW" && find chain \( -name '*.json' -o -name binaries.sha256 -o -name capped-host.txt \) -print) |
  while read -r f; do
    mkdir -p "$RES/$(dirname "$f")"
    cp -p "$RAW/$f" "$RES/$f"
  done
# the manifest names the host only as <RIG_IP>
sed -i.bak "s/${RIG_IP//./\\.}/<RIG_IP>/g" "$RES/e24-manifest.md" && rm -f "$RES/e24-manifest.md.bak"
echo "pulled into $RAW; small files under $RES"
