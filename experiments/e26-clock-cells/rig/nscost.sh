#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/nscost.sh [N] -- the host arm's per-Exec mount-namespace cost (bring-up, as root).
#
# Each e26-host Exec runs `unshare -m`, which copies every mount of the host's namespace, the rung's key overlays
# among them (one per session, mounted host-wide at seed time; lib.sh e26_host_seed). That cost grows with N in the
# host arm only. This times `unshare -m true` with no scratch overlay mounted, then with N (default 500) scratch
# overlays mounted, and prints one line:
#   nscost: unshare -m true: 0 overlays MS ms, N overlays MS ms (median of REPS)
# The scratch overlays (empty lower, one upper and work each) live under $E26_NSCOST_DIR (default
# /srv/e15/e26/nscost); they are recorded in the manifest with their undo before they are mounted, and unmounted and
# removed on exit. Exit 0 on a measurement, 1 when a mount or the timing fails.
# Settings: E26_NSCOST_DIR, E26_NSCOST_REPS (default 5), E24_MANIFEST (the rig manifest, ~/e15-manifest.md).
set -uo pipefail
N=${1:-500}
DIR=${E26_NSCOST_DIR:-/srv/e15/e26/nscost}
REPS=${E26_NSCOST_REPS:-5}
MANIFEST=${E24_MANIFEST:-$HOME/e15-manifest.md}
[[ "$N" =~ ^[1-9][0-9]*$ ]] || { echo "nscost: N must be a positive integer, not '$N'" >&2; exit 2; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
cleanup() {
  local d
  for d in "$DIR"/m/*; do if mountpoint -q "$d"; then umount "$d"; fi; done
  rm -rf "$DIR"
}
# ms: milliseconds of one `unshare -m true` (bash's EPOCHREALTIME)
ms() {
  local t0 t1
  t0=$EPOCHREALTIME # timing: the measurement itself, a real clock on purpose
  unshare -m true || return 1
  t1=$EPOCHREALTIME
  awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.2f\n", (b - a) * 1000 }'
}
median() {
  local i v=()
  for ((i = 0; i < REPS; i++)); do v+=("$(ms)") || return 1; done
  printf '%s\n' "${v[@]}" | sort -n | awk '{ a[NR] = $1 } END { print a[int((NR + 1) / 2)] }'
}
trap cleanup EXIT
# shellcheck disable=SC2016 # the UNDO's $d is its own loop variable, expanded when teardown.sh replays it
printf -- '- %s e26 nscost: %s scratch overlays mounted at %s/m/<i> (bring-up timing) | UNDO: for d in %s/m/*; do if mountpoint -q "$d"; then sudo -n umount "$d"; fi; done\n' \
  "$(utc)" "$N" "$DIR" "$DIR" >>"$MANIFEST" || { echo "nscost: cannot write the manifest $MANIFEST" >&2; exit 1; }
base=$(median) || { echo "nscost: unshare -m true failed" >&2; exit 1; }
mkdir -p "$DIR/lower" || exit 1
for ((i = 0; i < N; i++)); do
  if ! mkdir -p "$DIR/u/$i/upper" "$DIR/u/$i/work" "$DIR/m/$i" ||
    ! mount -t overlay overlay -o "lowerdir=$DIR/lower,upperdir=$DIR/u/$i/upper,workdir=$DIR/u/$i/work" "$DIR/m/$i"; then
    echo "nscost: overlay $i failed to mount" >&2
    exit 1
  fi
done
loaded=$(median) || { echo "nscost: unshare -m true failed with $N overlays" >&2; exit 1; }
echo "nscost: unshare -m true: 0 overlays $base ms, $N overlays $loaded ms (median of $REPS)"
cleanup
printf -- '- %s e26 nscost: the %s scratch overlays unmounted and %s removed\n' "$(utc)" "$N" "$DIR" >>"$MANIFEST"
