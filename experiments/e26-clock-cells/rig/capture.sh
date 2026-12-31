#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/capture.sh OUT START_DELAY_S WINDOW_S -- E26's per-rung captures (SPEC §3, §9) over
# the measured window, as E16's perfsample.sh OUT START_DELAY_S WINDOW_S samples perf: rung.sh starts both from the same
# launch under E26=1 and stops both at the rung's end. Read-only.
#
# After START_DELAY_S (the warm-up): cstate.sh start OUT WINDOW_S (cpuidle snapshots at the window's start and end,
# turbostat every 5 s) and threadcpu.sh start OUT (per-thread VM CPU every 60 s), together. When cstate.sh's window
# ends, threadcpu.sh is stopped. SIGTERM (rung.sh: the rung ended) stops whatever runs: in the warm-up, nothing was
# captured (OUT/capture.note says so); in the window, cstate.sh stop OUT (the end snapshot now, turbostat stopped) and
# threadcpu.sh; capture.sh waits for both before it exits. It never fails a rung: exit 0 (2 usage).
#
# Test hook: E26_SLEEP (default sleep: the warm-up's timer; also passed to cstate.sh and threadcpu.sh).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SLEEP=${E26_SLEEP:-sleep}
[ $# -eq 3 ] && [[ "$2" =~ ^[0-9]+$ ]] && [[ "$3" =~ ^[0-9]+$ ]] || {
  echo "usage: capture.sh OUT START_DELAY_S WINDOW_S" >&2
  exit 2
}
OUT=$1
DELAY=$2
WIN=$3
mkdir -p "$OUT" || exit 0

term=0
spid=""
cs=""
tc=""
# SIGTERM: end the warm-up's timer, or cstate.sh's window (its TERM: the end snapshot now, turbostat stopped)
trap 'term=1; [ -z "$spid" ] || kill "$spid" 2>/dev/null; [ -z "$cs" ] || kill -TERM "$cs" 2>/dev/null' TERM
$SLEEP "$DELAY" & # timing: the rung's warm-up, as perfsample.sh's START_DELAY_S
spid=$!
wait "$spid"
spid=""
if [ "$term" = 1 ]; then
  printf '%s the rung ended before its window: nothing captured\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$OUT/capture.note"
  exit 0
fi

bash "$HERE/cstate.sh" start "$OUT" "$WIN" &
cs=$!
[ "$term" = 0 ] || kill -TERM "$cs" 2>/dev/null # a SIGTERM before cs was set
bash "$HERE/threadcpu.sh" start "$OUT" &
tc=$!
wait "$cs"               # the window's end, or returns at a SIGTERM (the trap has signalled cstate.sh)
wait "$cs" 2>/dev/null   # then its end
kill -TERM "$tc" 2>/dev/null
wait "$tc" 2>/dev/null
exit 0
