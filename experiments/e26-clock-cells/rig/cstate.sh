#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/cstate.sh start OUT WINDOW_S | stop OUT -- E26's per-core C-state capture over a
# rung's measured window (SPEC §3, §6.4). Read-only: it changes nothing on the host.
#
#   start OUT WINDOW_S  snapshots every CPU's cpuidle states to OUT/cpuidle-start.json, then runs, as root,
#                         turbostat --quiet --interval 5 --num_iterations WINDOW_S/5
#                           --show Core,CPU,Bzy_MHz,Busy%,POLL%,C1%,C1E%,C6%,CoreTmp,PkgWatt -o OUT/turbostat.txt
#                       (SPEC §3's columns, every 5 s, per CPU; turbostat prints them in its own order, and
#                       analysis/cstates.py reads them by name), and waits WINDOW_S. At the window's end it snapshots
#                       OUT/cpuidle-end.json and waits for turbostat, which ends itself at its iterations. It runs in
#                       the foreground for the window (rung.sh's capture.sh runs it in the background).
#   stop OUT            ends a start early (the rung ended first): the end snapshot now, unless the window's end took
#                       it; turbostat stopped by SIGTERM from root by its -o path (sudo -n pkill -TERM -f, as E24's
#                       info.sh: sudo relays no signal sent from its own process group); then SIGTERM to start (its pid
#                       in OUT/cstate.pid), which waits for turbostat and exits. Exit 0 always; nothing started is noted.
#                       SIGTERM to start itself does the same (capture.sh's way: it then waits for start, its child).
#
# A snapshot: {"ts", "driver", "governor", "cpus": {"cpuN": {"online": 0|1, "states": {"stateK": {"name", "usage",
# "time", "disable", "latency", "residency"}}}}}, every cpuN of E24_SYS's devices/system/cpu (an offline CPU has no
# cpuidle states: {}); a state file that cannot be read is left out. "time" is microseconds idle in the state.
#
# turbostat is information, never a gate: absent (not on PATH), refused by sudo or failing, the rung goes on. Each
# outcome is a line in OUT/cstate.note (turbostat started, absent, exit N, stopped early), turbostat's own stderr in
# OUT/turbostat.log. Whoever reaches the end first (the window's end or stop) takes the end snapshot: an atomic mkdir
# of OUT/.cstate-end.d decides, so it is taken once.
#
# Exit: 0; 2 usage. Test hooks: E24_SYS (default /sys), E26_SLEEP (default sleep: the window's timer), E26_TURBOSTAT
# (default turbostat: the name looked up on PATH), E26_CSTATE_WAITING (a FIFO start writes a line to just before its
# final wait on turbostat).
set -uo pipefail
SYS=${E24_SYS:-/sys}
SLEEP=${E26_SLEEP:-sleep}
TURBOSTAT=${E26_TURBOSTAT:-turbostat}
TS_INTERVAL=5 # timing: SPEC §3's turbostat interval, every 5 s over the window
TS_SHOW=Core,CPU,Bzy_MHz,Busy%,POLL%,C1%,C1E%,C6%,CoreTmp,PkgWatt

usage() {
  echo "usage: cstate.sh start OUT WINDOW_S | stop OUT" >&2
  exit 2
}
note() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >>"$OUT/cstate.note"; }

# snapshot FILE: the cpuidle snapshot, written to FILE.tmp then renamed
snapshot() {
  python3 - "$SYS" "$1" <<'PY'
import json, os, re, sys, time
sys_root, out = sys.argv[1], sys.argv[2]
cpu = os.path.join(sys_root, "devices", "system", "cpu")


def val(path):
    try:
        with open(path) as f:
            return f.readline().strip()
    except OSError:
        return None


snap = {"ts": time.time(), "driver": val(os.path.join(cpu, "cpuidle", "current_driver")),
        "governor": val(os.path.join(cpu, "cpuidle", "current_governor_ro"))
        or val(os.path.join(cpu, "cpuidle", "current_governor")), "cpus": {}}
names = os.listdir(cpu) if os.path.isdir(cpu) else []
for c in sorted((n for n in names if re.fullmatch(r"cpu[0-9]+", n)), key=lambda n: int(n[3:])):
    online = val(os.path.join(cpu, c, "online"))
    states = {}
    idle = os.path.join(cpu, c, "cpuidle")
    if os.path.isdir(idle):
        for s in sorted((n for n in os.listdir(idle) if re.fullmatch(r"state[0-9]+", n)), key=lambda n: int(n[5:])):
            st = {}
            for k in ("name", "usage", "time", "disable", "latency", "residency"):
                v = val(os.path.join(idle, s, k))
                if v is not None:
                    st[k] = v if k == "name" else int(v)
            states[s] = st
    snap["cpus"][c] = {"online": 1 if online is None else int(online), "states": states}
with open(out + ".tmp", "w") as f:
    json.dump(snap, f, sort_keys=True)
os.replace(out + ".tmp", out)
PY
}

# end_snapshot WHY: the end snapshot, once (the first caller to create OUT/.cstate-end.d, while there is no
# cpuidle-end.json: start removes the lock dir only after the snapshot is written); 1 when another took it
end_snapshot() {
  [ ! -e "$OUT/cpuidle-end.json" ] || return 1
  mkdir "$OUT/.cstate-end.d" 2>/dev/null || return 1
  snapshot "$OUT/cpuidle-end.json" || note "cpuidle end snapshot failed ($1)"
  return 0
}

# stop_turbostat: SIGTERM from root to this OUT's turbostat, by its -o path; the outcome in the note
stop_turbostat() {
  if sudo -n pkill -TERM -f "[t]urbostat --quiet --interval $TS_INTERVAL .*-o $OUT/turbostat.txt" >/dev/null 2>&1; then
    note "turbostat stopped early (the rung ended before the window's end)"
  else
    note "turbostat stop: pkill found none or failed (it had ended, or ends itself at its iterations)"
  fi
}

cmd=${1:-}
case "$cmd" in
start)
  [ $# -eq 3 ] || usage
  OUT=$2
  WIN=$3
  [[ "$WIN" =~ ^[0-9]+$ ]] && [ "$WIN" -ge "$TS_INTERVAL" ] || usage
  mkdir -p "$OUT" || exit 2
  stopped=0
  spid=""
  # SIGTERM (capture.sh, or stop): the window ends now
  trap 'stopped=1; [ -z "$spid" ] || kill "$spid" 2>/dev/null' TERM
  rm -rf "$OUT/.cstate-end.d"
  echo $$ >"$OUT/cstate.pid"
  snapshot "$OUT/cpuidle-start.json" || note "cpuidle start snapshot failed"
  tpid=""
  if [ "$stopped" = 1 ]; then
    note "stopped before turbostat started"
  elif command -v "$TURBOSTAT" >/dev/null 2>&1; then
    # shellcheck disable=SC2024 # the log is the rung user's on purpose; sudo runs turbostat only
    sudo -n "$TURBOSTAT" --quiet --interval "$TS_INTERVAL" --num_iterations $((WIN / TS_INTERVAL)) --show "$TS_SHOW" \
      -o "$OUT/turbostat.txt" >>"$OUT/turbostat.log" 2>&1 &
    tpid=$!
    note "turbostat started: --interval $TS_INTERVAL --num_iterations $((WIN / TS_INTERVAL)) --show $TS_SHOW"
  else
    note "turbostat absent ($TURBOSTAT not on PATH): no turbostat.txt; the cpuidle snapshots are taken, the rung goes on"
  fi
  if [ "$stopped" = 0 ]; then
    $SLEEP "$WIN" & # timing: the rung's measured window
    spid=$!
    wait "$spid"
    spid=""
  fi
  tstop=0
  if end_snapshot "$([ "$stopped" = 1 ] && echo "stopped early" || echo "the window's end")" &&
    [ "$stopped" = 1 ] && [ -n "$tpid" ]; then
    stop_turbostat
    tstop=1
  fi
  if [ -n "$tpid" ]; then
    # A SIGTERM during this wait (stop, after the window's end took the snapshot) interrupts it with turbostat still
    # running: stop turbostat (once) and wait again, until it has exited.
    trc=0
    [ -z "${E26_CSTATE_WAITING:-}" ] || echo waiting >"$E26_CSTATE_WAITING"
    wait "$tpid" || trc=$?
    while kill -0 "$tpid" 2>/dev/null; do
      if [ "$stopped" = 1 ] && [ "$tstop" = 0 ]; then
        stop_turbostat
        tstop=1
      fi
      trc=0
      wait "$tpid" || trc=$?
    done
    note "turbostat exit $trc$([ "$stopped" = 1 ] && echo " (stopped)") (turbostat.log)"
  fi
  rm -f "$OUT/cstate.pid"
  rm -rf "$OUT/.cstate-end.d"
  exit 0
  ;;
stop)
  [ $# -eq 2 ] || usage
  OUT=$2
  mkdir -p "$OUT" || exit 0
  if [ ! -e "$OUT/cpuidle-start.json" ]; then
    note "stop: not started (no cpuidle-start.json)"
    exit 0
  fi
  if end_snapshot "stopped early"; then
    ! grep -q 'turbostat started' "$OUT/cstate.note" 2>/dev/null || stop_turbostat
  fi
  pid=$(cat "$OUT/cstate.pid" 2>/dev/null)
  [ -z "$pid" ] || kill -TERM "$pid" 2>/dev/null || true
  exit 0
  ;;
*) usage ;;
esac
