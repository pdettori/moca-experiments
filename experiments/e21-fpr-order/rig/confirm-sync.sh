#!/usr/bin/env bash
# experiments/e21-fpr-order/rig/confirm-sync.sh [--dry-run] -- stage the E21 confirmation's tooling on the rig
# (CONFIRM.md §2): sync.sh's e15 and e21 trees only. The e17 and e20 trees stay as the rig has them, since another
# experiment's branch may have changed them there (E19's vm_sampler.py), and nothing here changes either. --dry-run
# lists, by checksum, what would change, and changes nothing.
set -euo pipefail
K=${E20_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=${E20_RIG_HOST:-ubuntu@${RIG_IP:?set RIG_IP, or E20_RIG_HOST for another host}}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$W"
! grep -qv '^??' < <(git status --porcelain -- experiments/e15-session-density experiments/e21-fpr-order) ||
  { echo "confirm-sync.sh: uncommitted changes under experiments/" >&2; exit 1; }
X=(--exclude results/ --exclude 'predictions*.json' --exclude __pycache__ --exclude .pytest_cache)
D=()
[ "${1:-}" != --dry-run ] || D=(--dry-run --itemize-changes --checksum)
# commands/library.json is the metal library, as sync.sh stages it, not the tree's.
rsync -a --delete ${D[@]+"${D[@]}"} "${X[@]}" --exclude /commands/library.json -e "$S" experiments/e15-session-density/ "$H:/srv/e15/src/e15/"
rsync -a ${D[@]+"${D[@]}"} -e "$S" experiments/e15-session-density/results/metal/library.json "$H:/srv/e15/src/e15/commands/library.json"
rsync -a --delete ${D[@]+"${D[@]}"} "${X[@]}" -e "$S" experiments/e21-fpr-order/ "$H:/srv/e15/src/e21/"
[ "${1:-}" = --dry-run ] && exit 0
git rev-parse HEAD | $S "$H" 'cat > /srv/e15/src/COMMIT-e21c'
$S "$H" 'cat /srv/e15/src/COMMIT-e21c'
