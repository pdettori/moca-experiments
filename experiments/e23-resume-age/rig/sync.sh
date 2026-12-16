#!/usr/bin/env bash
# experiments/e23-resume-age/rig/sync.sh -- stage the committed E15, E17, E20, E21, E19, E22 and E23 trees on the metal rig
# (laptop side, as E19's sync.sh): /srv/e15/src/{e15,e17,e20,e21,e19,e22,e23} and /srv/e15/src/COMMIT.
# RIG_IP from the environment (or E20_RIG_HOST); the key is E20_RIG_KEY (default ~/.ssh/id_ed25519).
set -euo pipefail
K=${E20_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=${E20_RIG_HOST:-ubuntu@${RIG_IP:?set RIG_IP, or E20_RIG_HOST for another host}}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$W"
T=(e15-session-density:e15 e17-lease:e17 e20-pmem-dax-rootfs:e20 e21-fpr-order:e21 e19-pause-reclaim:e19 e22-restart-cost:e22 e23-resume-age:e23)
for t in "${T[@]}"; do [ -d "experiments/${t%%:*}/rig" ] || { echo "sync.sh: no experiments/${t%%:*}/rig in this tree" >&2; exit 1; }; done
! git status --porcelain -- experiments | grep -qv '^??' || { echo "sync.sh: uncommitted changes under experiments/" >&2; exit 1; }
X=(--exclude results/ --exclude 'predictions*.json' --exclude __pycache__ --exclude .pytest_cache)
$S "$H" 'mkdir -p /srv/e15/src/e15 /srv/e15/src/e17 /srv/e15/src/e20 /srv/e15/src/e21 /srv/e15/src/e19 /srv/e15/src/e22 /srv/e15/src/e23'
for t in "${T[@]}"; do rsync -a --delete "${X[@]}" -e "$S" "experiments/${t%%:*}/" "$H:/srv/e15/src/${t##*:}/"; done
rsync -a -e "$S" experiments/e15-session-density/results/metal/library.json "$H:/srv/e15/src/e15/commands/library.json"
git rev-parse HEAD | $S "$H" 'cat > /srv/e15/src/COMMIT'
$S "$H" 'cat /srv/e15/src/COMMIT; sha256sum /srv/e15/src/e17/workload/library.json /srv/e15/corpora/pycache/corpus.jsonl; ls /srv/e15/corpora/default/'
