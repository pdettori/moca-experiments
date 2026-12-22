#!/usr/bin/env bash
# experiments/e24-density-model/rig/ap-restore-default.sh [--dry-run] -- one-off: put the default point back as cell A
# left it, after the stopped A′ run of 2026-12-22 (SPEC §6, revision 2026-12-22b; ruling R31).
#
# Run by the controller only, once, after sync.sh, before the new Ap (which runs at its own point pin2700 and never
# touches the default point), from the staged copy:
#   bash /srv/e15/src/e24/rig/ap-restore-default.sh --dry-run    # the plan only, nothing changed
#   bash /srv/e15/src/e24/rig/ap-restore-default.sh
#
# What the stopped run left (it ran chain.sh Ap at the default point: baseline.sh default ARM, pinned):
#   - baseline.sh removes $RUNS/default/ARM/N1/baseline.json first, the live N = 1 baseline rung.sh judges every N > 1
#     rung on (its library, driver, corpus and point_sig must match); chain.sh marks it live in
#     $OUT/baseline-default-ARM.live only once it is guard-checked (removed while it runs). e24-resident's was replaced
#     by the pinned one (live "pinned"); e24-sbx's was removed and its marker too (its calibration had started).
#   - rung.sh moves an existing rung directory aside to <dir>.prev-<utc> before it writes the new one: cell A's N = 1
#     calibration seeds and class probes (N1-s<k>, N1-probe-<class>) became N1-*.prev-20261222T<hhmmss>Z, and the pinned
#     ones took their names. Older .prev directories (2026-12-20's, from earlier calibrations) are not cell A's.
#   - $OUT/Ap-* files: the stopped run's steps, logs and baseline copy (Ap-default-*, Ap-turbo.log).
#   cal-full's copy of each arm's cell A baseline, $OUT/cal-full-default-ARM-baseline.json, is intact; "live full" is
#   that file at N1/baseline.json and "full" in the marker (chain.sh need_live, rung.sh's stale check).
#
# For each of e24-resident, e24-sbx and e24-lease, in $RUNS/default/ARM:
#   1. every N1-s<k>/N1-probe-<class>.prev-20261222T* directory goes back under its name; what holds that name now (the
#      stopped run's) is moved aside to <name>.ap-stopped-<ts>. A name with two 2026-12-22 .prevs is refused. Any other
#      .prev (another day) is never touched.
#   2. a calibration directory that is not cell A's (not listed in cal-full's baseline copy) and has no 2026-12-22
#      .prev, written on 2026-12-22 (its mtime, UTC) or listed in the stopped run's baseline copy
#      $OUT/Ap-default-ARM-baseline.json (a seed beyond cell A's), is moved aside to <name>.ap-stopped-<ts>.
#   3. N1/baseline.json, when it is not byte-identical to the cal-full copy: moved aside to
#      baseline.json.ap-stopped-<ts> (when present), the cal-full copy put in its place (cp -p) and verified by sha256;
#      the live marker set to full.
# Then the $OUT/Ap-* files that are not the new Ap's (Ap-pin2700-*, Ap-e24-*) go to $OUT/ap-stopped-<ts>/.
# Afterwards (also when there is nothing to do) it verifies: each arm's N1/baseline.json has the cal-full copy's
# sha256, its marker says full, every calibration directory the cal-full copy lists is in place, and no 2026-12-22 .prev
# is left.
#
# Refused (exit 2, nothing changed) when: a chain, rung, ladder, baseline, class probe, info or measure run is running
# (ps); the clock is pinned (turbo.sh status shows policy0 scaling_min_freq = scaling_max_freq, or turbo.sh's pin record
# e24-pin.prev exists); a cal-full copy is missing; a live marker says anything but full, pinned or nothing (a later
# stage calibrated that arm: not the stopped run's state); a marker says full while N1/baseline.json is not the cal-full
# copy; or a calibration directory cal-full lists is missing with no 2026-12-22 .prev to restore it from.
# Idempotent: a second run finds nothing to do, says so and verifies. The undo of every change is
# $OUT/ap-stopped-<ts>/undo.sh (written before the first change, the changes in reverse), named in one line of E24's
# manifest (~/e24-manifest.md, as info.sh's; teardown.sh never replays it: a data restore, not a host change).
#
# Output: "E24 restore ..." lines. Exit 0 done or nothing to do, 1 a failed step or a failed verification, 2 refused or
# usage. Test hooks: E24_OUT E24_RUNS E24_MANIFEST E24_STATE_DIR (turbo.sh's, default $HOME) the paths; E24_TURBO and
# E24_PS (default ps -eo args) the commands.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT=${E24_OUT:-/srv/e15/e24}
RUNS=${E24_RUNS:-/srv/e15/runs}
MANIFEST=${E24_MANIFEST:-$HOME/e24-manifest.md}
PIN_STATE=${E24_STATE_DIR:-$HOME}/e24-pin.prev
TURBO=${E24_TURBO:-bash $HERE/turbo.sh}
PS=${E24_PS:-ps -eo args}
DAY=20261222 # the stopped run's day: its rung.sh renames are .prev-20261222T<hhmmss>Z
ARMS3=(e24-resident e24-sbx e24-lease)

say() { echo "E24 restore $*"; }
refuse() {
  say "REFUSED: $*"
  exit 2
}
DRY=0
case "${1:-}" in
"") ;;
--dry-run) DRY=1 ;;
*)
  echo "usage: ap-restore-default.sh [--dry-run]" >&2
  exit 2
  ;;
esac
[ $# -le 1 ] || {
  echo "usage: ap-restore-default.sh [--dry-run]" >&2
  exit 2
}

# --- refusals ---------------------------------------------------------------------------------------------------------
# shellcheck disable=SC2009 # pgrep -f would match a caller's bash -c (as measure-pin.sh)
RUNNING='[c]hain\.sh|[r]ung\.sh|[r]ung-grace\.sh|[l]adder\.sh|[b]aseline\.sh|[c]lassprobe\.sh|[i]nfo\.sh'
RUNNING+='|[m]easure-pin\.sh|[m]easure_library\.sh'
busy=$($PS 2>/dev/null | grep -E "$RUNNING" | grep -v 'bash -c' | head -3 | tr '\n' ';')
[ -z "$busy" ] || refuse "a run is running ($busy): wait for it, the restore runs on an idle rig"
st=$($TURBO status 2>&1) || refuse "turbo.sh status failed ($(echo "$st" | tail -1)): the clock cannot be checked"
pmin=$(awk '$1 == "scaling_min_freq" { print $2 }' <<<"$st")
pmax=$(awk '$1 == "scaling_max_freq" { print $2 }' <<<"$st")
[[ "$pmin $pmax" =~ ^[0-9]+\ [0-9]+$ ]] ||
  refuse "turbo.sh status shows no policy0 scaling_min_freq/scaling_max_freq ('$pmin' '$pmax'): the clock cannot" \
    "be checked"
[ "$pmin" != "$pmax" ] ||
  refuse "the clock is pinned (policy0 scaling_min_freq = scaling_max_freq = $pmin): turbo.sh unpin first"
[ ! -e "$PIN_STATE" ] || refuse "turbo.sh's pin record $PIN_STATE exists (a pin not released): turbo.sh unpin first"

# --- the plan ---------------------------------------------------------------------------------------------------------
TS=$(date -u +%Y%m%dT%H%M%SZ)
ASIDE=$OUT/ap-stopped-$TS
# Lines: "mv<TAB>SRC<TAB>DST<TAB>WHY", "cp<TAB>SRC<TAB>DST<TAB>SHA256", "live<TAB>FILE<TAB>OLD<TAB>NEW" (OLD "-" when
# missing), "refuse<TAB>WHY"; then "ok<TAB>ARM<TAB>SHA256<TAB>DIRS" per arm for the verification.
plan=$(python3 - "$RUNS" "$OUT" "$DAY" "$TS" "$ASIDE" "${ARMS3[@]}" <<'PY'
import datetime, hashlib, json, os, re, sys

runs, out, day, ts, aside = sys.argv[1:6]
arms = sys.argv[6:]
lines = []
CAL = re.compile(r"^N1-(?:s[0-9]+|probe-[A-Za-z0-9_-]+)$")
PREV = re.compile(r"^(N1-(?:s[0-9]+|probe-[A-Za-z0-9_-]+))\.prev-([0-9]{8})T[0-9]{6}Z$")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cal_names(p):
    """chainlib.py cal-dirs's list (seeds, skipped tags, probes) as directory names; [] when unreadable."""
    try:
        b = json.load(open(p))
    except (OSError, ValueError):
        return []
    ds = [r["dir"] for r in (b.get("runs") or []) + (b.get("evaluable") or []) if isinstance(r, dict) and r.get("dir")]
    ds += ["N1-%s" % s["tag"] for s in b.get("skipped") or [] if isinstance(s, dict) and s.get("tag")]
    ds += [r["dir"] for r in b.get("probe_runs") or [] if isinstance(r, dict) and r.get("dir")]
    return sorted({os.path.basename(d.rstrip("/")) for d in ds})


def mday(p):
    return datetime.datetime.fromtimestamp(os.stat(p).st_mtime, datetime.timezone.utc).strftime("%Y%m%d")


def emit(*f):
    lines.append("\t".join(f))


for arm in arms:
    ad = os.path.join(runs, "default", arm)
    cal = os.path.join(out, "cal-full-default-%s-baseline.json" % arm)
    if not os.path.isfile(cal):
        emit("refuse", "no cal-full copy %s: cell A's %s baseline cannot be restored" % (cal, arm))
        continue
    cal_sha, cell_a = sha(cal), cal_names(cal)
    if not cell_a:
        emit("refuse", "%s lists no calibration directory (not a baseline.json?)" % cal)
        continue
    stopped = set(cal_names(os.path.join(out, "Ap-default-%s-baseline.json" % arm)))
    names = sorted(os.listdir(ad)) if os.path.isdir(ad) else []
    prevs = {}
    for n in names:
        m = PREV.match(n)
        if m and m.group(2) == day and os.path.isdir(os.path.join(ad, n)):
            prevs.setdefault(m.group(1), []).append(n)
    for x, ps in sorted(prevs.items()):
        if len(ps) > 1:
            emit("refuse", "%s/%s has %d .prev-%s directories (%s): which is cell A's is for the user to rule" %
                 (ad, x, len(ps), day, " ".join(ps)))
            continue
        if os.path.lexists(os.path.join(ad, x)):
            emit("mv", os.path.join(ad, x), os.path.join(ad, "%s.ap-stopped-%s" % (x, ts)), "the stopped run's")
        emit("mv", os.path.join(ad, ps[0]), os.path.join(ad, x), "back under its name")
    for n in names:
        if CAL.match(n) and n not in prevs and n not in cell_a and os.path.isdir(os.path.join(ad, n)) and \
                (mday(os.path.join(ad, n)) == day or n in stopped):
            emit("mv", os.path.join(ad, n), os.path.join(ad, "%s.ap-stopped-%s" % (n, ts)),
                 "the stopped run's, not cell A's")
    for x in cell_a:
        if x not in prevs and not os.path.isdir(os.path.join(ad, x)):
            emit("refuse", "cell A's calibration directory %s/%s (listed in %s) is missing and has no .prev-%s" %
                 (ad, x, cal, day))
    livef = os.path.join(out, "baseline-default-%s.live" % arm)
    live = open(livef).read().strip() if os.path.isfile(livef) else None
    if live not in (None, "full", "pinned"):
        emit("refuse", "%s says '%s': a later stage calibrated %s, this is not the stopped run's state" %
             (livef, live, arm))
        continue
    b = os.path.join(ad, "N1", "baseline.json")
    same = os.path.isfile(b) and sha(b) == cal_sha
    if live == "full" and not same:
        emit("refuse", "%s says full but %s is not the cal-full copy %s" % (livef, b, cal))
        continue
    if not same:
        if os.path.lexists(b):
            emit("mv", b, "%s.ap-stopped-%s" % (b, ts), "the stopped run's N = 1 baseline")
        emit("cp", cal, b, cal_sha)
    if live != "full":
        emit("live", livef, live or "-", "full")
    emit("ok", arm, cal_sha, " ".join(cell_a))
if os.path.isdir(out):
    for n in sorted(os.listdir(out)):
        if n.startswith("Ap-") and not n.startswith(("Ap-pin2700-", "Ap-e24-")):
            emit("mv", os.path.join(out, n), os.path.join(aside, n), "the stopped run's chain file")
print("\n".join(lines))
PY
) || refuse "the plan could not be computed (python3 failed)"

# verify: each arm's live baseline is the cal-full copy, its marker full, cell A's calibration dirs in place, no
# 2026-12-22 .prev left. 0 or 1.
verify() {
  local arm csha dirs d got bad=0 left
  while IFS=$'\t' read -r _ arm csha dirs; do
    got=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' \
      "$RUNS/default/$arm/N1/baseline.json" 2>/dev/null)
    [ "$got" = "$csha" ] || {
      say "$arm VERIFY FAILED: $RUNS/default/$arm/N1/baseline.json sha256 ${got:-missing}, the cal-full copy's $csha"
      bad=1
    }
    [ "$(cat "$OUT/baseline-default-$arm.live" 2>/dev/null)" = full ] || {
      say "$arm VERIFY FAILED: $OUT/baseline-default-$arm.live is not full"
      bad=1
    }
    for d in $dirs; do
      [ -d "$RUNS/default/$arm/$d" ] || {
        say "$arm VERIFY FAILED: cell A's $RUNS/default/$arm/$d is missing"
        bad=1
      }
    done
    left=$(cd "$RUNS/default/$arm" 2>/dev/null && find . -maxdepth 1 -name "N1-*.prev-${DAY}T*" | wc -l | tr -d ' ')
    [ "${left:-0}" = 0 ] || {
      say "$arm VERIFY FAILED: $left .prev-$DAY directories left in $RUNS/default/$arm"
      bad=1
    }
    [ "$bad" = 1 ] ||
      say "$arm verified: N1/baseline.json sha256 ${csha:0:16} (cal-full's), live full, cell A's $dirs in place"
  done < <(grep $'^ok\t' <<<"$plan")
  return "$bad"
}

if grep -q $'^refuse\t' <<<"$plan"; then
  grep $'^refuse\t' <<<"$plan" | cut -f2 | while read -r why; do say "REFUSED: $why"; done
  exit 2
fi
acts=$(grep -E $'^(mv|cp|live)\t' <<<"$plan")
if [ -z "$acts" ]; then
  say "nothing to do: the default point is as cell A left it"
  verify || exit 1
  exit 0
fi
while IFS=$'\t' read -r k a b c; do
  case "$k" in
  mv) say "PLAN mv $a -> $b ($c)" ;;
  cp) say "PLAN cp -p $a -> $b (sha256 ${c:0:16})" ;;
  live) say "PLAN live $a: ${b/#-/missing} -> $c" ;;
  esac
done <<<"$acts"
if [ "$DRY" = 1 ]; then
  say "dry run: $(grep -c . <<<"$acts") changes planned, nothing changed (aside: $ASIDE)"
  exit 0
fi

# --- the changes ------------------------------------------------------------------------------------------------------
mkdir -p "$ASIDE" || refuse "cannot create $ASIDE"
{
  echo "#!/usr/bin/env bash"
  echo "# undo of ap-restore-default.sh $TS: its changes in reverse (each only where it still applies)"
  awk '{ l[NR] = $0 } END { for (i = NR; i > 0; i--) print l[i] }' <<<"$acts"
} | while IFS=$'\t' read -r k a b c; do
  case "$k" in
  mv) printf '[ -e %q ] && [ ! -e %q ] && mv %q %q\n' "$b" "$a" "$b" "$a" ;;
  cp) printf 'rm -f %q\n' "$b" ;;
  live) if [ "$b" = - ]; then printf 'rm -f %q\n' "$a"; else printf 'echo %q >%q\n' "$b" "$a"; fi ;;
  *) echo "$k${a:+ $a}" ;;
  esac
done >"$ASIDE/undo.sh"
[ -f "$MANIFEST" ] || printf '# E24 manifest\n\n' >"$MANIFEST"
M_FMT='- %s e24 ap-restore-default.sh: the default point restored after the stopped A′ run (%s changes; aside %s)'
printf -- "$M_FMT | UNDO: bash %s\n" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(grep -c . <<<"$acts")" "$ASIDE" "$ASIDE/undo.sh" >>"$MANIFEST"
while IFS=$'\t' read -r k a b c; do
  case "$k" in
  mv)
    mv "$a" "$b" || {
      say "FAILED mv $a -> $b (undo: bash $ASIDE/undo.sh)"
      exit 1
    }
    say "mv $a -> $b ($c)"
    ;;
  cp)
    { mkdir -p "$(dirname "$b")" && cp -p "$a" "$b"; } || {
      say "FAILED cp -p $a -> $b (undo: bash $ASIDE/undo.sh)"
      exit 1
    }
    say "cp -p $a -> $b"
    ;;
  live)
    echo "$c" >"$a" || {
      say "FAILED writing $c to $a (undo: bash $ASIDE/undo.sh)"
      exit 1
    }
    say "live $a: ${b/#-/missing} -> $c"
    ;;
  esac
done <<<"$acts"
verify || {
  say "FAILED verification (undo: bash $ASIDE/undo.sh)"
  exit 1
}
say "done: $(grep -c . <<<"$acts") changes, undo bash $ASIDE/undo.sh (in $MANIFEST)"
