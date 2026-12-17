#!/usr/bin/env bash
# experiments/e24-density-model/rig/pull.sh (laptop): copy E24's rung directories from the metal host.
#   RIG_IP=<RIG_IP> bash experiments/e24-density-model/rig/pull.sh RAW_DIR
# RAW_DIR gets the full rung directories (calls, samples, worker logs: the next data-v* release's members):
#   RAW_DIR/runs/long/<arm>/...      the long point (calibration, later the ladders)
#   RAW_DIR/runs/default/<arm>/N8-e24smoke  the bring-up smoke rungs
# The repo gets the small files only (record.json, params.json, N1/baseline.json, ladder.json), under
# experiments/e24-density-model/results/ with the same relative paths, and the rig manifest. Token scan first.
set -euo pipefail
RAW=${1:?usage: pull.sh RAW_DIR}
K=${E24_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=ubuntu@${RIG_IP:?set RIG_IP}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RES=$W/experiments/e24-density-model/results
mkdir -p "$RAW/runs/long" "$RAW/runs/default" "$RES"
rsync -a -e "$S" "$H:/srv/e15/runs/long/" "$RAW/runs/long/"
for a in sbx resident-inf resident-300 ship-300; do
  $S "$H" "test -d /srv/e15/runs/default/$a/N8-e24smoke" &&
    rsync -a -e "$S" "$H:/srv/e15/runs/default/$a/N8-e24smoke" "$RAW/runs/default/$a/"
done
rsync -a -e "$S" "$H:e24-manifest.md" "$RES/e24-manifest.md"
# never copy anything that looks like a credential
if grep -rlE 'BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{20,}|MOCA_RELAY_EXEC_TOKEN=' "$RAW" "$RES/e24-manifest.md" 2>/dev/null; then
  echo "pull.sh: token-like content found (above); nothing copied into the repo" >&2
  exit 1
fi
(cd "$RAW" && find runs \( -name record.json -o -name params.json -o -name baseline.json -o -name ladder.json \) -print) |
  while read -r f; do
    mkdir -p "$RES/$(dirname "$f")"
    cp -p "$RAW/$f" "$RES/$f"
  done
# the manifest names the host only as <RIG_IP>
sed -i.bak "s/${RIG_IP//./\\.}/<RIG_IP>/g" "$RES/e24-manifest.md" && rm -f "$RES/e24-manifest.md.bak"
echo "pulled into $RAW; small files under $RES"
