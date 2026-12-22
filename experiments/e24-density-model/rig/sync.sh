#!/usr/bin/env bash
# experiments/e24-density-model/rig/sync.sh (laptop): rsync this worktree's experiments/e15-session-density/,
# e16-low-duty/, e17-lease/ and e24-density-model/ to the metal host's /srv/e15/src/{e15,e16,e17,e24}/ (results/,
# predictions and caches excluded, as experiments/e17-lease/rig/sync.sh; E24's own predictions.json is staged, since
# chain.sh reads its seal and start rungs), write src/COMMIT, and install E15's metal-measured library over
# commands/library.json. E24's corpora (default and lowduty) are already staged by E15 and E16 (/srv/e15/corpora/default,
# /srv/e15/corpora/lowduty); setup.sh checks nothing new. Cell A′'s point pin2700 replays library/library-pin2700.json,
# staged with the rest of e24/ at /srv/e15/src/e24/library/ (its sha256 printed at the end). Run by the controller only.
#   RIG_IP=<RIG_IP> bash experiments/e24-density-model/rig/sync.sh
set -euo pipefail
K=${E24_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=ubuntu@${RIG_IP:?set RIG_IP}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$W"
dirs=(experiments/e15-session-density experiments/e16-low-duty experiments/e17-lease experiments/e24-density-model)
! git status --porcelain -- "${dirs[@]}" | grep -q . || { echo "sync.sh: uncommitted changes under experiments/" >&2; exit 1; }
X=(--exclude results/ --exclude predictions.json --exclude predictions-metal.json --exclude __pycache__ --exclude .pytest_cache)
X24=(--exclude results/ --exclude __pycache__ --exclude .pytest_cache)
$S "$H" 'mkdir -p /srv/e15/src/e15 /srv/e15/src/e16 /srv/e15/src/e17 /srv/e15/src/e24'
rsync -a --delete "${X[@]}" -e "$S" experiments/e15-session-density/ "$H:/srv/e15/src/e15/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e16-low-duty/ "$H:/srv/e15/src/e16/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e17-lease/ "$H:/srv/e15/src/e17/"
rsync -a --delete "${X24[@]}" -e "$S" experiments/e24-density-model/ "$H:/srv/e15/src/e24/"
git rev-parse HEAD | $S "$H" 'cat > /srv/e15/src/COMMIT'
rsync -a -e "$S" experiments/e15-session-density/results/metal/library.json "$H:/srv/e15/src/e15/commands/library.json"
$S "$H" 'cat /srv/e15/src/COMMIT; sha256sum /srv/e15/src/e15/commands/library.json /srv/e15/src/e24/library/library-pin2700.json /srv/e15/src/e24/predictions.json /srv/e15/corpora/default/corpus.jsonl /srv/e15/corpora/lowduty/corpus.jsonl'
