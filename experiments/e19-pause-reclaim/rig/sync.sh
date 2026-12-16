#!/usr/bin/env bash
# experiments/e19-pause-reclaim/rig/sync.sh -- stage the committed E15, E17, E20, E21 and E19 trees on the metal rig
# (laptop side, as E17's sync.sh): /srv/e15/src/{e15,e17,e20,e21,e19} and /srv/e15/src/COMMIT. The pycache corpora and
# wheels E17 staged stay where they are; their sha256 are printed so the run records them.
# RIG_IP from the environment (or E20_RIG_HOST); the key is E20_RIG_KEY (default ~/.ssh/id_ed25519).
set -euo pipefail
K=${E20_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=${E20_RIG_HOST:-ubuntu@${RIG_IP:?set RIG_IP, or E20_RIG_HOST for another host}}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$W"
! git status --porcelain -- experiments/e15-session-density experiments/e17-lease experiments/e20-pmem-dax-rootfs experiments/e21-fpr-order experiments/e19-pause-reclaim |
  grep -qv '^??' || { echo "sync.sh: uncommitted changes under experiments/" >&2; exit 1; }
X=(--exclude results/ --exclude 'predictions*.json' --exclude __pycache__ --exclude .pytest_cache)
$S "$H" 'mkdir -p /srv/e15/src/e15 /srv/e15/src/e17 /srv/e15/src/e20 /srv/e15/src/e21 /srv/e15/src/e19'
rsync -a --delete "${X[@]}" -e "$S" experiments/e15-session-density/ "$H:/srv/e15/src/e15/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e17-lease/ "$H:/srv/e15/src/e17/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e20-pmem-dax-rootfs/ "$H:/srv/e15/src/e20/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e21-fpr-order/ "$H:/srv/e15/src/e21/"
rsync -a --delete "${X[@]}" -e "$S" experiments/e19-pause-reclaim/ "$H:/srv/e15/src/e19/"
rsync -a -e "$S" experiments/e15-session-density/results/metal/library.json "$H:/srv/e15/src/e15/commands/library.json"
git rev-parse HEAD | $S "$H" 'cat > /srv/e15/src/COMMIT'
$S "$H" 'cat /srv/e15/src/COMMIT; sha256sum /srv/e15/src/e17/workload/library.json /srv/e15/corpora/pycache/corpus.jsonl; ls /srv/e15/wheels-pycache | wc -l'
