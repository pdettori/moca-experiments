#!/usr/bin/env bash
# shellcheck disable=SC2086 # RUNG, JUDGE, SLEEP, NOW and IL are command lines, split on purpose
# experiments/e24-density-model/rig/info.sh N... -- information rungs past the failure, with turbostat (user decision
# 2026-12-21, after cell A's tail limit bound on the turbo clock).
#
# Run by the controller only, detached, from the staged copy:
#   cd /srv/e15 && nohup bash /srv/e15/src/e24/rig/info.sh 256 320 384 448 512 >>/srv/e15/e24/info.out 2>&1 &
#
# Information only: these rungs are never counted in any N_max or seed (chainlib.py reads $OUT/STAGE-ARM/ rows only;
# info.sh writes none). They show where real queueing starts (completed calls per second flattens, CPU PSI rises), and
# turbostat on every one tests whether C-state wake-up (C6) feeds the tail above the median.
#
# Guards, each a refusal (exit 2) before anything runs: a HALT; binaries.sha256 as chain.sh checks it (chainlib.py
# sha-check); the full host (MemTotal > 300 GiB); the live default e24-resident N = 1 baseline is full
# ($OUT/baseline-default-e24-resident.live); `sudo -n -l pkill` allows the early stop; and `sudo -n turbostat` works and
# its summary row parses to a C6% and a Bzy_MHz (one 1 s sample, into $OUT/info-turbostat-check.txt; fails closed). The
# none-ack and HALT machinery do not apply: an information rung never halts and never writes HALT.
#
# Per N, in order:
#   rung.sh e24-resident N default with E24=1 E15_HOST_PROFILE=fresh-metal E15_TAG=info E15_SEED=1, warm-up 1200 s,
#   window 900 s (rung.sh's default, set so info.sh knows it) and E15_WS_DELTA_MB the measured delta of cell A's
#   e24-resident ($OUT/delta-A-e24-resident, finding F1; else E24_WS_DELTA0_MB, 4); its output in $OUT/info-N<n>.log.
#   turbostat over the rung's measured window only, timed as rung.sh times perfsample.sh: from the rung's own start
#   time (sample.sh's ORIGIN_EPOCH, the epoch rung.sh takes just before it execs the driver and starts perfsample.sh
#   from; info.sh reads it from the rung's first samples.jsonl line, ts - t) plus the warm-up, for the window:
#     sudo -n turbostat --quiet --interval 10 --num_iterations 90 --show Core,CPU,Busy%,Bzy_MHz,C1%,C1E%,C6%,PkgWatt
#       -o RUNGDIR/turbostat.txt
#   turbostat ends itself after window/10 intervals: its own exit is the window end, so no signal is needed and the wait
#   on it is bounded. Only when the rung ends first is it stopped early: SIGTERM from root by its -o path (sudo -n pkill
#   -TERM -f), not to the sudo process, which relays no signal sent from its own process group (a detached info.sh's,
#   without a pty). If that pkill fails, info.sh says NOT STOPPED and goes on: turbostat still ends at its iterations.
#   turbostat flushes each interval as it prints it.
#   judge.py RUNGDIR e24-resident: a verdict (exit 0) is recorded whatever it says; holds false never stops info.sh.
#   One line in $OUT/info.jsonl (infolib.py row): n, dir, holds, worst_tail_p95, host_cpu_mean, core_occ_lo_mean,
#   psi_cpu_p95, aperf_mperf_mean, calls_completed_per_s, c6_pct_mean, bzy_mhz_mean; then $OUT/info-N<n>.done.
# A rig error (rung.sh exit non-zero, judge.py exit non-zero: no verdict) stops info.sh with a RIG_ERROR line (exit 1):
# later N are not run. Resumable: an N with $OUT/info-N<n>.done is skipped. The manifest (~/e24-manifest.md, E24_MANIFEST
# overrides) gets one line at the start (after the guards) and one at the end.
#
# Output: "E24 info ..." lines. Exit 0 done, 1 a rig error, 2 refused or usage.
# Test hooks: E24_RUNG E24_JUDGE E24_SLEEP (default sleep) E24_NOW (default date +%s.%N) replace the commands (command
# lines); E24_OUT E24_RUNS E24_PROC E24_MANIFEST the paths; E24_INFO_POLL_S (5) the wait for the rung's first sample.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC=${E24_SRC:-/srv/e15/src}
OUT=${E24_OUT:-/srv/e15/e24}
RUNS=${E24_RUNS:-/srv/e15/runs}
PROC=${E24_PROC:-/proc}
MANIFEST=${E24_MANIFEST:-$HOME/e24-manifest.md}
RUNG=${E24_RUNG:-bash $SRC/e15/rig/rung.sh}
JUDGE=${E24_JUDGE:-python3 $SRC/e24/analysis/judge.py}
SLEEP=${E24_SLEEP:-sleep}
NOW=${E24_NOW:-date +%s.%N}
POLL_S=${E24_INFO_POLL_S:-5}
CL="python3 $HERE/chainlib.py"
IL="python3 $HERE/infolib.py"
WARMUP=1200
WINDOW=900
ARM=e24-resident
TS_SHOW=Core,CPU,Busy%,Bzy_MHz,C1%,C1E%,C6%,PkgWatt
TS_ITER=$((WINDOW / 10)) # turbostat's own end: --interval 10 for the window
unset E15_TAG E15_SEED E15_WARMUP_S E15_WINDOW_S E15_SPREAD_S E15_GRACE_S E15_K_MULT E15_LADDER_RUNGS E15_LADDER_TAG \
  E15_RUNG E15_MAX_SESSIONS E15_START_ZERO E15_WS_DELTA_MB

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "E24 info $*"; }
refuse() {
  say "- REFUSED: $1"
  exit 2
}
usage() {
  echo "usage: info.sh N... (information rungs, e24-resident, default point)" >&2
  exit 2
}
m_line() { printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"; }

[ $# -gt 0 ] || usage
NS=("$@")
for n in "${NS[@]}"; do [[ "$n" =~ ^[1-9][0-9]*$ ]] || usage; done
mkdir -p "$OUT"

# --- guards (exit 2, before anything runs) ------------------------------------------------------------------------
[ ! -e "$OUT/HALT" ] || refuse "HALT present ($(cat "$OUT/HALT")): investigate, report, then rm $OUT/HALT"
[ -f "$OUT/binaries.sha256" ] || refuse "no $OUT/binaries.sha256 (chain.sh bringup writes it)"
bad=$($CL sha-check "$OUT/binaries.sha256") || refuse "binaries changed since bring-up: $(echo "$bad" | tr '\n' ' ')"
total=$(awk '$1 == "MemTotal:" && $2 ~ /^[0-9]+$/ { print $2; exit }' "$PROC/meminfo" 2>/dev/null)
[ -n "$total" ] || refuse "no parseable MemTotal in $PROC/meminfo"
[ "$total" -gt $((300 * 1048576)) ] ||
  refuse "the full host (SPEC §6) needs MemTotal > 300 GiB, this one has $(awk -v kb="$total" 'BEGIN { printf "%.1f", kb / 1048576 }') GiB"
live=$(cat "$OUT/baseline-default-$ARM.live" 2>/dev/null || echo none)
[ "$live" = full ] ||
  refuse "the live default $ARM N = 1 baseline is '$live', info rungs need 'full' (chain.sh cal-full calibrates it)"
sudo -n -l pkill >/dev/null 2>&1 ||
  refuse "sudo -n -l pkill is refused: info.sh stops a rung's turbostat early (the rung ended first) with sudo -n pkill"
check=$OUT/info-turbostat-check.txt
rm -f "$check"
# shellcheck disable=SC2024 # the log is the login user's on purpose; sudo runs turbostat only
sudo -n turbostat --quiet --interval 1 --num_iterations 1 --show "$TS_SHOW" -o "$check" >"$OUT/info-turbostat-check.log" 2>&1 || # timing: turbostat's own 1 s sample
  refuse "sudo -n turbostat --quiet --interval 1 --num_iterations 1 --show $TS_SHOW failed ($OUT/info-turbostat-check.log)"
ts=$($IL turbostat "$check" 2>&1) || refuse "infolib.py turbostat failed on $check: $(echo "$ts" | tail -1)"
[[ "$ts" =~ ^[0-9.]+\ [0-9.]+$ ]] || refuse "turbostat summary row ($check) has no C6% or Bzy_MHz: '$ts'"

# --- the turbostat window -------------------------------------------------------------------------------------------
# turbo_window N DIR LAUNCH: turbostat over the rung's measured window (rung.sh's perfsample.sh timing), run in the
# background beside the rung; it ends with turbostat's own exit. SIGTERM (info.sh: the rung ended) stops it, and
# turbostat, at once; once turbostat has exited it changes nothing.
turbo_window() {
  local n=$1 dir=$2 launch=$3 origin d tpid="" spid="" term=0 trc=0
  # nap S: SLEEP S in the background, so a SIGTERM is handled at once
  nap() {
    $SLEEP "$1" &
    spid=$!
    wait "$spid"
    spid=""
  }
  # shellcheck disable=SC2329 # the TERM trap's
  # ended: the rung ended before the window did. SIGTERM to this rung's turbostat as root, by its -o path. pkill exit 0:
  # wait for it. pkill exit 1 with no message and turbostat's sudo gone: it had exited already. Anything else (sudo
  # refused, pkill failed): NOT STOPPED, and no wait; turbostat ends itself at its iterations.
  ended() {
    local pk=0 err
    [ -z "$spid" ] || kill "$spid" 2>/dev/null
    if [ -z "$tpid" ]; then
      say "N=$n turbostat not started (the rung ended before its window)"
      exit 0
    fi
    err=$(sudo -n pkill -TERM -f "[t]urbostat --quiet --interval 10 .*-o $dir/turbostat.txt" 2>&1 >/dev/null) || pk=$?
    if [ "$pk" = 0 ]; then
      wait "$tpid"
      say "N=$n turbostat STOP $(utc) (the rung ended before the window end)"
    elif [ "$pk" = 1 ] && [ -z "$err" ] && ! kill -0 "$tpid" 2>/dev/null; then
      wait "$tpid"
      trc=$?
      say "N=$n turbostat STOP $(utc): it had exited already, exit $trc ($OUT/info-N$n.turbostat.log)"
    else
      say "N=$n turbostat NOT STOPPED $(utc): sudo -n pkill exit $pk (${err:-no message}); it ends itself after its $TS_ITER intervals"
    fi
    exit 0
  }
  trap ended TERM
  until origin=$($IL origin "$dir/samples.jsonl" "$launch" 2>/dev/null); do nap "$POLL_S"; done
  d=$(awk -v o="$origin" -v w="$WARMUP" -v now="$($NOW)" 'BEGIN { d = o + w - now; printf "%.3f", (d > 0 ? d : 0) }')
  nap "$d"
  # A SIGTERM between the start and $! is held (term), not ignored: turbostat must not inherit an ignored SIGTERM.
  trap 'term=1' TERM
  # shellcheck disable=SC2024 # the log is the login user's on purpose; sudo runs turbostat only
  sudo -n turbostat --quiet --interval 10 --num_iterations "$TS_ITER" --show "$TS_SHOW" -o "$dir/turbostat.txt" \
    >>"$OUT/info-N$n.turbostat.log" 2>&1 & # not info.sh's stdout: a turbostat left running must not hold it
  tpid=$!
  trap ended TERM
  [ "$term" = 0 ] || ended
  say "N=$n turbostat START $(utc) (the window: origin $origin + ${WARMUP}s, $TS_ITER x 10 s) into $dir/turbostat.txt"
  wait "$tpid"
  trc=$?
  trap 'term=1' TERM
  say "N=$n turbostat STOP $(utc) at the window end ($TS_ITER intervals done, exit $trc)"
}

# --- the rungs -------------------------------------------------------------------------------------------------------
END_NOTE=""
# shellcheck disable=SC2329 # the EXIT trap's
on_exit() {
  local st=$?
  [ -z "${wpid:-}" ] || kill "$wpid" 2>/dev/null
  [ -z "${rpid:-}" ] || kill "$rpid" 2>/dev/null
  [ -z "$END_NOTE" ] || m_line "e24 info.sh end: $END_NOTE"
  exit "$st"
}
trap on_exit EXIT
trap 'END_NOTE="interrupted (rung.sh signalled)"; exit 1' INT TERM
# rig_error N WHAT LATER_N...: the RIG_ERROR line, the manifest's end note, exit 1.
rig_error() {
  local later="no later N"
  [ $# -le 2 ] || later="later N not run: ${*:3}"
  say "N=$1 RIG_ERROR $2; $later"
  END_NOTE="stopped: rig error at N=$1 ($2)"
  exit 1
}

m_line "e24 info.sh start: N=${NS[*]} ($ARM default, tag info, seed 1, warm-up ${WARMUP}s, turbostat over each window; information only, never counted in any N_max or seed)"
END_NOTE="stopped"
say "- START $(utc) N=${NS[*]}"
for i in "${!NS[@]}"; do
  n=${NS[$i]}
  rest=("${NS[@]:$((i + 1))}")
  if [ -f "$OUT/info-N$n.done" ]; then
    say "N=$n SKIP (done $(cat "$OUT/info-N$n.done"))"
    continue
  fi
  dir=$RUNS/default/$ARM/N$n-info
  log=$OUT/info-N$n.log
  dl=$(cat "$OUT/delta-A-$ARM" 2>/dev/null)
  [[ "$dl" =~ ^[0-9]+$ ]] || dl=${E24_WS_DELTA0_MB:-4}
  say "N=$n START $(utc) delta=${dl}MiB log $log"
  launch=$($NOW)
  env E24=1 E15_HOST_PROFILE=fresh-metal E15_TAG=info E15_SEED=1 E15_WARMUP_S=$WARMUP E15_WINDOW_S=$WINDOW \
    E15_WS_DELTA_MB="$dl" $RUNG $ARM "$n" default >"$log" 2>&1 &
  rpid=$!
  turbo_window "$n" "$dir" "$launch" &
  wpid=$!
  rrc=0
  wait "$rpid" || rrc=$?
  rpid=""
  kill "$wpid" 2>/dev/null
  wait "$wpid"
  wpid=""
  [ "$rrc" = 0 ] || rig_error "$n" "rung.sh exit $rrc ($(tail -1 "$log"); $log)" "${rest[@]}"
  jrc=0
  $JUDGE "$dir" $ARM >>"$log" 2>&1 || jrc=$?
  [ "$jrc" = 0 ] || rig_error "$n" "judge.py exit $jrc on $dir (no verdict: $(tail -1 "$log"))" "${rest[@]}"
  row=$($IL row "$dir" "$n") || rig_error "$n" "infolib.py row failed on $dir" "${rest[@]}"
  echo "$row" >>"$OUT/info.jsonl"
  utc >"$OUT/info-N$n.done"
  say "N=$n OK $(utc) $row"
done
END_NOTE="done"
say "- DONE $(utc) ($OUT/info.jsonl)"
exit 0
