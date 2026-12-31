#!/usr/bin/env bash
# shellcheck disable=SC2016  # single-quoted $ here are stub bodies
# experiments/e26-clock-cells/rig/tests/cstate.test.sh: E26's per-rung captures (SPEC §3, §6.4, §9; PLAN Task 5).
#   - cstate.sh: start writes cpuidle-start.json and runs turbostat (E26's --show, 5 s, the window's iterations); stop,
#     or the window's end, writes cpuidle-end.json; with turbostat absent or refused the rung goes on, with a note;
#   - c1e.sh status: MSR 0x1FC bit 1 per package, read-only;
#   - threadcpu.sh: per-thread CPU of up to 32 VM processes per tick, its own CPU, an empty file and a note with no VM;
#   - capture.sh: rung.sh's E26 hook (the perf sampler's window): both captures from the warm-up's end to the window's.
# Fake $E24_SYS and $E24_PROC trees; fake sudo (runs the command), turbostat, rdmsr and sleep on PATH. Nothing waits
# on a clock: the fake turbostat and the fake sleep (E26_SLEEP) announce themselves on FIFOs the test reads, and block
# on a FIFO no one writes until they are killed; the test then waits on its own children.
# Run: bash experiments/e26-clock-cells/rig/tests/cstate.test.sh   (SHELLCHECK=/path/to/shellcheck if not on PATH)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
E26R=$(cd "$HERE/.." && pwd)
CS=$E26R/cstate.sh
C1E=$E26R/c1e.sh
TC=$E26R/threadcpu.sh
CAP=$E26R/capture.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(cd -P "$(mktemp -d)" && pwd)
trap 'rm -rf "$T"' EXIT

# --- lint ---------------------------------------------------------------------------------------
SC="${SHELLCHECK:-$(command -v shellcheck || true)}"
for f in "$CS" "$C1E" "$TC" "$CAP" "$HERE/cstate.test.sh"; do
  if [ ! -f "$f" ]; then
    check "${f##*/} exists" missing present
    continue
  fi
  bash -n "$f" 2>"$T/n.out"
  check "bash -n ${f##*/}" "$([ -s "$T/n.out" ] && echo FAIL || echo clean)" "clean"
  if [ -n "$SC" ]; then
    "$SC" -x "$f" >"$T/sc.out" 2>&1
    check "shellcheck ${f##*/}" "$([ -s "$T/sc.out" ] && echo FAIL || echo clean)" "clean"
    [ -s "$T/sc.out" ] && sed 's/^/    /' "$T/sc.out" | head -20
  else
    check "shellcheck available" "missing" "present"
  fi
done

# --- fakes --------------------------------------------------------------------------------------
P=$T/path
mkdir -p "$P"
mkfifo "$T/never" # no one writes it: a read on it blocks until the reader is killed
# sudo: logs, drops -n, runs the command
cat >"$P/sudo" <<'S'
#!/usr/bin/env bash
echo "sudo $*" >>"$STUB_CALLS"
[ "$1" != -n ] || shift
exec "$@"
S
# turbostat: its argv to $STUB_CALLS, the fixture's header to its -o file, then (TS_STARTED) a line on that FIFO, then
# (TS_BLOCK=1) blocks until killed, else exits TS_RC (0)
cat >"$P/turbostat" <<'S'
#!/usr/bin/env bash
echo "turbostat $*" >>"$STUB_CALLS"
o=; while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done
printf 'Core\tCPU\tBzy_MHz\tBusy%%\tPOLL%%\tC1%%\tC1E%%\tC6%%\tCoreTmp\tPkgWatt\n' >"$o"
[ -z "${TS_STARTED:-}" ] || echo started >"$TS_STARTED"
[ "${TS_BLOCK:-}" != 1 ] || read -r _ <"$NEVER"
exit "${TS_RC:-0}"
S
# rdmsr -p CPU 0x1fc: prints $MSR_<CPU> (hex, no 0x, as rdmsr does), or fails when it is unset
cat >"$P/rdmsr" <<'S'
#!/usr/bin/env bash
echo "rdmsr $*" >>"$STUB_CALLS"
v=MSR_$2
[ -n "${!v:-}" ] || { echo "rdmsr: open: No such file or directory" >&2; exit 2; }
echo "${!v}"
S
# the timer (E26_SLEEP): its argument to $STUB_CALLS; then, for argument A: a line on the FIFO SLEEP_STARTED_A names,
# a line read from the FIFO SLEEP_GATE_A names (returns when the test writes it), and a block until killed when A is in
# SLEEP_BLOCK (space-separated). Otherwise it returns at once. SLEEP_PASS=N: the first N calls (counted in
# SLEEP_COUNT) return at once, each after SLEEP_BURN loop iterations of CPU work (the sampler's child: a known cost).
cat >"$T/fsleep" <<'S'
#!/usr/bin/env bash
echo "sleep $*" >>"$STUB_CALLS"
if [ -n "${SLEEP_PASS:-}" ]; then
  n=$(($(cat "$SLEEP_COUNT" 2>/dev/null || echo 0) + 1))
  echo "$n" >"$SLEEP_COUNT"
  if [ "$n" -le "$SLEEP_PASS" ]; then
    i=0
    while [ "$i" -lt "${SLEEP_BURN:-0}" ]; do i=$((i + 1)); done
    exit 0
  fi
fi
v=SLEEP_STARTED_$1
[ -z "${!v:-}" ] || echo "slept $1" >"${!v}"
v=SLEEP_GATE_$1
[ -z "${!v:-}" ] || read -r _ <"${!v}"
case " ${SLEEP_BLOCK:-} " in *" $1 "*) read -r _ <"$NEVER" ;; esac
exit 0
S
chmod +x "$P"/* "$T/fsleep"
export STUB_CALLS=$T/calls.log NEVER=$T/never
FPATH=$P:$PATH

# A fake /sys: 4 CPUs, 2 cores (siblings 0,2 and 1,3), one package; cpu3 offline (no topology, no cpuidle); each
# online CPU with cpuidle states POLL C1 C1E C6. setidle CPU STATE USAGE TIME [DISABLE]
SYS=$T/sys
cpud=$SYS/devices/system/cpu
mkdir -p "$cpud/cpuidle"
echo intel_idle >"$cpud/cpuidle/current_driver"
echo menu >"$cpud/cpuidle/current_governor_ro"
setidle() {
  local d=$cpud/cpu$1/cpuidle/state$2
  mkdir -p "$d"
  printf '%s\n' "$(echo POLL C1 C1E C6 | cut -d' ' -f$(($2 + 1)))" >"$d/name"
  echo "$3" >"$d/usage"
  echo "$4" >"$d/time"
  echo "${5:-0}" >"$d/disable"
  echo $(($2 * 10)) >"$d/latency"
  echo $(($2 * 20)) >"$d/residency"
}
for c in 0 1 2 3; do
  mkdir -p "$cpud/cpu$c"
  [ "$c" = 0 ] || { [ "$c" = 3 ] && echo 0 || echo 1; } >"$cpud/cpu$c/online"
  [ "$c" = 3 ] && continue
  mkdir -p "$cpud/cpu$c/topology"
  { [ $((c % 2)) = 0 ] && echo 0,2 || echo 1,3; } >"$cpud/cpu$c/topology/thread_siblings_list"
  echo 0 >"$cpud/cpu$c/topology/physical_package_id"
  for s in 0 1 2 3; do setidle "$c" "$s" 10 100; done
done
mkdir -p "$cpud/cpu3" # offline: the dir only (online 0)

CSENV=(env PATH="$FPATH" E24_SYS="$SYS" E26_SLEEP="$T/fsleep") # "${CSENV[@]}" VAR=val ... CMD: env is the job's pid
cs() { "${CSENV[@]}" "$@"; }
snapjq() { # FILE EXPR: a python expression over the snapshot s
  python3 -c 'import json, sys; s = json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2" 2>&1
}

# --- cstate.sh -------------------------------------------------------------------------------------
if [ -f "$CS" ]; then
  # start then stop: start blocks in its window (the fake sleep blocks on 3600) with turbostat running (blocked);
  # stop writes the end snapshot, stops turbostat (sudo pkill by its -o path) and ends start.
  O=$T/r1
  mkdir -p "$O"
  : >"$STUB_CALLS"
  mkfifo "$T/ts.fifo" "$T/sl.fifo"
  "${CSENV[@]}" TS_STARTED="$T/ts.fifo" TS_BLOCK=1 SLEEP_BLOCK=3600 SLEEP_STARTED_3600="$T/sl.fifo" bash "$CS" start "$O" 3600 &
  spid=$!
  read -r _ <"$T/ts.fifo"
  read -r _ <"$T/sl.fifo"
  check "cstate start: cpuidle-start.json before turbostat; no end snapshot yet" \
    "$([ -s "$O/cpuidle-start.json" ] && echo start)/$([ -e "$O/cpuidle-end.json" ] && echo end || echo none)" "start/none"
  check "cstate start: turbostat as root, E26's --show, 5 s interval, the window's 720 iterations, into turbostat.txt" \
    "$(grep '^turbostat ' "$STUB_CALLS")" \
    "turbostat --quiet --interval 5 --num_iterations 720 --show Core,CPU,Bzy_MHz,Busy%,POLL%,C1%,C1E%,C6%,CoreTmp,PkgWatt -o $O/turbostat.txt"
  check "cstate start: via sudo -n; the window timer is the window" \
    "$(grep -c '^sudo -n turbostat --quiet' "$STUB_CALLS")/$(grep -c '^sleep 3600$' "$STUB_CALLS")" "1/1"
  for s in 0 1 2 3; do setidle 0 "$s" 20 $((100 + (s + 1) * 100)); done # cpu0 idles 1000 us more
  cs bash "$CS" stop "$O"
  src=$?
  wait "$spid"
  check "cstate stop: exit 0; start ends (exit 0); turbostat stopped by its -o path; both snapshots" \
    "$src/$?/$(grep -c "^sudo -n pkill -TERM -f \[t\]urbostat --quiet --interval 5 .\*-o $O/turbostat.txt$" "$STUB_CALLS")/$([ -s "$O/cpuidle-start.json" ] && [ -s "$O/cpuidle-end.json" ] && echo both)" \
    "0/0/1/both"
  check "cstate snapshot: driver, governor; online CPUs' states with name usage time disable latency residency; cpu3 offline" \
    "$(snapjq "$O/cpuidle-start.json" '(s["driver"], s["governor"], sorted(s["cpus"]), sorted(s["cpus"]["cpu1"]["states"]["state2"].items()), s["cpus"]["cpu3"])')" \
    "('intel_idle', 'menu', ['cpu0', 'cpu1', 'cpu2', 'cpu3'], [('disable', 0), ('latency', 20), ('name', 'C1E'), ('residency', 40), ('time', 100), ('usage', 10)], {'online': 0, 'states': {}})"
  check "cstate: the snapshots read through cstates.residency (cpu0's 1000 us: POLL .1 C1 .2 C1E .3 C6 .4)" \
    "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import cstates; print({k: round(v, 3) for k, v in cstates.residency(sys.argv[2], sys.argv[3]).items()})' "$E26R/../analysis" "$O/cpuidle-start.json" "$O/cpuidle-end.json" 2>&1)" \
    "{'POLL': 0.1, 'C1': 0.2, 'C1E': 0.3, 'C6': 0.4}"
  check "cstate stop: the note says turbostat ran and was stopped early; no pid file left" \
    "$(grep -c 'turbostat started' "$O/cstate.note")/$(grep -c 'stopped early' "$O/cstate.note")/$([ -e "$O/cstate.pid" ] && echo pid || echo none)" "1/1/none"
  for s in 0 1 2 3; do setidle 0 "$s" 10 100; done

  # the window's end: the timer returns, the end snapshot is taken, turbostat ends itself (no pkill)
  O=$T/r2
  : >"$STUB_CALLS"
  cs bash "$CS" start "$O" 900
  check "cstate window end: exit 0, both snapshots, 180 iterations, turbostat not signalled, its exit in the note" \
    "$?/$([ -s "$O/cpuidle-start.json" ] && [ -s "$O/cpuidle-end.json" ] && echo both)/$(grep -c -- '^turbostat .*--num_iterations 180 ' "$STUB_CALLS")/$(grep -c pkill "$STUB_CALLS")/$(grep -c 'turbostat exit 0' "$O/cstate.note")" \
    "0/both/1/0/1"
  setidle 0 0 99 9999
  cs bash "$CS" stop "$O"
  check "cstate stop after the window's end: exit 0, nothing signalled, the end snapshot kept, no lock dir left" \
    "$?/$(grep -c pkill "$STUB_CALLS")/$(snapjq "$O/cpuidle-end.json" 's["cpus"]["cpu0"]["states"]["state0"]["time"]')/$([ -e "$O/.cstate-end.d" ] && echo lock || echo none)" "0/0/100/none"
  setidle 0 0 10 100

  # stop while start waits for turbostat after the window's end (turbostat still running; the end snapshot is
  # start's, so stop does not signal turbostat): start stops turbostat and waits again; the note says the exit was a
  # stop, and start ends
  O=$T/r2b
  : >"$STUB_CALLS"
  rm -f "$T/ts.fifo" "$T/sl.fifo"
  mkfifo "$T/ts.fifo" "$T/sl.fifo"
  "${CSENV[@]}" TS_STARTED="$T/ts.fifo" TS_BLOCK=1 E26_CSTATE_WAITING="$T/sl.fifo" bash "$CS" start "$O" 900 &
  spid=$!
  read -r _ <"$T/ts.fifo"
  read -r _ <"$T/sl.fifo" # start took the window's end snapshot and is about to wait on turbostat
  cs bash "$CS" stop "$O"
  wait "$spid"
  check "cstate stop during start's final wait: start ends (exit 0), turbostat stopped, its exit noted as stopped" \
    "$?/$(grep -c '^sudo -n pkill' "$STUB_CALLS")/$(grep -c 'turbostat exit 143 (stopped)' "$O/cstate.note")/$([ -s "$O/cpuidle-end.json" ] && echo end)" \
    "0/1/1/end"
  rm -f "$T/ts.fifo" "$T/sl.fifo"

  # turbostat absent: snapshots still taken, the rung goes on (exit 0), the absence noted, no turbostat.txt
  O=$T/r3
  : >"$STUB_CALLS"
  cs E26_TURBOSTAT=no-such-turbostat bash "$CS" start "$O" 900
  check "cstate without turbostat: exit 0, both snapshots, no turbostat.txt, the absence in cstate.note" \
    "$?/$([ -s "$O/cpuidle-start.json" ] && [ -s "$O/cpuidle-end.json" ] && echo both)/$([ -e "$O/turbostat.txt" ] && echo ts || echo none)/$(grep -c 'turbostat absent' "$O/cstate.note")" \
    "0/both/none/1"
  # turbostat refused (sudo or turbostat fails at once): exit 0, its exit in the note
  O=$T/r4
  cs TS_RC=1 bash "$CS" start "$O" 900
  check "cstate with turbostat failing: exit 0, its exit 1 in the note" "$?/$(grep -c 'turbostat exit 1' "$O/cstate.note")" "0/1"
  # stop with no start: nothing to do, exit 0, noted
  O=$T/r5
  mkdir -p "$O"
  cs bash "$CS" stop "$O"
  check "cstate stop never started: exit 0, no snapshot, noted" \
    "$?/$([ -e "$O/cpuidle-end.json" ] && echo end || echo none)/$(grep -c 'not started' "$O/cstate.note")" "0/none/1"
  check "cstate: usage errors exit 2" \
    "$(cs bash "$CS" >/dev/null 2>&1; echo $?)/$(cs bash "$CS" start "$T/r6" >/dev/null 2>&1; echo $?)/$(cs bash "$CS" start "$T/r6" 4 >/dev/null 2>&1; echo $?)" "2/2/2"
  rm -f "$T/ts.fifo" "$T/sl.fifo"
fi

# --- c1e.sh ---------------------------------------------------------------------------------------
if [ -f "$C1E" ]; then
  # two packages: cpu0, cpu1 (package 0) and cpu2 (package 1); read on each package's first online CPU
  S2=$T/sys2/devices/system/cpu
  for c in 0 1 2; do
    mkdir -p "$S2/cpu$c/topology"
    { [ "$c" = 2 ] && echo 1 || echo 0; } >"$S2/cpu$c/topology/physical_package_id"
  done
  mkdir -p "$S2/cpu3" # offline: no topology
  : >"$STUB_CALLS"
  out=$(env PATH="$FPATH" E24_SYS="$T/sys2" MSR_0=2004005f MSR_2=2004005d bash "$C1E" status)
  check "c1e status: one line per package, bit 1 of 0x1FC (5f: on, 5d: off), exit 0" "$?/$out" \
    "0/package 0 cpu 0 msr_0x1fc=0x2004005f c1e_promotion=on
package 1 cpu 2 msr_0x1fc=0x2004005d c1e_promotion=off"
  check "c1e status: read-only, rdmsr as root on each package's first CPU only" \
    "$(grep -c '^sudo -n rdmsr -p [02] 0x1fc$' "$STUB_CALLS")/$(grep -c . "$STUB_CALLS")" "2/4"
  out=$(env PATH="$FPATH" E24_SYS="$T/sys2" MSR_0=2004005f bash "$C1E" status 2>&1)
  check "c1e status: a package that cannot be read says so, exit 1" "$?/$(echo "$out" | grep -c '^package 1 cpu 2 error')" "1/1"
  check "c1e: usage exit 2" "$(env PATH="$FPATH" bash "$C1E" set 2>/dev/null; echo $?)" "2"
fi

# --- threadcpu.sh ---------------------------------------------------------------------------------
# fake /proc: proc PID COMM START [TID:COMM:UTIME:STIME ...]
PROC=$T/proc
proc() {
  local pid=$1 comm=$2 start=$3 t tid tc u s
  shift 3
  mkdir -p "$PROC/$pid/task"
  echo "$comm" >"$PROC/$pid/comm"
  printf '%s (%s) S 1 1 1 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 %s 0 0\n' "$pid" "$comm" "$start" >"$PROC/$pid/stat"
  for t; do
    IFS=: read -r tid tc u s <<<"$t"
    mkdir -p "$PROC/$pid/task/$tid"
    echo "$tc" >"$PROC/$pid/task/$tid/comm"
    # fields 3.. : state ppid pgrp session tty tpgid flags minflt cminflt majflt cmajflt utime stime cutime cstime
    # priority nice threads itrealvalue starttime vsize rss ... (to field 43, guest_time = utime here)
    printf '%s (%s) S 1 1 1 0 -1 0 0 0 0 0 %s %s 0 0 20 0 1 0 %s %s%s 0\n' \
      "$tid" "$tc" "$u" "$s" "$start" "$(printf '0 %.0s' {23..42})" "$u" >"$PROC/$pid/task/$tid/stat"
  done
}
tcjq() { python3 -c 'import json, sys
for l in open(sys.argv[1]):
    d = json.loads(l); print(eval(sys.argv[2]))' "$1" "$2" 2>&1; }
if [ -f "$TC" ]; then
  proc 100 firecracker 500 "100:firecracker:5:6" "101:fc_api:0:1" "102:fc_vcpu 0:300:40" "103:fc_vcpu 1:200:30"
  proc 200 firecracker 600 "200:firecracker:7:8" "201:fc_vcpu 0:90:10"
  proc 300 microvm-worker 10 "300:microvm-worker:1000:1000"
  proc 400 bash 20 "400:bash:1:1"
  # two ticks: the timer returns at once after tick 1, blocks (until killed) after tick 2, after a line on sl.fifo
  O=$T/t1
  mkdir -p "$O"
  mkfifo "$T/sl.fifo"
  : >"$STUB_CALLS"
  env E24_PROC="$PROC" E26_SLEEP="$T/fsleep" SLEEP_BLOCK=60 SLEEP_STARTED_60="$T/sl.fifo" bash "$TC" start "$O" &
  tpid=$!
  read -r _ <"$T/sl.fifo" # tick 1 written, the timer blocks
  kill -TERM "$tpid"
  wait "$tpid"
  check "threadcpu: one tick per period, the period 60 s (the timer's argument); TERM ends it with exit 0" \
    "$?/$(grep -c . "$O/threadcpu.jsonl")/$(sort -u "$STUB_CALLS")" "0/1/sleep 60"
  check "threadcpu: the VM processes (comm firecracker) only, every thread's comm, utime, stime, guest_time" \
    "$(tcjq "$O/threadcpu.jsonl" '(d["vm_procs"], sorted((v["pid"], v["start"], [(t["tid"], t["comm"], t["utime"], t["stime"], t["guest_time"]) for t in v["threads"]]) for v in d["vms"]))')" \
    "(2, [(100, 500, [(100, 'firecracker', 5, 6, 5), (101, 'fc_api', 0, 1, 0), (102, 'fc_vcpu 0', 300, 40, 300), (103, 'fc_vcpu 1', 200, 30, 200)]), (200, 600, [(200, 'firecracker', 7, 8, 7), (201, 'fc_vcpu 0', 90, 10, 90)])])"
  check "threadcpu: clk_tck, ts, and the sampler's own CPU (self and children, seconds)" \
    "$(tcjq "$O/threadcpu.jsonl" '(d["clk_tck"] > 0, d["ts"] > 0, sorted(d["sampler"]), all(v >= 0 for v in d["sampler"].values()))')" \
    "(True, True, ['children_s', 'self_s'], True)"
  check "threadcpu: the split reads (guest 6.7 s, VMM 0.27 s at 100 Hz)" \
    "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import cstates; s = cstates.thread_split(sys.argv[2]); print(round(s["guest_s"] * float(sys.argv[3]) / 100, 3), round(s["vmm_s"] * float(sys.argv[3]) / 100, 3))' "$E26R/../analysis" "$O/threadcpu.jsonl" "$(tcjq "$O/threadcpu.jsonl" 'd["clk_tck"]')")" \
    "6.7 0.27"
  check "threadcpu: an exit note with the tick count" "$(grep -c 'ticks 1, without a VM 0' "$O/threadcpu.note")" "1"

  # the sampler's own CPU is measured: two ticks, the first timer a child that burns 300000 loop iterations, so tick
  # 2's children_s holds it (and tick 1's python), above tick 1's; the exit note's total is above 0 too
  O=$T/t1b
  mkdir -p "$O"
  rm -f "$T/sleep-count"
  env E24_PROC="$PROC" E26_SLEEP="$T/fsleep" SLEEP_PASS=1 SLEEP_BURN=300000 SLEEP_COUNT="$T/sleep-count" \
    SLEEP_BLOCK=60 SLEEP_STARTED_60="$T/sl.fifo" bash "$TC" start "$O" &
  tpid=$!
  read -r _ <"$T/sl.fifo" # tick 2 written, the second timer blocks
  kill -TERM "$tpid"
  wait "$tpid"
  check "threadcpu: the sampler's CPU is measured: tick 2's children_s > tick 1's and > 0.05 s; the exit note's > 0" \
    "$?/$(python3 -c 'import json, sys
l = [json.loads(x)["sampler"] for x in open(sys.argv[1])]
print(len(l), l[1]["children_s"] > l[0]["children_s"], l[1]["children_s"] > 0.05)' "$O/threadcpu.jsonl")/$(sed -n 's/.*sampler CPU \([0-9.]*\) s$/\1/p' "$O/threadcpu.note" | awk '{ print ($1 > 0.05) }')" \
    "0/2 True True/1"

  # 40 VMs: 32 sampled per tick, distinct
  for p in $(seq 1000 1039); do proc "$p" firecracker "$p" "$p:firecracker:1:1" "$((p + 5000)):fc_vcpu 0:2:2"; done
  O=$T/t2
  mkdir -p "$O"
  env E24_PROC="$PROC" E26_SLEEP="$T/fsleep" SLEEP_BLOCK=60 SLEEP_STARTED_60="$T/sl.fifo" bash "$TC" start "$O" &
  tpid=$!
  read -r _ <"$T/sl.fifo"
  kill -TERM "$tpid"
  wait "$tpid"
  check "threadcpu: 42 VM processes, 32 sampled, each once" \
    "$(tcjq "$O/threadcpu.jsonl" '(d["vm_procs"], len(d["vms"]), len(set(v["pid"] for v in d["vms"])))')" "(42, 32, 32)"

  # e26-host: no VM process: an empty file and a note, exit 0
  PROC=$T/proc-host
  proc 300 microvm-worker 10 "300:e26-worker:1:1"
  O=$T/t3
  mkdir -p "$O"
  env E24_PROC="$PROC" E26_SLEEP="$T/fsleep" SLEEP_BLOCK=60 SLEEP_STARTED_60="$T/sl.fifo" bash "$TC" start "$O" &
  tpid=$!
  read -r _ <"$T/sl.fifo"
  kill -TERM "$tpid"
  wait "$tpid"
  check "threadcpu with no VM (e26-host): exit 0, an empty threadcpu.jsonl, a note; the split reads None" \
    "$?/$([ -f "$O/threadcpu.jsonl" ] && [ ! -s "$O/threadcpu.jsonl" ] && echo empty)/$(grep -c 'no VM process' "$O/threadcpu.note")/$(grep -c 'ticks 1, without a VM 1' "$O/threadcpu.note")/$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import cstates; print(cstates.thread_split(sys.argv[2]))' "$E26R/../analysis" "$O/threadcpu.jsonl")" \
    "0/empty/1/1/{'guest_s': None, 'vmm_s': None, 'sampler_s': None}"
  check "threadcpu: usage exit 2" "$(bash "$TC" start 2>/dev/null; echo $?)" "2"
  rm -f "$T/sl.fifo"
fi

# --- capture.sh: rung.sh's E26 hook -------------------------------------------------------------------
PROC=$T/proc
if [ -f "$CAP" ]; then
  # a full window: the warm-up timer (7) returns at once; the window timer (11) when the test opens its gate, once
  # threadcpu's first tick is written (its timer, 60, blocks after it): capture ends threadcpu at the window's end
  O=$T/c1
  mkdir -p "$O"
  : >"$STUB_CALLS"
  mkfifo "$T/sl.fifo" "$T/gate.fifo"
  "${CSENV[@]}" E24_PROC="$PROC" SLEEP_BLOCK=60 SLEEP_STARTED_60="$T/sl.fifo" SLEEP_GATE_11="$T/gate.fifo" bash "$CAP" "$O" 7 11 &
  cpid=$!
  read -r _ <"$T/sl.fifo"
  echo go >"$T/gate.fifo"
  wait "$cpid"
  check "capture: exit 0; the warm-up, then the window; both snapshots, turbostat.txt, one threadcpu tick, both notes" \
    "$?/$(grep '^sleep' "$STUB_CALLS" | sort | tr '\n' ' ')/$(find "$O" -mindepth 1 -maxdepth 1 ! -name ".*" -exec basename {} \; | sort | tr '\n' ' ')/$(grep -c . "$O/threadcpu.jsonl")" \
    "0/sleep 11 sleep 60 sleep 7 /cpuidle-end.json cpuidle-start.json cstate.note threadcpu.jsonl threadcpu.note turbostat.log turbostat.txt /1"
  # stopped during the warm-up (the rung ended first): nothing captured, noted, exit 0
  O=$T/c2
  mkdir -p "$O"
  "${CSENV[@]}" E24_PROC="$PROC" SLEEP_BLOCK=7 SLEEP_STARTED_7="$T/sl.fifo" bash "$CAP" "$O" 7 11 &
  cpid=$!
  read -r _ <"$T/sl.fifo"
  kill -TERM "$cpid"
  wait "$cpid"
  check "capture stopped in the warm-up: exit 0, no capture, a note" \
    "$?/$(find "$O" -mindepth 1 -maxdepth 1 ! -name ".*" -exec basename {} \; | sort | tr '\n' ' ')/$(grep -c 'before its window' "$O/capture.note")" "0/capture.note /1"
  # stopped in the window: cstate's end snapshot is taken at the stop, turbostat stopped, threadcpu ended
  O=$T/c3
  mkdir -p "$O"
  : >"$STUB_CALLS"
  mkfifo "$T/ts.fifo"
  "${CSENV[@]}" E24_PROC="$PROC" TS_STARTED="$T/ts.fifo" TS_BLOCK=1 SLEEP_BLOCK="11 60" SLEEP_STARTED_11="$T/sl.fifo" bash "$CAP" "$O" 7 11 &
  cpid=$!
  read -r _ <"$T/ts.fifo"
  read -r _ <"$T/sl.fifo"
  kill -TERM "$cpid"
  wait "$cpid"
  check "capture stopped in the window: exit 0, both snapshots, turbostat stopped early" \
    "$?/$([ -s "$O/cpuidle-start.json" ] && [ -s "$O/cpuidle-end.json" ] && echo both)/$(grep -c '^sudo -n pkill' "$STUB_CALLS")/$(grep -c 'stopped early' "$O/cstate.note")" "0/both/1/1"
  check "capture: usage exit 2" "$(bash "$CAP" "$O" 7 2>/dev/null; echo $?)" "2"
  rm -f "$T/sl.fifo" "$T/ts.fifo" "$T/gate.fifo"
fi

echo
if [ "$fails" -eq 0 ]; then echo "cstate.test.sh: all checks passed"; else echo "cstate.test.sh: $fails check(s) FAILED"; fi
[ "$fails" -eq 0 ]
