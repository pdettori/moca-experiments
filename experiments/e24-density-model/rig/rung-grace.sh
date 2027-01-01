#!/usr/bin/env bash
# experiments/e24-density-model/rig/rung-grace.sh ARM N POINT -- rung.sh with E15's grace-end re-run (SPEC §4.1; E15
# metal ruling 2026-11-06), as chain.sh passes it to ladder.sh in E15_RUNG (PLAN Task 10). Same arguments and environment
# as rung.sh (E15_TAG names the directory, N<n>[-<tag>], as ladder.sh's run_rung expects).
#
# After rung.sh, a counted record that failed only on grace-end cuts (experiments/e16-low-duty/rig/grace_artefact.py says
# "yes") is re-run once with E15_GRACE_S=900, tag <tag>-g900 (g900 for seed 1), and the re-run counts. Both records are
# kept: the first moves to N<n>[-<tag>]-g<its grace_s> (an older one there is moved aside to .prev-<UTC>), and N<n>[-<tag>]
# becomes a relative symlink to the re-run's directory, so ladder.sh's rig checks, repeat rule and judge.py read the
# re-run. The re-run's directory gets grace-rerun.json naming both. The re-run keeps the rest of the environment it was
# called with: E15_K_MULT and chain.sh's E15_WS_DELTA_MB (finding F1) among it.
# Not counted, so never re-run here: a record with unseeded sessions (ladder.sh re-runs it with K doubled) or with
# repeat_required on a rung that is not itself the repeat (ladder.sh repeats it); a record already at grace 900.
# Exit: rung.sh's exit on its failure or the re-run's; 1 when the record cannot be read; else 0.
# E24_RUNG replaces rung.sh (a command line), E24_GRACE_ARTEFACT the artefact check, E24_RUNS the runs tree (tests).
set -uo pipefail
[ $# -eq 3 ] || {
  echo "usage: rung-grace.sh ARM N POINT" >&2
  exit 2
}
SRC=${E24_SRC:-/srv/e15/src}
RUNG=${E24_RUNG:-bash $SRC/e15/rig/rung.sh}
GRACE_PY=${E24_GRACE_ARTEFACT:-$SRC/e16/rig/grace_artefact.py}
RUNS=${E24_RUNS:-${E15_ROOT:-/srv/e15}/runs}
tag=${E15_TAG:-}
base=N$2${tag:+-$tag}
d=$RUNS/$3/$1/$base
# shellcheck disable=SC2086 # RUNG is a command line
$RUNG "$@" || exit $?
[ -f "$d/record.json" ] || exit 0 # ladder.sh names the missing record as the rig error
why=$(python3 - "$d" "$tag" <<'PY'
import json, os, re, sys
d, tag = sys.argv[1:3]
r = json.load(open(os.path.join(d, "record.json")))
g = json.load(open(os.path.join(d, "params.json"))).get("grace_s")
if int(r.get("unseeded_sessions") or 0) > 0:
    print("unseeded")
elif r.get("repeat_required") is True and not re.search(r"(^|-)repeat(-k2)?(-s[0-9]+)?$", tag):  # E26 tags end in -s<seed>
    print("repeat")
elif not isinstance(g, int) or g >= 900:
    print("grace %s" % g)
else:
    print("counted %d" % g)
PY
) || {
  echo "rung-grace.sh: cannot read $d/record.json or params.json" >&2
  exit 1
}
[ "${why%% *}" = counted ] || exit 0
art=$(python3 "$GRACE_PY" "$d") || {
  echo "rung-grace.sh: $GRACE_PY failed on $d" >&2
  exit 1
}
[ "$art" = yes ] || exit 0
first=$d-g${why#counted }
rtag=${tag:+$tag-}g900
rd=$RUNS/$3/$1/N$2-$rtag
[ ! -e "$first" ] || mv "$first" "$first.prev-$(date -u +%Y%m%dT%H%M%SZ)"
mv "$d" "$first" || exit 1
echo "rung-grace.sh: $d failed only on grace-end cuts (grace_artefact.py): kept as $first; re-running once with E15_GRACE_S=900 (tag $rtag), which counts" >&2
# shellcheck disable=SC2086 # RUNG is a command line
env E15_TAG="$rtag" E15_GRACE_S=900 $RUNG "$@" || exit $?
[ -f "$rd/record.json" ] || {
  echo "rung-grace.sh: no $rd/record.json after the grace-900 re-run" >&2
  exit 1
}
python3 - "$rd/grace-rerun.json" "$first" "$rd" "$d" <<'PY' || exit 1
import json, sys
out, first, rerun, counted = sys.argv[1:5]
json.dump({"rule": "E15 metal ruling 2026-11-06 (SPEC §4.1): a counted record that failed only on grace-end cuts "
                   "(grace_artefact.py) is re-run once with E15_GRACE_S=900; the re-run counts, both are kept",
           "first_dir": first, "rerun_dir": rerun, "counted_as": counted}, open(out, "w"), indent=2)
PY
ln -s "$(basename "$rd")" "$d"
