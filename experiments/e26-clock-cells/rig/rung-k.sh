#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/rung-k.sh ARM N POINT -- E26's rung: E24's rung-grace.sh (rung.sh, then E15's grace-end
# re-run), then E15's unseeded rule (E15 rig/ladder.sh, kept by E24 and E26 SPEC §4.1): a record with unseeded sessions
# (record.json unseeded_sessions > 0: a slot ran past the K workspaces seeded per slot, and its later replays got an
# empty workspace) does not count; it is re-run once with K doubled (E15_K_MULT x 2, the same warm-up), and the re-run
# counts. Still unseeded with K doubled: a rig error (exit 1), as ladder.sh dies.
#   The first record moves to N<n>-<tag>-unseeded (an older one there moves aside to .prev-<UTC>); the re-run is
# N<n>-<tag>-k2; N<n>-<tag> becomes a relative symlink to it, so the chain's judge and verdict.py read the re-run (the
# names -unseeded and -k2 are not verdict.py's, so they are never read on their own). The re-run's directory gets
# k-rerun.json naming both. TA's e24-sbx N=192 seed 9 (2027-01-01: 2 unseeded sessions, 51 failed calls on their empty
# workspaces) is why: the chain ran rung.sh without ladder.sh's rule.
# Same arguments and environment as rung.sh (E15_TAG, E15_K_MULT, E15_WARMUP_S among it).
# E26_RUNG_GRACE replaces rung-grace.sh (a command line), E26_RUNS the runs tree (tests).
set -uo pipefail
[ $# -eq 3 ] || {
  echo "usage: rung-k.sh ARM N POINT" >&2
  exit 2
}
SRC=${E26_SRC:-/srv/e15/src}
GRACE=${E26_RUNG_GRACE:-bash $SRC/e24/rig/rung-grace.sh}
RUNS=${E26_RUNS:-${E15_ROOT:-/srv/e15}/runs}
tag=${E15_TAG:-}
d=$RUNS/$3/$1/N$2${tag:+-$tag}
unseeded() {
  python3 -c 'import json, sys; print(int(json.load(open(sys.argv[1] + "/record.json")).get("unseeded_sessions") or 0))' "$1"
}
# shellcheck disable=SC2086 # GRACE is a command line
$GRACE "$@" || exit $?
[ -f "$d/record.json" ] || exit 0 # the chain names the missing record as the rig error
u=$(unseeded "$d") || {
  echo "rung-k.sh: cannot read $d/record.json" >&2
  exit 1
}
[ "$u" = 0 ] && exit 0
km=$((${E15_K_MULT:-1} * 2))
rtag=${tag:+$tag-}k2
rd=$RUNS/$3/$1/N$2-$rtag
first=$d-unseeded
[ ! -e "$first" ] || mv "$first" "$first.prev-$(date -u +%Y%m%dT%H%M%SZ)"
mv "$d" "$first" || exit 1
echo "rung-k.sh: $d had $u unseeded session(s): kept as $first; re-running once with E15_K_MULT=$km (tag $rtag), which counts" >&2
# shellcheck disable=SC2086 # GRACE is a command line
env E15_TAG="$rtag" E15_K_MULT="$km" $GRACE "$@" || exit $?
[ -f "$rd/record.json" ] || {
  echo "rung-k.sh: no $rd/record.json after the K x2 re-run" >&2
  exit 1
}
u2=$(unseeded "$rd") || exit 1
[ "$u2" = 0 ] || {
  echo "rung-k.sh: $rd still has $u2 unseeded session(s) with K doubled: rig error" >&2
  exit 1
}
python3 - "$rd/k-rerun.json" "$first" "$rd" "$d" "$u" "$km" <<'PY' || exit 1
import json, sys
out, first, rerun, counted, u, km = sys.argv[1:7]
json.dump({"rule": "E15 ladder.sh's unseeded rule (E24 and E26 SPEC §4.1): a record with unseeded sessions is re-run "
                   "once with K doubled; the re-run counts, both are kept",
           "first_dir": first, "first_unseeded_sessions": int(u), "rerun_dir": rerun, "k_mult": int(km),
           "counted_as": counted}, open(out, "w"), indent=2)
PY
ln -s "$(basename "$rd")" "$d"
