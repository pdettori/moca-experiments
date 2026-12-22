#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/info.test.sh: info.sh's guards, information rungs, turbostat window, summary
# lines, stops and .done skips, with stub rung.sh (E24_RUNG), judge.py (E24_JUDGE), sudo and turbostat, a fake clock
# (E24_NOW prints it, E24_SLEEP advances it and returns at once) and a fake /proc.
# Nothing waits on a clock: the stub rung blocks on a FIFO the turbostat stub writes when it is stopped (or started).
# Run: bash experiments/e24-density-model/rig/tests/info.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG=$HERE/..
INFO=$RIG/info.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/out" "$T/runs" "$T/path" "$T/proc" "$T/state"
for b in microvm-worker-e24 null-responder-e24 e15-driver-e24; do echo "$b v1" >"$T/bin/$b"; done
python3 "$RIG/chainlib.py" sha-write "$T/out/binaries.sha256" "$T/bin/microvm-worker-e24" "$T/bin/null-responder-e24" \
  "$T/bin/e15-driver-e24"
# host KB: the fake /proc/meminfo (395316224 kB = 377 GiB, the full host)
host() { printf 'MemTotal:       %s kB\nMemFree:        1000 kB\nMemAvailable:   150000000 kB\n' "$1" >"$T/proc/meminfo"; }
host 395316224
mkfifo "$T/stopped.fifo" "$T/started.fifo" "$T/ready.fifo"
echo 1000.000 >"$T/clock"

# The fake clock: now prints it, sleep advances it by its argument and returns at once.
# shellcheck disable=SC2016 # the stub's body, expanded when it runs
printf '#!/usr/bin/env bash\ncat "$CLOCK"\n' >"$T/now"
cat >"$T/sleep" <<'S'
#!/usr/bin/env bash
awk -v c="$(cat "$CLOCK")" -v d="$1" 'BEGIN { printf "%.3f\n", c + d }' >"$CLOCK.tmp" && mv "$CLOCK.tmp" "$CLOCK"
S
# turbostat's -o output, two intervals: summary rows (CPU "-") C6% 80 and 60, Bzy_MHz 3000 and 3200.
fixture() {
  local c6h=$'\tC6%' c6a=$'\t80.00' c6b=$'\t60.00'
  [ "${1:-}" != noc6 ] || c6h="" c6a="" c6b=""
  printf 'Core\tCPU\tBusy%%\tBzy_MHz\tC1%%\tC1E%%%s\tPkgWatt\n' "$c6h"
  printf -- '-\t-\t10.00\t3000\t1.00\t2.00%s\t300.00\n' "$c6a"
  printf '0\t0\t12.00\t3100\t1.00\t2.00%s\t150.00\n' "$c6a"
  printf '0\t48\t8.00\t2900\t1.00\t2.00%s\n' "$c6a"
  printf 'Core\tCPU\tBusy%%\tBzy_MHz\tC1%%\tC1E%%%s\tPkgWatt\n' "$c6h"
  printf -- '-\t-\t30.00\t3200\t1.00\t2.00%s\t320.00\n' "$c6b"
  printf '0\t0\t31.00\t3300\t1.00\t2.00%s\t160.00\n' "$c6b"
}
fixture >"$T/turbostat-fixture.txt"
fixture noc6 >"$T/turbostat-noc6.txt"
printf '\377\376 not text\n' >"$T/turbostat-binary.txt" # infolib.py turbostat crashes on it (not UTF-8)

# sudo: one line per call in $STUB_CALLS, then runs the command (sudo -n turbostat -> the turbostat stub, sudo -n
# pkill -> the pkill stub). sudo -n -l CMD exits SUDO_L_RC (0: allowed). With SUDO_PKILL_REFUSE set, sudo -n pkill reads
# $TS_READY_FIFO (as the pkill stub would) and is refused as sudo refuses it: a message, exit 1.
cat >"$T/path/sudo" <<'S'
#!/usr/bin/env bash
echo "sudo $*" >>"$STUB_CALLS"
[ "$1" != -n ] || shift
[ "$1" != -l ] || exit "${SUDO_L_RC:-0}"
if [ "$1" = pkill ] && [ -n "${SUDO_PKILL_REFUSE:-}" ]; then
  cat "$TS_READY_FIFO" >/dev/null
  echo "sudo: a password is required" >&2
  exit 1
fi
exec "$@"
S
# pkill: one line per call in $STUB_CALLS; reads $TS_READY_FIFO, which the turbostat stub writes once its SIGTERM trap
# is set (so it is never signalled before that), then SIGTERM to it ($TS_PID).
cat >"$T/path/pkill" <<'S'
#!/usr/bin/env bash
echo "pkill $*" >>"$STUB_CALLS"
cat "$TS_READY_FIFO" >/dev/null
kill -TERM "$(cat "$TS_PID")"
rm -f "$TS_PID"
S
# turbostat: the -o file gets the fixture. At --interval 1 (info.sh's check) it exits TS_CHECK_RC. Otherwise it sets its
# SIGTERM trap, writes its pid to $TS_PID, logs "ts-start DIR CLOCK" to $EVENTS and writes $TS_STARTED_FIFO when set.
# Then, as turbostat does, it ends after its --num_iterations intervals: the fake clock advances by iterations x
# interval, "ts-stop DIR CLOCK", $TS_STOPPED_FIFO when set, exit 0. With TS_HOLD set it writes $TS_READY_FIFO (read by
# the pkill stub) and runs until SIGTERM instead, which logs "ts-stop DIR CLOCK" and writes $TS_STOPPED_FIFO when set.
cat >"$T/path/turbostat" <<'S'
#!/usr/bin/env bash
o="" iv="" iter="" args="$*"
while [ $# -gt 0 ]; do
  case "$1" in -o) o=$2; shift ;; --interval) iv=$2; shift ;; --num_iterations) iter=$2; shift ;; esac
  shift
done
if [ "$iv" = 1 ]; then
  cp "${TS_CHECK_FIXTURE:-$TS_FIXTURE}" "$o"
  exit "${TS_CHECK_RC:-0}"
fi
echo "turbostat $args" >>"$STUB_CALLS"
d=$(basename "$(dirname "$o")") spid=""
stop() {
  [ -z "$spid" ] || kill "$spid" 2>/dev/null
  echo "ts-stop $d $(cat "$CLOCK")" >>"$EVENTS"
  [ -z "${TS_STOPPED_FIFO:-}" ] || echo stopped >"$TS_STOPPED_FIFO"
  exit 0
}
trap stop TERM
echo $$ >"$TS_PID"
cp "$TS_FIXTURE" "$o"
echo "ts-start $d $(cat "$CLOCK")" >>"$EVENTS"
[ -z "${TS_STARTED_FIFO:-}" ] || echo started >"$TS_STARTED_FIFO"
if [ -z "${TS_HOLD:-}" ]; then
  awk -v c="$(cat "$CLOCK")" -v d="$((iter * iv))" 'BEGIN { printf "%.3f\n", c + d }' >"$CLOCK.tmp" && mv "$CLOCK.tmp" "$CLOCK"
  echo "ts-stop $d $(cat "$CLOCK")" >>"$EVENTS"
  [ -z "${TS_STOPPED_FIFO:-}" ] || echo stopped >"$TS_STOPPED_FIFO"
  exit 0
fi
echo ready >"$TS_READY_FIFO"
while :; do
  sleep 3600 & # timing: a never-firing timer; the stub runs until info.sh's SIGTERM
  spid=$!
  wait "$spid"
done
S
# rung.sh: one line per call in $STUB_CALLS with its environment. RUNG_FAIL (Ns): exit 1 before the launch.
# Otherwise it moves an old rung dir aside (as rung.sh does), writes the launch's first sample (origin = clock + 0.5,
# "launch DIR ORIGIN" in $EVENTS), and blocks: on $TS_STARTED_FIFO when N is in RUNG_FAIL_IN_WINDOW (then exit 1), else
# on $TS_STOPPED_FIFO; then writes the rung's files (window samples, calls, perf, params, record) and "rung-end DIR".
cat >"$T/rung" <<'S'
#!/usr/bin/env bash
n=$2 d=$E24_RUNS/$3/$1/N$2${E15_TAG:+-$E15_TAG}
echo "rung $1 $2 $3 tag=${E15_TAG:-} seed=${E15_SEED:-} wu=${E15_WARMUP_S:-} win=${E15_WINDOW_S:-} delta=${E15_WS_DELTA_MB:-} E24=${E24:-} profile=${E15_HOST_PROFILE:-}" >>"$STUB_CALLS"
case " ${RUNG_FAIL:-} " in *" $n "*)
  echo "rung.sh: stub rig error before the launch" >&2
  exit 1
  ;;
esac
[ ! -e "$d" ] || mv "$d" "$d.prev-$$"
mkdir -p "$d"
o=$(awk -v c="$(cat "$CLOCK")" 'BEGIN { printf "%.3f", c + 0.5 }')
printf '{"t":0.250,"ts":%s,"host_cpu_busy_pct":99,"core_occ_lo":0.99,"psi_cpu_some_avg10":50}\n' \
  "$(awk -v o="$o" 'BEGIN { printf "%.3f", o + 0.25 }')" >"$d/samples.jsonl"
echo "launch $(basename "$d") $o" >>"$EVENTS"
case " ${RUNG_FAIL_IN_WINDOW:-} " in *" $n "*)
  cat "$TS_STARTED_FIFO" >/dev/null
  echo "rung.sh: stub rig error in the window" >&2
  exit 1
  ;;
esac
cat "$TS_STOPPED_FIFO" >/dev/null
printf '{"t":1300,"ts":1,"host_cpu_busy_pct":40,"core_occ_lo":0.5,"psi_cpu_some_avg10":1.0}\n{"t":1400,"ts":2,"host_cpu_busy_pct":60,"core_occ_lo":0.7,"psi_cpu_some_avg10":3.0}\n' \
  >>"$d/samples.jsonl"
for i in 1 2 3 4 5 6 7 8 9; do echo '{"in_window": true, "status": "ok"}'; done >"$d/calls.jsonl"
printf '{"in_window": true, "status": "error"}\n{"in_window": false, "status": "ok"}\n' >>"$d/calls.jsonl"
printf '{"t0": 1, "aperf_mperf": 1.25}\n{"t0": 2, "aperf_mperf": 1.75}\n{"t0": 3, "aperf_mperf": null}\n' >"$d/perf.jsonl"
echo '{"warmup_s": 1200, "window_s": 900, "floor_mb": 1536}' >"$d/params.json"
echo '{"conditions": {}}' >"$d/record.json"
echo "rung-end $(basename "$d")" >>"$EVENTS"
S
# judge.py: one line per call in $JUDGE_CALLS; exit 3 (a rig error) for N in JUDGE_FAIL; holds false (worst tail 1.4)
# for N in JUDGE_FALSE, else true (1.1).
cat >"$T/judge" <<'S'
#!/usr/bin/env bash
b=$(basename "$1") n=${b#N}
n=${n%%-*}
echo "judge ${1#"$E24_RUNS"/} $2${3:+ $3}" >>"$JUDGE_CALLS"
case " ${JUDGE_FAIL:-} " in *" $n "*)
  echo "judge.py: rig error: resident guard: lease ends idle=1" >&2
  exit 3
  ;;
esac
h=true w=1.1
case " ${JUDGE_FALSE:-} " in *" $n "*) h=false w=1.4 ;; esac
printf '{"holds": %s, "rule": {"worst_tail_p95": %s}, "rig_error": null}\n' "$h" "$w" >"$1/e24-verdict.json"
S
chmod +x "$T"/now "$T"/sleep "$T"/rung "$T"/judge "$T"/path/*
: >"$T/calls"
: >"$T/jcalls"
: >"$T/events"
run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" JUDGE_CALLS="$T/jcalls" EVENTS="$T/events" CLOCK="$T/clock" \
    TS_FIXTURE="$T/turbostat-fixture.txt" TS_READY_FIFO="$T/ready.fifo" TS_PID="$T/ts.pid" \
    E24_OUT="$T/out" E24_RUNS="$T/runs" E24_PROC="$T/proc" \
    E24_MANIFEST="$T/state/manifest.md" E24_RUNG="$T/rung" E24_JUDGE="$T/judge" E24_NOW="$T/now" E24_SLEEP="$T/sleep" \
    bash "$INFO" "$@"
}
calls() { tr '\n' ';' <"$T/calls"; }
rcalls() { grep '^rung ' "$T/calls" | tr '\n' ';'; }
jcalls() { tr '\n' ';' <"$T/jcalls"; }
reset() { : >"$T/calls"; : >"$T/jcalls"; : >"$T/events"; }
# ev KIND DIR: the clock (or origin) of the event KIND for rung dir DIR in $EVENTS.
ev() { awk -v k="$1" -v d="$2" '$1 == k && $2 == d { print $3 }' "$T/events"; }
plus() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.3f", a + b }'; }
# evorder DIR: the event kinds for DIR, in order.
evorder() { awk -v d="$1" '$2 == d { printf "%s;", $1 }' "$T/events"; }
# jline N KEYEXPR: a value from N's info.jsonl line (python expression over d).
jline() {
  python3 -c 'import json,sys
for l in open(sys.argv[1]):
    d = json.loads(l)
    if d["n"] == int(sys.argv[2]):
        print(eval(sys.argv[3]))' "$T/out/info.jsonl" "$1" "$2"
}
mlines() { cat "$T/state/manifest.md" 2>/dev/null | grep -c "$1"; }

echo "usage and guards"
out=$(run 2>&1)
check "no N: usage, exit 2, nothing run" "$?/$(calls)" "2/"
out=$(run 256 abc 2>&1)
check "a non-integer N: usage, exit 2, nothing run" "$?/$(calls)" "2/"
echo "default e24-resident" >"$T/out/HALT"
out=$(run 256 2>&1)
check "HALT present: refused (exit 2), nothing run" "$?/$(grep -c 'REFUSED: HALT present' <<<"$out")/$(calls)" "2/1/"
rm -f "$T/out/HALT"
echo "e15-driver-e24 v2" >"$T/bin/e15-driver-e24"
out=$(run 256 2>&1)
check "binaries changed since bring-up: refused (exit 2), nothing run" \
  "$?/$(grep -c 'REFUSED: binaries changed since bring-up: .*e15-driver-e24' <<<"$out")/$(calls)" "2/1/"
echo "e15-driver-e24 v1" >"$T/bin/e15-driver-e24"
mv "$T/out/binaries.sha256" "$T/out/binaries.sha256.x"
out=$(run 256 2>&1)
check "no binaries.sha256: refused (exit 2)" "$?/$(grep -c 'REFUSED: no .*binaries.sha256' <<<"$out")/$(calls)" "2/1/"
mv "$T/out/binaries.sha256.x" "$T/out/binaries.sha256"
host 197132288 # 188 GiB, the capped host
out=$(run 256 2>&1)
check "a host that is not full (188 GiB): refused (exit 2), nothing run" \
  "$?/$(grep -c 'REFUSED: .*MemTotal > 300 GiB, this one has 188.0 GiB' <<<"$out")/$(calls)" "2/1/"
host 395316224
out=$(run 256 2>&1)
check "no live e24-resident default baseline: refused (exit 2), nothing run" \
  "$?/$(grep -c "REFUSED: the live default e24-resident N = 1 baseline is 'none', info rungs need 'full'" <<<"$out")/$(calls)" "2/1/"
echo noturbo >"$T/out/baseline-default-e24-resident.live"
out=$(run 256 2>&1)
check "a noturbo live baseline: refused (exit 2), nothing run" \
  "$?/$(grep -c "REFUSED: the live default e24-resident N = 1 baseline is 'noturbo'" <<<"$out")/$(calls)" "2/1/"
echo full >"$T/out/baseline-default-e24-resident.live"
out=$(SUDO_L_RC=1 run 256 2>&1)
check "sudo -n pkill refused (sudo -n -l pkill): refused (exit 2), no turbostat, no rung" \
  "$?/$(grep -c 'REFUSED: sudo -n -l pkill is refused' <<<"$out")/$(grep -c 'turbostat' "$T/calls")/$(rcalls)" "2/1/0/"
out=$(TS_CHECK_FIXTURE="$T/turbostat-binary.txt" run 256 2>&1)
check "infolib.py turbostat crashes on the check's output: refused (exit 2, fails closed), no rung" \
  "$?/$(grep -c 'REFUSED: infolib.py turbostat failed' <<<"$out")/$(rcalls)" "2/1/"
out=$(TS_CHECK_RC=1 run 256 2>&1)
check "turbostat check fails: refused (exit 2), no rung" \
  "$?/$(grep -c 'REFUSED: sudo -n turbostat .* failed' <<<"$out")/$(rcalls)" "2/1/"
out=$(TS_CHECK_FIXTURE="$T/turbostat-noc6.txt" run 256 2>&1)
check "turbostat check without a C6% summary column: refused (exit 2), no rung" \
  "$?/$(grep -c 'REFUSED: turbostat .* no C6% or Bzy_MHz' <<<"$out")/$(rcalls)" "2/1/"
check "no manifest line from a refusal" "$(mlines 'info.sh')" "0"

echo "infolib.py"
printf '{"t":1.5,"ts":2000.0}\n' >"$T/s1.jsonl"
check "origin: the first sample's ts - t" "$(python3 "$RIG/infolib.py" origin "$T/s1.jsonl" 1999)" "1998.5"
python3 "$RIG/infolib.py" origin "$T/s1.jsonl" 2001 >/dev/null 2>&1
check "origin: a sample older than the launch (a stale rung dir) is not this rung's" "$?" "1"
python3 "$RIG/infolib.py" origin "$T/none.jsonl" 1 >/dev/null 2>&1
check "origin: no samples.jsonl yet" "$?" "1"
printf '{"t":0.5,"ts":2003.5,"t_launch":3.5}\n' >"$T/s2.jsonl"
check "origin: once rung.sh re-based t onto the driver's t0, ts - t_launch (the launch, perfsample.sh's origin)" \
  "$(python3 "$RIG/infolib.py" origin "$T/s2.jsonl" 1999)" "2000.0"
# clock: origin 1000.5 (fractional), warm-up 1200, window 900: [2200.5, 3100.5]. perfsample.sh's t0 is a whole second, so
# the row at 2200 (its first, floored) is inside; 2199 starts before, 3050 ends after: outside.
C=$T/clock-rung
mkdir -p "$C"
printf '{"t":0.4,"ts":1000.9}\n' >"$C/samples.jsonl"
printf '{"warmup_s": 1200, "window_s": 900}\n' >"$C/params.json"
printf '{"t0": %s, "secs": 60, "aperf_mperf": %s}\n' 2199 2.0 2200 1.1 2500 1.15 2800 null 3040 1.1 3050 2.0 >"$C/perf.jsonl"
check "clock: the window's whole samples with an aperf_mperf (t0 2200, 2500, 3040), x base / 1000; ok at 2700 kHz x 0.98" \
  "$(python3 "$RIG/infolib.py" clock "$C" 2400000 2700000 "$C/out.json")/$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$C/out.json" '(round(d["clock_mhz"], 3), d["rows"], d["pin_mhz"], round(d["floor_mhz"], 3), d["below"], d["window"])')" \
  "2680.0 ok/(2680.0, 3, 2700.0, 2646.0, False, [2200.5, 3100.5])"
check "clock: below 0.98 x the pin is low" "$(python3 "$RIG/infolib.py" clock "$C" 2400000 2800000 "$C/out.json")" "2680.0 low"
printf '{"t0": 2199, "secs": 60, "aperf_mperf": 1.1}\n' >"$C/perf.jsonl"
rm -f "$C/out.json"
python3 "$RIG/infolib.py" clock "$C" 2400000 2700000 "$C/out.json" >/dev/null 2>&1
check "clock: no row inside the window: exit 1, no sidecar (fails closed)" "$?/$([ -e "$C/out.json" ] && echo out)" "1/"
rm -f "$C/params.json"
python3 "$RIG/infolib.py" clock "$C" 2400000 2700000 "$C/out.json" >/dev/null 2>&1
check "clock: no params.json warm-up and window: exit 1" "$?" "1"
check "turbostat: the summary rows' C6% and Bzy_MHz means" "$(python3 "$RIG/infolib.py" turbostat "$T/turbostat-fixture.txt")" \
  "70.0 3100.0"
check "turbostat: no C6% column is null" "$(python3 "$RIG/infolib.py" turbostat "$T/turbostat-noc6.txt")" "null 3100.0"

echo "information rungs"
reset
out=$(TS_STOPPED_FIFO="$T/stopped.fifo" JUDGE_FALSE=320 run 256 320 2>&1)
check "N 256 320: exit 0" "$?" "0"
check "the rung env: tag info, seed 1, warm-up 1200, window 900, delta 4 (no measured delta), E24 fresh-metal" "$(rcalls)" \
  "rung e24-resident 256 default tag=info seed=1 wu=1200 win=900 delta=4 E24=1 profile=fresh-metal;rung e24-resident 320 default tag=info seed=1 wu=1200 win=900 delta=4 E24=1 profile=fresh-metal;"
check "turbostat's command line, after sudo -n: 90 intervals of 10 s, its own end" \
  "$(grep -c "^turbostat --quiet --interval 10 --num_iterations 90 --show Core,CPU,Busy%,Bzy_MHz,C1%,C1E%,C6%,PkgWatt -o $T/runs/default/e24-resident/N256-info/turbostat.txt$" "$T/calls")" "1"
for n in 256 320; do
  o=$(ev launch "N$n-info")
  check "N=$n: turbostat starts at the window's start (the rung's origin + warm-up 1200 s)" \
    "$(ev ts-start "N$n-info")" "$(plus "$o" 1200)"
  check "N=$n: turbostat ends itself at the window's end (origin + 1200 + 90 x 10 s)" "$(ev ts-stop "N$n-info")" "$(plus "$o" 2100)"
  check "N=$n: launch, turbostat start, stop, then the rung's end" "$(evorder "N$n-info")" "launch;ts-start;ts-stop;rung-end;"
done
check "turbostat's own exit ends the wait: no pkill" "$(grep -c 'pkill -TERM' "$T/calls")" "0"
check "a STOP line at the window end" "$(grep -c '^E24 info N=256 turbostat STOP .*window end (90 intervals done, exit 0)' <<<"$out")" "1"
check "judge.py per rung, after it" "$(jcalls)" \
  "judge default/e24-resident/N256-info e24-resident;judge default/e24-resident/N320-info e24-resident;"
check "info.jsonl: one line per N" "$(wc -l <"$T/out/info.jsonl" | tr -d ' ')" "2"
check "info.jsonl: every key" "$(jline 256 'sorted(d)')" \
  "['aperf_mperf_mean', 'bzy_mhz_mean', 'c6_pct_mean', 'calls_completed_per_s', 'core_occ_lo_mean', 'dir', 'holds', 'host_cpu_mean', 'n', 'psi_cpu_p95', 'worst_tail_p95']"
check "info.jsonl: dir, holds, worst tail" "$(jline 256 '[d["dir"], d["holds"], d["worst_tail_p95"]]')" \
  "['$T/runs/default/e24-resident/N256-info', True, 1.1]"
check "info.jsonl: the window's host CPU, core_occ_lo, CPU PSI p95 (warm-up sample left out)" \
  "$(jline 256 '[d["host_cpu_mean"], d["core_occ_lo_mean"], d["psi_cpu_p95"]]')" "[50.0, 0.6, 3.0]"
check "info.jsonl: aperf/mperf mean, in-window ok calls per second" \
  "$(jline 256 '[d["aperf_mperf_mean"], round(d["calls_completed_per_s"], 6)]')" "[1.5, 0.01]"
check "info.jsonl: turbostat's C6% and Bzy_MHz means (summary rows)" "$(jline 256 '[d["c6_pct_mean"], d["bzy_mhz_mean"]]')" \
  "[70.0, 3100.0]"
check "a judge failure verdict (holds false) does not stop the run" "$(jline 320 '[d["holds"], d["worst_tail_p95"]]')" \
  "[False, 1.4]"
check ".done per N" "$([ -f "$T/out/info-N256.done" ] && [ -f "$T/out/info-N320.done" ] && echo both)" "both"
check "manifest: one start and one end line" "$(mlines '^- .* e24 info.sh start: N=256 320')/$(mlines '^- .* e24 info.sh end: done')" "1/1"

echo "rerun: .done skips, the measured delta"
reset
echo 6 >"$T/out/delta-A-e24-resident"
out=$(TS_STOPPED_FIFO="$T/stopped.fifo" run 256 320 384 2>&1)
check "rerun: exit 0, finished N skipped, 384 run with cell A's measured delta" "$?/$(rcalls)" \
  "0/rung e24-resident 384 default tag=info seed=1 wu=1200 win=900 delta=6 E24=1 profile=fresh-metal;"
check "rerun: SKIP lines for 256 and 320" "$(grep -c '^E24 info N=\(256\|320\) SKIP' <<<"$out")" "2"
check "rerun: info.jsonl gains one line" "$(wc -l <"$T/out/info.jsonl" | tr -d ' ')" "3"

echo "rig errors stop the run"
reset
out=$(RUNG_FAIL=448 run 448 512 2>&1)
check "rung.sh exit 1 before the launch: exit 1, a RIG_ERROR line, 512 not run, no judge" \
  "$?/$(grep -c '^E24 info N=448 RIG_ERROR rung.sh exit 1' <<<"$out")/$(rcalls)/$(jcalls)" \
  "1/1/rung e24-resident 448 default tag=info seed=1 wu=1200 win=900 delta=6 E24=1 profile=fresh-metal;/"
check "no .done for 448, no turbostat run" "$([ -e "$T/out/info-N448.done" ] && echo "done")/$(grep -c '^turbostat' "$T/calls")" "/0"
check "manifest: the end line names the rig error" "$(mlines '^- .* e24 info.sh end: stopped: rig error at N=448')" "1"
reset
out=$(TS_HOLD=1 TS_STARTED_FIFO="$T/started.fifo" RUNG_FAIL_IN_WINDOW=448 run 448 512 2>&1)
check "rung.sh exit 1 in the window: exit 1, 512 not run" "$?/$(grep -c '^rung .* 512 ' "$T/calls")" "1/0"
check "rung.sh exit 1 in the window: turbostat stopped early, at the rung's end" \
  "$(evorder N448-info)/$(grep -c '^E24 info N=448 turbostat STOP .*rung ended' <<<"$out")" "launch;ts-start;ts-stop;/1"
check "the early stop: as root, by its -o path" \
  "$(grep -cxF "sudo -n pkill -TERM -f [t]urbostat --quiet --interval 10 .*-o $T/runs/default/e24-resident/N448-info/turbostat.txt" "$T/calls")" "1"
reset
out=$(SUDO_PKILL_REFUSE=1 TS_HOLD=1 TS_STARTED_FIFO="$T/started.fifo" RUNG_FAIL_IN_WINDOW=448 run 448 512 2>&1)
check "the early stop refused by sudo: no hang, exit 1 (the rung's rig error), NOT STOPPED with sudo's message" \
  "$?/$(grep -c '^E24 info N=448 turbostat NOT STOPPED .*sudo -n pkill exit 1 (sudo: a password is required); it ends itself after its 90 intervals' <<<"$out")/$(grep -c 'had exited already' <<<"$out")" \
  "1/1/0"
kill "$(cat "$T/ts.pid")" # the held turbostat stub, which the refused pkill left running
reset
out=$(TS_STOPPED_FIFO="$T/stopped.fifo" JUDGE_FAIL=448 run 448 512 2>&1)
check "judge.py exit 3 (a rig error): exit 1, a RIG_ERROR line, 512 not run, no .done, no info.jsonl line" \
  "$?/$(grep -c '^E24 info N=448 RIG_ERROR judge.py exit 3' <<<"$out")/$(grep -c '^rung .* 512 ' "$T/calls")/$([ -e "$T/out/info-N448.done" ] && echo "done")/$(wc -l <"$T/out/info.jsonl" | tr -d ' ')" \
  "1/1/0//3"
out=$(TS_STOPPED_FIFO="$T/stopped.fifo" run 448 2>&1)
check "after the rig error, a rerun runs 448 again" "$?/$(wc -l <"$T/out/info.jsonl" | tr -d ' ')" "0/4"

if [ "$fails" = 0 ]; then
  echo "info.test.sh: all checks passed"
else
  echo "info.test.sh: $fails check(s) FAILED"
  exit 1
fi
