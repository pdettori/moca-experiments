#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/sync.sh (laptop): stage E26 on the metal host.
#   1. runs E24's sync.sh (E15, E16, E17 and E24 to /srv/e15/src/{e15,e16,e17,e24}/, src/COMMIT, the metal library);
#   2. rsyncs experiments/e26-clock-cells/ to /srv/e15/src/e26/. Its predictions.json, the clock model and its
#      planned inputs, and the analysis code go too, because chain.sh reads the seal flags and start ranges from
#      predictions.json. Excluded: results/, caches and the test
#      fixtures, which only the laptop's tests use;
#   3. stages E15 metal's results/metal/compare_slowdown.py at /srv/e15/src/e15/results/metal/: E24's sync.sh excludes
#      results/, but E24's analysis loader (_reuse.py), which chain26.py and verdict.py load through _e24.py, needs it
#      (bring-up 2026-12-31 halted on its ImportError);
#   4. prints the staged commit and the sha256 of predictions.json and the clock model's fit.
# The clock model's replica runs (analysis/clock-model/README.md, "Before the seal") run on the laptop, which has the
# repo layout planned.py resolves; the corpora they need are copied back from the rig after bring-up. It refuses
# uncommitted changes under experiments/e26-clock-cells/, as E24's does for its directories. Run by the controller only:
#   RIG_IP=<RIG_IP> bash experiments/e26-clock-cells/rig/sync.sh
set -euo pipefail
K=${E24_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=ubuntu@${RIG_IP:?set RIG_IP}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$W"
! git status --porcelain -- experiments/e26-clock-cells | grep -q . ||
  { echo "sync.sh: uncommitted changes under experiments/e26-clock-cells" >&2; exit 1; }
bash experiments/e24-density-model/rig/sync.sh
X=(--exclude results/ --exclude __pycache__ --exclude .pytest_cache --exclude testdata/)
$S "$H" 'mkdir -p /srv/e15/src/e26 /srv/e15/e26'
rsync -a --delete "${X[@]}" -e "$S" experiments/e26-clock-cells/ "$H:/srv/e15/src/e26/"
$S "$H" 'mkdir -p /srv/e15/src/e15/results/metal'
rsync -a -e "$S" experiments/e15-session-density/results/metal/compare_slowdown.py "$H:/srv/e15/src/e15/results/metal/"
$S "$H" 'cat /srv/e15/src/COMMIT; sha256sum /srv/e15/src/e26/predictions.json /srv/e15/src/e26/analysis/clock-model/fit-params.json'
