#!/usr/bin/env bash
# experiments/e24-density-model/rig/chain.sh STAGE [ARM...] -- E24's run chain on the E15 metal host (PLAN Tasks 3-6).
#
# Run by the controller only, detached, from the staged copy:
#   cd /srv/e15 && nohup bash /srv/e15/src/e24/rig/chain.sh cal >>/srv/e15/e24/cal.out 2>&1 &
#
# Stages (before the seal only smoke and cal run; every later stage needs predictions.json "sealed": true):
#   smoke   rung.sh ARM 8 default, tag e24smoke, per arm: the bring-up check against E15's N = 8 records (SPEC §11)
#   cal     baseline.sh long ARM per arm: N = 1 seeds and per-class probes at the long point (SPEC §9 step 2)
# ARMs default to all four: sbx resident-inf resident-300 ship-300.
#
# Code per arm (SPEC §5, option A): ship-300 runs under E17B=1 (worker microvm-worker-e17b, driver e15-driver-e17b),
# the E15 arms with E17B unset (microvm-worker, microvm-worker-resident, e15-driver). Before each arm the chain checks
# the binaries' sha256 against SPEC §5 and refuses on any mismatch. E24=1 and E15_HOST_PROFILE=fresh-metal always.
# Output: one "E24 <stage> <arm> ..." line per step; a .done file per (stage, arm) in /srv/e15/e24/, so a rerun skips
# what finished. E24_RUNG and E24_BASELINE override the commands (tests), E24_BIN the binary directory.
set -euo pipefail
STAGE=${1:?usage: chain.sh smoke|cal [ARM...]}
shift
ARMS=("$@")
[ "${#ARMS[@]}" -gt 0 ] || ARMS=(sbx resident-inf resident-300 ship-300)
SRC=${E24_SRC:-/srv/e15/src}
OUT=${E24_OUT:-/srv/e15/e24}
BIN=${E24_BIN:-/srv/e15/bin}
RUNG=${E24_RUNG:-bash $SRC/e15/rig/rung.sh}
BASELINE=${E24_BASELINE:-bash $SRC/e15/rig/baseline.sh}
mkdir -p "$OUT"

# want_sha ARM: "binary sha256-prefix" lines the arm must run (SPEC §5).
want_sha() {
  case "$1" in
  sbx) printf '%s\n' "microvm-worker 904f7322a6e1b96d" "e15-driver 4971f732ec037686" ;;
  resident-inf | resident-300) printf '%s\n' "microvm-worker-resident 47a3a7f07e231e1c" "e15-driver 4971f732ec037686" ;;
  ship-300) printf '%s\n' "microvm-worker-e17b 83b00169c41d060b" "e15-driver-e17b af058bb0f4710769" ;;
  *) return 1 ;;
  esac
}

check_bins() {
  local arm=$1 b want got
  want_sha "$arm" >/dev/null || { echo "E24 $STAGE $arm REFUSED unknown arm"; return 1; }
  while read -r b want; do
    got=$(sha256sum "$BIN/$b" 2>/dev/null | cut -c1-16)
    if [ "$got" != "$want" ]; then
      echo "E24 $STAGE $arm REFUSED $b sha256 ${got:-missing}, want $want"
      return 1
    fi
  done < <(want_sha "$arm")
}

# with_profile ARM CMD...: run CMD under the arm's profile.
with_profile() {
  local arm=$1
  shift
  if [ "$arm" = ship-300 ]; then
    env E17B=1 E24=1 E15_HOST_PROFILE=fresh-metal "$@"
  else
    env -u E17B E24=1 E15_HOST_PROFILE=fresh-metal "$@"
  fi
}

case "$STAGE" in
smoke | cal) ;;
*)
  echo "E24 $STAGE REFUSED: only smoke and cal run before the seal (SPEC §9)"
  exit 2
  ;;
esac

rc=0
for arm in "${ARMS[@]}"; do
  done_f=$OUT/$STAGE-$arm.done
  if [ -f "$done_f" ]; then
    echo "E24 $STAGE $arm SKIP (done $(cat "$done_f"))"
    continue
  fi
  check_bins "$arm" || {
    rc=1
    break
  }
  log=$OUT/$STAGE-$arm.log
  echo "E24 $STAGE $arm START $(date -u +%FT%TZ) log $log"
  if [ "$STAGE" = smoke ]; then
    # shellcheck disable=SC2086 # RUNG is a command line
    with_profile "$arm" E15_TAG=e24smoke $RUNG "$arm" 8 default >"$log" 2>&1 && st=0 || st=$?
  else
    # shellcheck disable=SC2086 # BASELINE is a command line
    with_profile "$arm" $BASELINE long "$arm" >"$log" 2>&1 && st=0 || st=$?
  fi
  if [ "$st" = 0 ]; then
    date -u +%FT%TZ >"$done_f"
    echo "E24 $STAGE $arm OK $(date -u +%FT%TZ)"
  else
    echo "E24 $STAGE $arm FAILED exit $st (log $log)"
    rc=1
    break
  fi
done
exit "$rc"
