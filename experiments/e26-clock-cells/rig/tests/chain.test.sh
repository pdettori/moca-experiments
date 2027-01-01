#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/tests/chain.test.sh: E26's run chain (rig/chain.sh; PLAN Task 8), E24's chain test's
# style. The host switches are the real ones (E24's turbo.sh, E26's smt.sh, cstates.sh and hostcheck.sh) on a fake
# 96-CPU E24_SYS tree (switch.test.sh's: cpufreq policy0-95, cpuidle POLL C1 C1E C6, smt/control), each behind a
# stub that logs the call; the smt stub plays the kernel's part of SMT off and on (CPUs 48-95 offline, their cpuidle
# states gone, their policies inactive). rung.sh, baseline.sh, classprobe.sh and judge.py are stubs writing what the
# chain and verdict.py read (params.json, record.json, e24-verdict.json, the clock's samples and perf rows, cpuidle
# snapshots, probe calls); verdict.py is the real one with its rung reading and age check answered from scenario
# files ($T/rscen, $T/ascen), so its directory parsing, seeds, re-runs and halts are verdict.py's own. infolib.py
# clock and chainlib.py are the real ones. Nothing waits on a clock: every script runs to its exit; the anchor's
# burners block on a FIFO no one writes until the chain kills them.
# Run: bash experiments/e26-clock-cells/rig/tests/chain.test.sh   (SHELLCHECK=/path/to/shellcheck if not on PATH)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG=$(cd "$HERE/.." && pwd)
E24R=$(cd "$RIG/../../e24-density-model/rig" && pwd)
CHAIN=$RIG/chain.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(cd -P "$(mktemp -d)" && pwd)
trap 'chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"' EXIT

# --- lint ---------------------------------------------------------------------------------------
SC="${SHELLCHECK:-$(command -v shellcheck || true)}"
for f in "$CHAIN" "$HERE/chain.test.sh"; do
  bash -n "$f" 2>"$T/n.out"
  check "${f##*/}: bash -n" "$?/$(cat "$T/n.out")" "0/"
  if [ -n "$SC" ]; then
    "$SC" -x "$f" >"$T/sc.out" 2>&1
    check "${f##*/}: shellcheck" "$?/$(head -3 "$T/sc.out")" "0/"
  fi
done

# --- the fake host ------------------------------------------------------------------------------
CPU=$T/sys/devices/system/cpu
POL=$CPU/cpufreq
NAMES=(POLL C1 C1E C6)
mkdir -p "$T/path" "$T/state" "$T/out" "$T/e24out" "$T/runs" "$T/bin" "$T/proc" "$T/root/corpora/midduty" \
  "$CPU/cpu0/cpufreq" "$CPU/intel_pstate" "$CPU/smt" "$CPU/cpuidle"
printf 'MemTotal:       395316224 kB\nMemAvailable:   150000000 kB\n' >"$T/proc/meminfo"
mkdir -p "$T/proc/self" # hostcheck.sh's mount table: nothing under $E26_ROOT/e26
printf '22 1 259:2 / / rw,relatime shared:1 - xfs /dev/nvme0n1p2 rw\n' >"$T/proc/self/mountinfo"
echo intel_pstate >"$CPU/cpu0/cpufreq/scaling_driver"
echo 2400000 >"$CPU/cpu0/cpufreq/base_frequency"
echo 0 >"$CPU/intel_pstate/no_turbo"
echo intel_idle >"$CPU/cpuidle/current_driver"
echo 1 >"$CPU/smt/active"
mkdir -p "$CPU/cpu0/topology"
echo 0,48 >"$CPU/cpu0/topology/thread_siblings_list" # cpu0's core: the anchor leaves both threads free
# fresh: the shipped host (switch.test.sh's): policy N scaling 800000-3800000 (policy1 1000000-3500000), SMT on, every
# cpuidle state enabled, no switch record.
fresh() {
  chmod -R u+rwx "$CPU" 2>/dev/null
  local n k d
  for n in $(seq 0 95); do
    d=$POL/policy$n
    mkdir -p "$d" "$CPU/cpu$n"
    echo 800000 >"$d/cpuinfo_min_freq"
    echo 3800000 >"$d/cpuinfo_max_freq"
    echo 800000 >"$d/scaling_min_freq"
    echo 3800000 >"$d/scaling_max_freq"
    echo "$n" >"$d/affected_cpus"
    [ "$n" = 0 ] || echo 1 >"$CPU/cpu$n/online"
    rm -rf "$CPU/cpu$n/cpuidle"
    for k in 0 1 2 3; do
      mkdir -p "$CPU/cpu$n/cpuidle/state$k"
      echo "${NAMES[$k]}" >"$CPU/cpu$n/cpuidle/state$k/name"
      echo 0 >"$CPU/cpu$n/cpuidle/state$k/disable"
    done
  done
  echo 1000000 >"$POL/policy1/scaling_min_freq"
  echo 3500000 >"$POL/policy1/scaling_max_freq"
  echo on >"$CPU/smt/control"
  rm -f "$T/state"/e2*.prev
}
fresh
shipped_sum() { for n in $(seq 0 95); do cat "$POL/policy$n/scaling_min_freq" "$POL/policy$n/scaling_max_freq" 2>/dev/null || echo '?'; done | cksum; }
SHIPPED=$(shipped_sum)
# host_state: "SMT control / switch records / pinned policies / disabled states" (shipped: "on/0/0/0").
host_state() {
  local pinned=0 n
  for n in $(seq 0 95); do
    [ "$(cat "$POL/policy$n/scaling_min_freq" 2>/dev/null)" != "$(cat "$POL/policy$n/scaling_max_freq" 2>/dev/null)" ] ||
      pinned=$((pinned + 1))
  done
  echo "$(cat "$CPU/smt/control")/$(find "$T/state" -name 'e2*.prev' | wc -l | tr -d ' ')/$pinned/$(grep -lx 1 "$CPU"/cpu*/cpuidle/state*/disable 2>/dev/null | wc -l | tr -d ' ')"
}

# --- stubs: every call a line in $T/calls -----------------------------------------------------------------------
cat >"$T/turbo" <<'S'
#!/usr/bin/env bash
echo "turbo $*" >>"$STUB_CALLS"
# TERM_IN="WORDS": the first call whose arguments are WORDS is cut short by the process group's TERM (the chain
# signalled, this helper killed before it changes anything: exit 143); the chain's EXIT trap must run it again
if [ -n "${TERM_IN:-}" ] && [ "$*" = "$TERM_IN" ] && [ ! -e "$TERM_IN_DONE" ]; then
  : >"$TERM_IN_DONE"
  kill -TERM "$PPID"
  exit 143
fi
# TERM_ON_UNPIN=1: a second TERM reaches the chain while its restore unpins
[ "$1 ${TERM_ON_UNPIN:-}" != "unpin 1" ] || kill -TERM "$PPID"
bash "$REAL_TURBO" "$@"
rc=$?
# UNPIN_BREAK=POLICY:KHZ: after an unpin, something else writes POLICY's scaling_max_freq (the policy compare's case).
# The write is refused, as the kernel's EBUSY, while POLICY's CPU is offline: the smt stub's chmod alone does not stop
# root, so the suite run as root would land the write during X1's SMT-off unpin (review: "want 1/1/1, got 4/1/1").
if [ "$1" = unpin ] && [ -n "${UNPIN_BREAK:-}" ]; then
  bp=$POL_DIR/${UNPIN_BREAK%%:*}
  [ "$(cat "$E24_SYS/devices/system/cpu/cpu$(cat "$bp/affected_cpus")/online" 2>/dev/null || echo 1)" = 0 ] ||
    echo "${UNPIN_BREAK#*:}" >"$bp/scaling_max_freq"
fi
exit "$rc"
S
cat >"$T/smt" <<'S'
#!/usr/bin/env bash
echo "smt $*" >>"$STUB_CALLS"
# TERM_IN: as the turbo stub's
if [ -n "${TERM_IN:-}" ] && [ "$*" = "$TERM_IN" ] && [ ! -e "$TERM_IN_DONE" ]; then
  : >"$TERM_IN_DONE"
  kill -TERM "$PPID"
  exit 143
fi
bash "$REAL_SMT" "$@" || exit $?
# the kernel's part (switch.test.sh's kernel_smt)
c=$E24_SYS/devices/system/cpu
for n in $(seq 48 95); do
  if [ "$1" = off ]; then
    echo 0 >"$c/cpu$n/online"
    rm -rf "$c/cpu$n/cpuidle"
    if [ "$n" -lt 72 ]; then chmod 000 "$c/cpufreq/policy$n"/*; else chmod a-w "$c/cpufreq/policy$n"/*; fi
  elif [ "$1" = on ]; then
    chmod u+rw "$c/cpufreq/policy$n"/*
    echo 1 >"$c/cpu$n/online"
    k=0
    for s in POLL C1 C1E C6; do
      mkdir -p "$c/cpu$n/cpuidle/state$k"
      echo "$s" >"$c/cpu$n/cpuidle/state$k/name"
      echo 0 >"$c/cpu$n/cpuidle/state$k/disable"
      k=$((k + 1))
    done
  fi
done
S
cat >"$T/cstates" <<'S'
#!/usr/bin/env bash
echo "cstates $*" >>"$STUB_CALLS"
# TERM_IN: as the turbo stub's
if [ -n "${TERM_IN:-}" ] && [ "$*" = "$TERM_IN" ] && [ ! -e "$TERM_IN_DONE" ]; then
  : >"$TERM_IN_DONE"
  kill -TERM "$PPID"
  exit 143
fi
exec bash "$REAL_CSTATES" "$@"
S
# rung: one rung dir as rung.sh leaves it, for the chain, judge, infolib.py clock and verdict.py: params.json (seed,
# warm-up, window 900, arm), record.json (repeat_required from $T/dscen "ARM N SEED TAG repeat"), samples.jsonl's
# first line and three perf rows inside the window at aperf_mperf from $T/cscen "ARM N SEED AM" (default 1.125: 2700
# MHz at base 2400000 kHz), and cpuidle snapshots, the end's idle times from $T/mscen "ARM N SEED POLL C1 C1E C6"
# (default 0 0 0 1000). Exit from $T/xscen "ARM N SEED TAG RC" (default 0).
cat >"$T/rung" <<'S'
#!/usr/bin/env bash
arm=$1 n=$2 point=$3 seed=${E15_SEED:-1} tag=${E15_TAG:-} wu=${E15_WARMUP_S:-}
echo "rung $arm $n $point tag=$tag seed=$seed wu=$wu km=${E15_K_MULT:-1} E26=${E26:-} delta=${E15_WS_DELTA_MB:-}" >>"$STUB_CALLS"
look() { awk -v a="$arm" -v n="$n" -v s="$seed" -v t="${tag:--}" -v k="$2" '$1 == a && ($2 == n || $2 == "*") && ($3 == s || $3 == "*") && (k == 3 || $4 == t) { v = $0 } END { print v }' "$1"; }
x=$(look "$XSCEN" 4)
# "term": the chain is signalled while this rung runs (bash runs its trap once the rung returns)
if [ "${x##* }" = term ]; then kill -TERM "$PPID"; exit 0; fi
[ -z "$x" ] || [ "${x##* }" = 0 ] || exit "${x##* }"
d=$E26_RUNS/$point/$arm/N$n${tag:+-$tag}
mkdir -p "$d"
rep=false
[ -z "$(look "$DSCEN" 4)" ] || rep=true
printf '{"seed": %s, "warmup_s": %s, "window_s": 900, "arm": "%s"}\n' "$seed" "$wu" "$arm" >"$d/params.json"
printf '{"repeat_required": %s}\n' "$rep" >"$d/record.json"
printf '{"t":0.5,"ts":1003.5,"t_launch":3.5}\n' >"$d/samples.jsonl"
am=$(look "$CSCEN" 3)
am=${am##* }
[ -n "$am" ] || am=1.125
: >"$d/perf.jsonl"
for k in 0 300 600; do printf '{"t0": %s, "secs": 60, "aperf_mperf": %s}\n' $((1000 + wu + k)) "$am" >>"$d/perf.jsonl"; done
m=$(look "$MSCEN" 3)
if [ -z "$m" ]; then # idle time only in the states cpu0 has enabled (the setting's effect)
  m="x x x"
  for k in 0 1 2 3; do
    if [ "$(cat "$E24_SYS/devices/system/cpu/cpu0/cpuidle/state$k/disable")" = 1 ]; then m+=" 0"; else m+=" 1000"; fi
  done
fi
read -r p c1 c1e c6 <<<"$(cut -d' ' -f4- <<<"$m")"
snap() { printf '{"cpus": {"cpu0": {"online": 1, "states": {"state0": {"name": "POLL", "time": %s}, "state1": {"name": "C1", "time": %s}, "state2": {"name": "C1E", "time": %s}, "state3": {"name": "C6", "time": %s}}}}}\n' "$@"; }
snap 0 0 0 0 >"$d/cpuidle-start.json"
snap "$p" "$c1" "$c1e" "$c6" >"$d/cpuidle-end.json"
S
# judge: e24-verdict.json from $T/jscen "ARM N SEED TAG HOLDS LABEL" (default true null), "... rigerr" (rig_error,
# exit 3); --guard-only writes holds null.
cat >"$T/judge" <<'S'
#!/usr/bin/env bash
d=$1 arm=$2
echo "judge ${d#"$E26_RUNS"/} $arm${3:+ $3}" >>"$STUB_CALLS"
mkdir -p "$d"
if [ "${3:-}" = --guard-only ]; then
  echo '{"holds": null, "guard_only": true, "guard": {"ok": true}, "rig_error": null}' >"$d/e24-verdict.json"
  exit 0
fi
b=$(basename "$d")
n=${b#N}
n=${n%%-*}
seed=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["seed"])' "$d/params.json")
tag=${b#N"$n"}
tag=${tag#-}
v=$(awk -v a="$arm" -v n="$n" -v s="$seed" -v t="${tag:--}" '$1 == a && ($2 == n || $2 == "*") && ($3 == s || $3 == "*") && ($4 == t || $4 == "*") { v = $5 " " $6 } END { print v }' "$JSCEN")
case "$v" in
rigerr*)
  echo '{"holds": null, "rig_error": "resident guard: lease ends idle=1", "guard": {"ok": false}}' >"$d/e24-verdict.json"
  exit 3
  ;;
"") v="true null" ;;
esac
lab=${v#* }
[ "$lab" = null ] || lab="\"$lab\""
printf '{"holds": %s, "label": %s, "guard": {"ok": true}, "rig_error": null}\n' "${v% *}" "$lab" >"$d/e24-verdict.json"
S
# verdict: the real verdict.py, its rung reading from $T/rscen "ARM N READING..." (default hold) and its age check
# from $T/ascen "ARM N SEED first|w2 invalid" (default valid).
cat >"$T/verdict.py" <<'S'
import os, re, sys
sys.path.insert(0, os.environ["VERDICT_DIR"])
import verdict as V

def last(path, key):
    v = None
    for line in open(path):
        p = line.split()
        if len(p) > len(key) and p[:len(key)] == key:
            v = p[len(key):]
    return v

def arm_n(d):
    return os.path.basename(os.path.dirname(d)), re.match(r"N(\d+)", os.path.basename(d)).group(1)

def rung_reading(dirs):
    arm, n = arm_n(dirs[0])
    r = last(os.environ["RSCEN"], [arm, n])
    return {"reading": " ".join(r) if r else V.HOLD, "seeds": sorted(V._seed_of(d) for d in dirs), "cluster": None,
            "nontail_fail_seeds": [], "nontail": {}}

def age_check(d):
    arm, n = arm_n(d)
    kind = "w2" if re.search(r"-w2(-s\d+)?$", os.path.basename(d)) else "first"
    r = last(os.environ["ASCEN"], [arm, n, str(V._seed_of(d)), kind])
    return {"valid": not (r and r[0] == "invalid"), "median_age_s": [1.0, 1.0, 1.0]}

V.rung_reading, V.age_check = rung_reading, age_check
with open(os.environ["STUB_CALLS"], "a") as f:
    f.write("verdict %s\n" % " ".join(sys.argv[1:3]))
sys.exit(V.main())
S
# baseline: N1/baseline.json as baseline.py writes it (seed runs, a probe, class medians build 100, read 10).
cat >"$T/baseline" <<'S'
#!/usr/bin/env bash
echo "baseline $1 $2 E26=${E26:-}" >>"$STUB_CALLS"
# the anchor: block until BURN_WAIT burners are up (one line each on $BURN_UP; opened read-write, so no EOF between)
if [ "$1" = anchor ] && [ -n "${BURN_WAIT:-}" ]; then
  exec 3<>"$BURN_UP"
  for _ in $(seq 1 "$BURN_WAIT"); do read -r -u3 _; done
  exec 3<&-
fi
d=$E26_RUNS/$1/$2
mkdir -p "$d/N1"
printf '{"runs": [{"dir": "/srv/e15/runs/%s/%s/N1-s1"}], "evaluable": [], "skipped": [], "probe_runs": [{"dir": "/srv/e15/runs/%s/%s/N1-probe-build"}], "class_medians": {"build": 100, "read": 10}, "global_median_ms": 20}\n' "$1" "$2" "$1" "$2" >"$d/N1/baseline.json"
# the calibration runs' clock inputs (infolib.py clock): warm-up 0, window 900, three perf rows at CAL_AM (default 1.125)
for r in N1-s1 N1-probe-build; do
  mkdir -p "$d/$r"
  printf '{"seed": 1, "warmup_s": 0, "window_s": 900, "arm": "%s"}\n' "$2" >"$d/$r/params.json"
  printf '{"t":0.5,"ts":1003.5,"t_launch":3.5}\n' >"$d/$r/samples.jsonl"
  : >"$d/$r/perf.jsonl"
  for k in 0 300 600; do printf '{"t0": %s, "secs": 60, "aperf_mperf": %s}\n' $((1000 + k)) "${CAL_AM:-1.125}" >>"$d/$r/perf.jsonl"; done
done
[ "$1 $2" != "${BASELINE_FAIL:-}" ] || exit 1
S
# classprobe: probe runs N1-<E15_PROBE_TAG>-<class>, 20 in-window ok calls each, added latency build 100, read 10, or
# $T/pscen's "ARM TAG CLASS ADDED_MS"; prints the dirs.
cat >"$T/classprobe" <<'S'
#!/usr/bin/env bash
echo "classprobe $1 $2 tag=${E15_PROBE_TAG:-}" >>"$STUB_CALLS"
for c in build read; do
  d=$E26_RUNS/$1/$2/N1-$E15_PROBE_TAG-$c
  mkdir -p "$d"
  a=$(awk -v a="$2" -v t="$E15_PROBE_TAG" -v c="$c" '$1 == a && $2 == t && $3 == c { v = $4 } END { print v }' "$PSCEN")
  [ -n "$a" ] || { [ "$c" = build ] && a=100 || a=10; }
  : >"$d/calls.jsonl"
  m=20
  [ "$c" != "${PROBE_FEW:-}" ] || m=19
  for i in $(seq 1 "$m"); do printf '{"class": "%s", "in_window": true, "status": "ok", "planned_dur_ms": 1000, "observed_ms": %s}\n' "$c" $((1000 + a)) >>"$d/calls.jsonl"; done
  echo "$d"
done
S
cat >"$T/cap" <<'S'
#!/usr/bin/env bash
echo "cap $*" >>"$STUB_CALLS"
[ "${CAP_FAIL:-}" != 1 ] || { echo "MemTotal 377.0 GiB"; exit 1; }
echo "MemTotal 188.0 GiB"
S
cat >"$T/c1e" <<'S'
#!/usr/bin/env bash
echo "c1e $*" >>"$STUB_CALLS"
echo "package 0 cpu 0 msr_0x1fc=0x0 c1e_promotion=off"
[ "${C1E_ON:-}" != 1 ] || echo "package 1 cpu 48 msr_0x1fc=0x2 c1e_promotion=on"
S
# cstate (bring-up): cpuidle snapshots of an idle window, the setting's states idle 0, the others 1000.
cat >"$T/cstate" <<'S'
#!/usr/bin/env bash
echo "cstate $1 $(basename "$2") $3" >>"$STUB_CALLS"
mkdir -p "$2"
snap() { printf '{"cpus": {"cpu0": {"online": 1, "states": {"state0": {"name": "POLL", "time": %s}, "state1": {"name": "C1", "time": %s}, "state2": {"name": "C1E", "time": %s}, "state3": {"name": "C6", "time": %s}}}}}\n' "$@"; }
snap 0 0 0 0 >"$2/cpuidle-start.json"
case "$(basename "$2")" in *deep) snap 0 0 0 1000 ;; *) snap 0 1000 1000 0 ;; esac >"$2/cpuidle-end.json"
S
# taskset (the anchor's fallback burners): logs, says it is up on $BURN_UP (the anchor's baseline stub waits for
# BURN_WAIT of those lines, so every burner has logged before the calibration ends), then blocks on a FIFO no one
# writes, until killed.
cat >"$T/taskset" <<'S'
#!/usr/bin/env bash
echo "taskset $1 $2" >>"$STUB_CALLS"
echo $$ >>"$BURN_PIDS"
echo up >"$BURN_UP"
exec cat "$BURN_FIFO"
S
# chrt (the anchor's SCHED_IDLE): logs its policy, then runs the burner in its place (one pid: the kill reaches it).
cat >"$T/chrt" <<'S'
#!/usr/bin/env bash
echo "chrt $1 $2 ${3##*/}" >>"$STUB_CALLS"
shift 2
exec "$@"
S
# stress-ng (the anchor's burner when present): logs, then blocks on the FIFO until killed.
cat >"$T/stress-ng" <<'S'
#!/usr/bin/env bash
echo "stress-ng $*" >>"$STUB_CALLS"
echo $$ >>"$BURN_PIDS"
echo up >"$BURN_UP"
exec cat "$BURN_FIFO"
S
# check_predictions.py (the guard's whole-file check): valid, unless CHECKP_FAIL=1.
cat >"$T/checkp" <<'S'
#!/usr/bin/env bash
echo "checkp $*" >>"$STUB_CALLS"
[ "${CHECKP_FAIL:-}" != 1 ] || { echo "M.sha256: predictions-M.json has changed since its seal"; echo "$1: 1 error(s)" >&2; exit 1; }
echo "$1: valid" >&2
S
E15R=$(cd "$RIG/../../e15-session-density/rig" && pwd)
mkdir -p "$T/e15-rig-test.root"
cat >"$T/pincheck" <<S
#!/usr/bin/env bash
echo "pincheck \$*" >>"\$STUB_CALLS"
E15_ROOT=$T/e15-rig-test.root E15_TEST_ROOT=$T/e15-rig-test.root bash -c '. "\$1/lib.sh" && e15_pin_bad "\$2"' _ "$E15R" "\$1"
S
chmod +x "$T/pincheck"
for c in slice-stop setup mdelta grubdefault df midduty hostlive nscost; do
  # shellcheck disable=SC2016 # the stub's body, expanded when it runs
  printf '#!/usr/bin/env bash\necho "%s $*" >>"$STUB_CALLS"\n' "$c" >"$T/$c"
done
echo 'echo "set default=\"gnulinux-advanced-x>gnulinux-6.8.0-155-generic-advanced-x\""' >>"$T/grubdefault"
echo 'echo "  ok: host wrapper: a killed process group leaves no child (live)"' >>"$T/hostlive"
echo 'echo "nscost: unshare -m true: 0 overlays 1.20 ms, 500 overlays 9.80 ms (median of 5)"' >>"$T/nscost"
echo '{"band": [0.03, 0.05], "sessions": 412}' >"$T/root/corpora/midduty/band.json"
# the midduty stub extracts: it writes band.json, as midduty.sh does
# shellcheck disable=SC2016 # the stub's body, expanded when it runs
echo 'mkdir -p "$E26_ROOT/corpora/midduty" && echo "{\"band\": [0.03, 0.05], \"sessions\": 412}" >"$E26_ROOT/corpora/midduty/band.json"' >>"$T/midduty"
echo 'exit 1' >>"$T/mdelta"
# shellcheck disable=SC2016 # the stub's body, expanded when it runs
printf '#!/usr/bin/env bash\necho "sudo $*" >>"$STUB_CALLS"\nexit 1\n' >"$T/path/sudo"
chmod +x "$T"/chrt "$T"/stress-ng "$T"/checkp "$T"/turbo "$T"/smt "$T"/cstates "$T"/rung "$T"/judge "$T"/baseline "$T"/classprobe "$T"/cap "$T"/c1e "$T"/cstate \
  "$T"/taskset "$T"/slice-stop "$T"/setup "$T"/mdelta "$T"/grubdefault "$T"/df "$T"/midduty "$T"/hostlive "$T"/nscost "$T"/path/sudo
mkfifo "$T/burn.fifo" "$T/burn.up"
for f in calls rscen ascen jscen xscen dscen cscen mscen pscen burn.pids; do : >"$T/$f"; done
for b in microvm-worker-e24 null-responder-e24 e15-driver-e24 e26-worker; do echo "$b v1" >"$T/bin/$b"; done
python3 "$E24R/chainlib.py" sha-write "$T/e24out/binaries.sha256" "$T/bin/microvm-worker-e24" "$T/bin/null-responder-e24" "$T/bin/e15-driver-e24"
# E24's calibrations the stages reuse, and E24's live markers for them
for p in default lowduty; do
  for a in e24-resident e24-sbx e24-lease; do
    mkdir -p "$T/runs/$p/$a/N1"
    echo '{"class_medians": {"build": 100, "read": 10}, "global_median_ms": 20}' >"$T/runs/$p/$a/N1/baseline.json"
  done
done
mkdir -p "$T/runs/pin2700/e24-resident/N1"
echo '{"class_medians": {"build": 100, "read": 10}, "global_median_ms": 20}' >"$T/runs/pin2700/e24-resident/N1/baseline.json"
e24live() { for a in e24-resident e24-sbx e24-lease; do echo full >"$T/e24out/baseline-default-$a.live"; echo capped >"$T/e24out/baseline-lowduty-$a.live"; done; echo pinned >"$T/e24out/baseline-pin2700-e24-resident.live"; }
e24live
# pred M FULL CAPPED CPRIME [H D]: the fake predictions.json (Task 9's flags, R28's h_sealed and d_sealed, default
# true; cells' ranges for the start rungs; the N = 1 threshold table).
pred() {
  cat >"$T/pred.json" <<J
{"m_sealed": $1, "full_sealed": $2, "capped_sealed": $3, "cprime_sealed": $4, "h_sealed": ${5:-true}, "d_sealed": ${6:-true},
 "cells": {"H": {"e26-host": {"range": [192, 224]}},
           "D": {"e24-resident": {"range": [384, 448]}, "e24-sbx": {"range": [320, 384]}, "e24-lease": {"range": [384, 448]}},
           "Cp": {"e24-resident": {"range": [1280, 1536]}, "e24-sbx": {"range": [2048, 2560]}, "e24-lease": {"range": [2048, 2560]}}},
 "n1_thresholds": {"default": {"e24-resident": {"build": 50, "read": 5}, "e24-sbx": {"build": 50, "read": 5}, "e24-lease": {"build": 50, "read": 5}},
                   "lowduty": {"e24-resident": {"build": 50, "read": 5}, "e24-sbx": {"build": 50, "read": 5}, "e24-lease": {"build": 50, "read": 5}},
                   "pin2700": {"e24-resident": {"build": 50, "read": 5}, "e24-sbx": {"build": 50, "read": 5}, "e24-lease": {"build": 50, "read": 5}}}}
J
}
pred true true true true

run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" TERM_IN_DONE="$T/term-in.done" POL_DIR="$POL" REAL_TURBO="$E24R/turbo.sh" REAL_SMT="$RIG/smt.sh" \
    REAL_CSTATES="$RIG/cstates.sh" VERDICT_DIR="$RIG/../analysis" RSCEN="$T/rscen" ASCEN="$T/ascen" JSCEN="$T/jscen" \
    XSCEN="$T/xscen" DSCEN="$T/dscen" CSCEN="$T/cscen" MSCEN="$T/mscen" PSCEN="$T/pscen" BURN_PIDS="$T/burn.pids" \
    BURN_FIFO="$T/burn.fifo" BURN_UP="$T/burn.up" E24_SYS="$T/sys" E24_PROC="$T/proc" E24_MANIFEST="$T/state/manifest.md" E24_STATE_DIR="$T/state" \
    E26_OUT="$T/out" E26_E24_OUT="$T/e24out" E26_BIN="$T/bin" E26_RUNS="$T/runs" E26_ROOT="$T/root" E26_PREDICTIONS="${PRED_FILE:-$T/pred.json}" \
    E26_RUNG="$T/rung" E26_BASELINE="$T/baseline" E26_CLASSPROBE="$T/classprobe" E26_SETUP="$T/setup" E26_JUDGE="$T/judge" \
    E26_VERDICT="python3 $T/verdict.py" E26_SMT="$T/smt" E26_CSTATES="$T/cstates" E26_CSTATE="$T/cstate" E26_C1E="$T/c1e" \
    E26_TURBO="$T/turbo" E26_CAP="$T/cap" E26_CHRT="$T/chrt" E26_CHECK_PREDICTIONS="${CHECKP_REAL:-$T/checkp}" E26_MEASURED_DELTA="$T/mdelta" E26_SLICE_STOP="$T/slice-stop" E26_STRESS_NG="${SNG:-}" \
    E26_PINCHECK="$T/pincheck" E26_TASKSET="$T/taskset" E26_MIDDUTY="$T/midduty" E26_GRUB_DEFAULT="$T/grubdefault" E26_KERNEL=6.8.0-155-generic E26_DF="$T/df" E26_HOST_LIVE_TEST="$T/hostlive" E26_NSCOST="$T/nscost 500" \
    bash "$CHAIN" "$@"
}
reset() {
  local f
  for f in calls rscen ascen jscen xscen dscen cscen mscen pscen burn.pids; do : >"$T/$f"; done
  rm -rf "$T/out"/* "$T/runs"/*/*/N[0-9]*-* "$T/runs"/{midduty,anchor,pin2700-smtoff,lowduty-pin2700} "$T/runs/default/e26-host"
  rm -f "$T/state/manifest.md" "$T/term-in.done"
  fresh
}
# rungs [PATTERN]: the rung calls (matching PATTERN), as "ARM N TAG wu=W km=K;" lines.
rungs() { grep '^rung ' "$T/calls" | grep -e "${1:-.}" | awk '{ print $2, $3, $5, $7, $8 }' | tr '\n' ';'; }
# calls_of WORDS: the calls whose first word is one of WORDS, in order.
calls_of() { awk -v w=" $* " 'index(w, " " $1 " ") { print }' "$T/calls" | tr '\n' ';'; }
# bins_sha: bring-up's records, as bringup leaves them: binaries.sha256 and the shipped cpufreq policies.
bins_sha() {
  python3 "$E24R/chainlib.py" sha-write "$T/out/binaries.sha256" "$T/bin/microvm-worker-e24" "$T/bin/null-responder-e24" "$T/bin/e15-driver-e24" "$T/bin/e26-worker"
  python3 "$RIG/chain26.py" policies "$T/sys" >"$T/out/bringup-policies.shipped"
}
STAGES=(bringup TA H X1 anchor TC X2 D Cp-smoke Cp)
# want KEY: run the section (ONLY="KEY ..." runs only those: guards seals TA n1 halts H X1 anchor X2 Cp bringup).
want() { [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $1 "* ]]; }

if want guards; then
echo "usage and guards"
reset
out=$(run bogus 2>&1)
check "unknown stage: usage, exit 2, nothing run" "$?/$(calls_of rung baseline classprobe turbo smt cstates)" "2/"
out=$(run TA e26-host 2>&1)
check "an arm the stage does not run: exit 2" "$?" "2"
# every stage refuses a host not shipped: one policy pinned with its record lost; SMT off; a cpuidle state disabled
bins_sha
for bad in pinned smt cstate record; do
  reset
  bins_sha
  case "$bad" in
  pinned) echo 3800000 >"$POL/policy7/scaling_min_freq" ;;
  smt) echo off >"$CPU/smt/control" ;;
  cstate) echo 1 >"$CPU/cpu5/cpuidle/state3/disable" ;;
  record) echo "$POL/policy0 800000 3800000" >"$T/state/e24-pin.prev" ;;
  esac
  got=""
  for s in "${STAGES[@]}"; do
    run "$s" >"$T/o" 2>&1
    got+="$s:$?:$(grep -c 'REFUSED: the host is not as shipped' "$T/o") "
  done
  check "every stage refuses a host not shipped ($bad): exit 2 before anything runs or changes" \
    "$got/$(calls_of rung baseline classprobe turbo smt cstates c1e setup cap)" \
    "bringup:2:1 TA:2:1 H:2:1 X1:2:1 anchor:2:1 TC:2:1 X2:2:1 D:2:1 Cp-smoke:2:1 Cp:2:1 /"
done
reset
echo "x" >"$T/out/HALT"
out=$(run TA 2>&1)
check "a HALT left refuses every stage (exit 2)" "$?/$(grep -c 'REFUSED: HALT present' <<<"$out")/$(calls_of rung)" "2/1/"
reset
out=$(run TA 2>&1)
check "no binaries.sha256 (bring-up not done): refused" "$?/$(grep -c 'REFUSED: no .*binaries.sha256' <<<"$out")" "2/1"
bins_sha
echo "e26-worker v2" >"$T/bin/e26-worker"
out=$(run H 2>&1)
check "a binary changed since bring-up: refused" "$?/$(grep -c 'REFUSED: binaries changed' <<<"$out")" "2/1"
echo "e26-worker v1" >"$T/bin/e26-worker"
out=$(CAP_FAIL=1 run TC 2>&1)
check "a capped stage on a host cap.sh verify does not pass: refused" "$?/$(grep -c 'REFUSED: cap.sh verify failed' <<<"$out")" "2/1"

fi
if want seals; then
echo "seals"
# unsealed parts: exit 6 before anything runs (a flag false, or missing: no predictions.json at all)
for c in "TA false true true true m_sealed" "TA true false true true full_sealed" "H true false true true full_sealed" \
  "X1 true false true true full_sealed" "TC true true false true capped_sealed" "X2 true true false true capped_sealed" \
  "D false true true true m_sealed" "D true true false true capped_sealed" "Cp false true true true m_sealed" \
  "anchor false true true true m_sealed" "Cp-smoke false true true true m_sealed"; do
  read -r s m f k p key <<<"$c"
  reset
  bins_sha
  pred "$m" "$f" "$k" "$p"
  out=$(run "$s" 2>&1)
  check "$s refuses its measured rungs without $key (exit 6, nothing run, host shipped)" \
    "$?/$(grep -c "is not \"$key\": true" <<<"$out")/$(calls_of rung baseline classprobe turbo smt cstates)/$(host_state)" \
    "6/1//on/0/0/0"
done
reset
bins_sha
mv "$T/pred.json" "$T/pred.keep"
out=$(run TA 2>&1)
check "no predictions.json at all: unsealed (exit 6)" "$?/$(calls_of rung classprobe)" "6/"
mv "$T/pred.keep" "$T/pred.json"
pred true true true true
# check_predictions.py in the seal guard: a file that does not pass (a sealed M changed since its seal) refuses
got=""
for s in "${STAGES[@]}"; do
  reset
  bins_sha
  CHECKP_FAIL=1 run "$s" >"$T/o" 2>&1
  got+="$s:$?:$(grep -c 'REFUSED: check_predictions.py .* does not pass: M.sha256' "$T/o") "
done
check "every stage but bringup refuses when check_predictions.py fails (exit 6, nothing run, host shipped)" \
  "$got/$(calls_of rung baseline classprobe turbo smt cstates)/$(host_state)" \
  "bringup:0:0 TA:6:1 H:6:1 X1:6:1 anchor:6:1 TC:6:1 X2:6:1 D:6:1 Cp-smoke:6:1 Cp:6:1 /$(calls_of rung baseline classprobe turbo smt cstates)/on/0/0/0"
check "bringup never reads predictions.json; the other stages check it once" \
  "$(grep -c '^checkp' "$T/calls")" "1"
# the real check_predictions.py on a predictions.json sealed at m_sealed: passes, then refuses once M's file changed
reset
bins_sha
cp "$RIG/../analysis/testdata/e26-mini/predictions-M.json" "$T/M.json"
python3 - "$RIG/../predictions.json" "$T/M.json" "$T/pred-real.json" <<'P'
import hashlib, json, sys
d = json.load(open(sys.argv[1]))
d["m_sealed"] = True
d["M"]["file"], d["M"]["sha256"] = sys.argv[2], hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest()
json.dump(d, open(sys.argv[3], "w"))
P
real="python3 $RIG/../analysis/check_predictions.py"
out=$(CHECKP_REAL="$real" PRED_FILE="$T/pred-real.json" run anchor 2>&1)
check "anchor with the real check_predictions.py on a file sealed at m_sealed: runs (exit 0)" "$?/$(calls_of baseline)" \
  "0/baseline anchor e24-resident E26=1;"
reset
bins_sha
echo " " >>"$T/M.json"
out=$(CHECKP_REAL="$real" PRED_FILE="$T/pred-real.json" run anchor 2>&1)
check "the real check_predictions.py: M's file changed after m_sealed refuses (exit 6, nothing run)" \
  "$?/$(grep -c 'REFUSED: check_predictions.py .* does not pass: M.sha256: .* has changed since its seal' <<<"$out")/$(calls_of baseline rung)" "6/1/"
reset
bins_sha
pred true true true false
out=$(run Cp 2>&1)
check "Cp refuses measured rungs before cprime_sealed: calibrations at the pin, then exit 6, no rung, the pin released" \
  "$?/$(calls_of baseline rung)/$(grep -c 'is not "cprime_sealed": true' <<<"$out")/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)/$([ -e "$T/out/HALT" ] && echo HALT)" \
  "6/baseline lowduty-pin2700 e24-resident E26=1;baseline lowduty-pin2700 e24-sbx E26=1;baseline lowduty-pin2700 e24-lease E26=1;/1/on/0/0/0/shipped/"
check "Cp: every calibration seed and probe guard-checked at the pin" "$(grep -c 'judge lowduty-pin2700/.*--guard-only' "$T/calls")" "6"
# ruling R28: H and D seal their hand-written cells after their calibrations, as Cp does
reset
bins_sha
pred true true true true false true
out=$(run H 2>&1)
check "H refuses measured rungs before h_sealed: the calibration runs, then exit 6, no rung, no HALT" \
  "$?/$(calls_of baseline rung)/$(grep -c 'is not "h_sealed": true' <<<"$out")/$([ -e "$T/out/HALT" ] && echo HALT)/$(cat "$T/out/baseline-default-e26-host.live")" \
  "6/baseline default e26-host E26=1;/1//full"
pred true true true true true true
: >"$T/calls"
out=$(run H 2>&1)
check "H after h_sealed: the calibration reused (live), then its rungs" "$?/$(calls_of baseline)/$(rungs | cut -d';' -f1)" \
  "0//e26-host 128 tag=h wu=1200 km=1"
reset
bins_sha
pred true true true true true false
out=$(run D 2>&1)
check "D refuses measured rungs before d_sealed: the three calibrations run, then exit 6, no rung, no HALT" \
  "$?/$(calls_of baseline rung)/$(grep -c 'is not "d_sealed": true' <<<"$out")/$([ -e "$T/out/HALT" ] && echo HALT)" \
  "6/baseline midduty e24-resident E26=1;baseline midduty e24-sbx E26=1;baseline midduty e24-lease E26=1;/1/"
pred true true true true

fi
if want TA; then
echo "TA"
reset
bins_sha
echo "e24-sbx 256 fail" >"$T/rscen"
out=$(run TA 2>&1)
check "TA: exit 0" "$?" "0"
check "TA: one N = 1 check rung per arm first (classprobe.sh, tag ta-check), every probe guard-checked" \
  "$(calls_of classprobe)/$(grep -c 'judge default/.*/N1-ta-check-.* --guard-only' "$T/calls")/$(awk '/^rung /{print NR; exit}' "$T/calls")>$(awk '/^classprobe /{n=NR} END{print n}' "$T/calls")" \
  "classprobe default e24-resident tag=ta-check;classprobe default e24-sbx tag=ta-check;classprobe default e24-lease tag=ta-check;/6/$(awk '/^rung /{print NR; exit}' "$T/calls")>$(awk '/^classprobe /{n=NR} END{print n}' "$T/calls")"
want_all=""
for n in 160 192 256 320; do for s in 7 8 9; do want_all+="e24-resident $n tag=ta-s$s wu=1200 km=1;"; done; done
check "TA runs seeds 7 8 9 at 160 192 256 and 320 (resident: 256 holds)" "$(rungs 'rung e24-resident')" "$want_all"
want_sbx=""
for n in 160 192 256; do for s in 7 8 9; do want_sbx+="e24-sbx $n tag=ta-s$s wu=1200 km=1;"; done; done
check "TA runs 320 only when 256 did not fail (sbx: 256 fails, no 320)" "$(rungs 'rung e24-sbx')" "$want_sbx"
check "TA: every rung at E26=1, with E24's workspace delta, judged" \
  "$(grep -c '^rung .* E26=1 delta=4$' "$T/calls")/$(grep -c '^judge default/e24-.*/N[0-9]*-ta-s[789] e24-' "$T/calls")" "33/33"
check "TA: verdict.py range per arm" "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])))' "$T/out/TA-e24-sbx-range.json")" \
  "{'hi': 192, 'labelled': 256, 'lo': 192}"
check "TA never makes E15's -k2 or -repeat-k2 directories" "$(find "$T/runs" -name '*k2*' | wc -l | tr -d ' ')" "0"
: >"$T/calls"
out=$(run TA 2>&1)
check "TA again: every step skipped, nothing run" "$?/$(calls_of rung classprobe baseline)/$(grep -c SKIP <<<"$out")" "0//6"

fi
if want n1; then
echo "the N = 1 check rung"
reset
bins_sha
echo "e24-sbx ta-check build 180" >"$T/pscen"
out=$(run TA 2>&1)
check "TA halts on an N = 1 check rung beyond its threshold (build 180 vs 100, threshold 50); no rung" \
  "$?/$(grep -c 'e24-sbx HALT N=1 check beyond its threshold: beyond build' <<<"$out")/$(grep -c '^TA e24-sbx .* N=1 check beyond' "$T/out/HALT")/$(rungs)" "4/1/1/"
reset
bins_sha
python3 - "$T/pred.json" <<'P'
import json, sys
d = json.load(open(sys.argv[1])); del d["n1_thresholds"]["default"]["e24-sbx"]["read"]; json.dump(d, open(sys.argv[1], "w"))
P
out=$(run TA 2>&1)
check "a class with no threshold in the table is a rig error (exit 1, HALT)" "$?/$(grep -c 'RIG_ERROR N=1 check:.*no baseline median or threshold' "$T/out/HALT")" "1/1"
pred true true true true

fi
if want halts; then
reset
bins_sha
out=$(PROBE_FEW="read" run TA e24-resident 2>&1)
check "n1check: a class with fewer than 20 ok probe calls is listed under unjudged with its count, not judged" \
  "$?/$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["unjudged"], sorted(d["classes"]))' "$T/out/TA-e24-resident-ta-n1check.json")" \
  "0/[{'class': 'read', 'ok_calls': 19, 'why': 'fewer than 20 in-window ok calls'}] ['build']"

fi
if want halts; then
echo "halts"
reset
bins_sha
echo "e24-resident 192 8 ta-s8 4" >"$T/xscen"
out=$(run TA e24-resident 2>&1)
check "rung.sh exit 4 (the banner check) is a rig error: HALT, exit 1, nothing after it" \
  "$?/$(grep -c 'RIG_ERROR rung.sh exit 4' "$T/out/HALT")/$(rungs | tr ';' '\n' | tail -1)" "1/1/e24-resident 192 tag=ta-s8 wu=1200 km=1"
reset
bins_sha
echo "e24-resident 160 8 ta-s8 rigerr" >"$T/jscen"
out=$(run TA e24-resident 2>&1)
check "a judge rig error (the resident guard) halts as a rig error" "$?/$(grep -c 'RIG_ERROR judge26.py' "$T/out/HALT")" "1/1"
reset
bins_sha
echo "e24-lease 192 9 ta-s9 false none" >"$T/jscen"
out=$(run TA e24-lease 2>&1)
check "a none label halts (exit 4, HALT), nothing after it" \
  "$?/$(grep -c 'e24-lease HALT none N=192 seed=9' <<<"$out")/$(rungs | tr ';' '\n' | tail -1)" "4/1/e24-lease 192 tag=ta-s9 wu=1200 km=1"
rm -f "$T/out/HALT"
echo "investigated: driver stall, issue filed" >"$T/out/none-ack-TA-e24-lease"
echo "e24-lease 256 7 ta-s7 false none" >>"$T/jscen"
out=$(run TA e24-lease 2>&1)
check "with none-ack-STAGE-ARM the chain goes on past a later none (one ACKED line), the halted rung not run again" \
  "$?/$(grep -c 'e24-lease N=256 seed=7 tag=ta-s7 none ACKED (investigated: driver stall, issue filed)' <<<"$out")/$(grep -c 'rung e24-lease 192 .*seed=9' "$T/calls")" "0/1/1"

fi
if want H; then
echo "H"
reset
bins_sha
echo "e26-host 256 1 h repeat" >"$T/dscen"
echo "e26-host 320 fail" >"$T/rscen"
out=$(run H 2>&1)
check "H: exit 0" "$?" "0"
check "H: the e26-host calibration first, then the ladder from two rungs below 192 (128), seed 1 up to the first fail" \
  "$(calls_of baseline)/$(rungs | cut -d';' -f1-6)" \
  "baseline default e26-host E26=1;/e26-host 128 tag=h wu=1200 km=1;e26-host 160 tag=h wu=1200 km=1;e26-host 192 tag=h wu=1200 km=1;e26-host 224 tag=h wu=1200 km=1;e26-host 256 tag=h wu=1200 km=1;e26-host 256 tag=h-repeat wu=2400 km=2"
check "H: verdict.py's drift repeat at 1200 s: -repeat, warm-up x2, K x2; then seeds 2 and 3 at the highest hold" \
  "$(rungs | cut -d';' -f7-)" "e26-host 288 tag=h wu=1200 km=1;e26-host 320 tag=h wu=1200 km=1;e26-host 288 tag=h-s2 wu=1200 km=1;e26-host 288 tag=h-s3 wu=1200 km=1;"
check "H: e15-host.slice stopped at each e26-host rung's start and end (and around the calibration)" \
  "$(grep -c '^slice-stop' "$T/calls")/$(awk '/^rung /{r=NR} /^slice-stop/{if (r && NR == r + 1) a++} END{print a}' "$T/calls")" "22/10"

fi
if want X1; then
echo "X1"
reset
bins_sha
out=$(run X1 2>&1)
check "X1: exit 0, the host shipped after it (SMT on, no record, every policy back)" \
  "$?/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)" "0/on/0/0/0/shipped"
check "X1: SMT off, then pin; unpin, then SMT on; the pin again for the SMT-on baselines; unpin last" \
  "$(calls_of smt turbo)" "smt off;turbo pin 2700000;turbo unpin;smt on;turbo pin 2700000;turbo unpin;"
check "X1: the SMT-off calibration at pin2700-smtoff (cell A′'s pin2700 untouched), its rungs, then the SMT-on ones" \
  "$(calls_of baseline)/$(rungs)" \
  "baseline pin2700-smtoff e24-resident E26=1;/e24-resident 384 tag=x1off wu=1200 km=1;e24-resident 448 tag=x1off wu=1200 km=1;e24-resident 448 tag=x1off-s2 wu=1200 km=1;e24-resident 448 tag=x1off-s3 wu=1200 km=1;e24-resident 512 tag=x1off wu=1200 km=1;e24-resident 448 tag=x1on wu=1200 km=1;e24-resident 448 tag=x1on-s2 wu=1200 km=1;e24-resident 448 tag=x1on-s3 wu=1200 km=1;e24-resident 512 tag=x1on wu=1200 km=1;"
check "X1: every rung's busy clock checked (infolib.py clock, 2700 MHz)" \
  "$(grep -c 'clock 2700.0 MHz ok' <<<"$out")/$(find "$T"/runs/pin2700*/e24-resident -maxdepth 1 -name 'N[0-9]*-x1*.clock.json' | wc -l | tr -d ' ')" "9/9"
check "X1: the SMT-off calibration's runs clock-checked at the pin" "$(grep -c '^clock .* 2700.0 MHz ok' "$T/out/X1-cal-pin2700-smtoff-e24-resident.log")" "2"
check "X1: the policy check after the SMT-on switch and at the restore (all 96)" \
  "$(grep -c 'POLICIES .*: all 96 back at the snapshot' <<<"$out")" "2"
check "X1: one N = 1 check rung at pin2700 after the second pin, before the SMT-on rungs, its probes guard-checked" \
  "$(calls_of classprobe)/$(awk '/^turbo pin/{p++} /^classprobe/{c=p} /^rung .* tag=x1on/ && !r {r=NR} /^classprobe/{cl=NR} END{print c, (cl < r)}' "$T/calls")/$(grep -c 'judge pin2700/e24-resident/N1-x1on-check-.* --guard-only' "$T/calls")" \
  "classprobe pin2700 e24-resident tag=x1on-check;/2 1/2"
reset
bins_sha
echo "e24-resident x1on-check build 180" >"$T/pscen"
out=$(run X1 2>&1)
check "X1: the SMT-on check rung beyond n1_thresholds.pin2700 halts (exit 4), no SMT-on rung, the host restored" \
  "$?/$(grep -c 'e24-resident .* N=1 check beyond its threshold' "$T/out/HALT")/$(rungs x1on)/$(host_state)" "4/1//on/0/0/0"
reset
bins_sha
echo "e24-resident 448 2 x1off-s2 1" >"$T/xscen"
out=$(run X1 2>&1)
check "X1 trap unpins then turns SMT on after a failed rung (exit 1, HALT; switch calls in that order)" \
  "$?/$(grep -c 'RIG_ERROR rung.sh exit 1' "$T/out/HALT")/$(calls_of smt turbo)" \
  "1/1/smt off;turbo pin 2700000;turbo unpin;smt on;"
check "X1 trap: the host is as shipped after the failed rung (SMT on, no record, every policy back, no RESTORE FAILED)" \
  "$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)/$(grep -c 'RESTORE FAILED' "$T/out/HALT")" "on/0/0/0/shipped/0"
reset
bins_sha
echo "e24-resident 512 1 x1on 1.0" >"$T/cscen"
out=$(run X1 2>&1)
check "X1: a busy clock below 98% of the pin halts (exit 4), then the trap unpins" \
  "$?/$(grep -c 'clock N=512 seed=1 2400.0 MHz, below 98% of the pin 2700 MHz' "$T/out/HALT")/$(host_state)" "4/1/on/0/0/0"
reset
bins_sha
out=$(UNPIN_BREAK=policy95:3700000 run X1 2>&1)
check "X1: a policy not back at its snapshot after the restore (policy95's max, which hostcheck.sh cannot see): RESTORE FAILED, exit 1" \
  "$?/$(grep -c 'POLICIES restore MISMATCH.*policy95 800000 3700000' <<<"$out")/$(grep -c 'RESTORE FAILED' "$T/out/HALT")" "1/1/1"
# review 5106278065: every stage after bringup, switches or none (TA, H, anchor, TC, D), compares with bring-up's
# snapshot before anything runs
for s in "${STAGES[@]:1}"; do
  reset
  bins_sha
  echo 3700000 >"$POL/policy95/scaling_max_freq"
  out=$(run "$s" 2>&1)
  check "$s refuses a host whose cpufreq policies drifted from bring-up's snapshot (policy95's max; min != max, so hostcheck.sh passes)" \
    "$?/$(grep -c 'REFUSED: the cpufreq policies differ from bring-up.*policy95 800000 3700000' <<<"$out")/$(calls_of smt turbo cstates c1e baseline classprobe rung)" "2/1/"
done
for s in TA D; do
  reset
  bins_sha
  echo 1200000 >"$POL/policy7/scaling_min_freq"
  out=$(run "$s" 2>&1)
  check "$s refuses a raised min (policy7 1200000, min != max) against bring-up's snapshot, nothing run" \
    "$?/$(grep -c 'REFUSED: the cpufreq policies differ from bring-up.*policy7 1200000 3800000' <<<"$out")/$(calls_of smt turbo cstates c1e baseline classprobe rung)" "2/1/"
done
reset
bins_sha
rm "$T/out/bringup-policies.shipped"
out=$(run X1 2>&1)
check "X1 refuses without bring-up's policy snapshot" "$?/$(calls_of smt turbo)" "2/"
reset
bins_sha
echo "e24-resident 448 2 x1off-s2 term" >"$T/xscen"
out=$(run X1 2>&1)
check "X1: a TERM during a rung: exit 1; smt off, pin, then the trap's unpin and SMT on; the host shipped" \
  "$?/$(calls_of smt turbo)/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)/$(rungs | tr ';' '\n' | grep -c .)" \
  "1/smt off;turbo pin 2700000;turbo unpin;smt on;/on/0/0/0/shipped/3"
reset
bins_sha
echo "e24-resident 448 2 x1off-s2 term" >"$T/xscen"
out=$(TERM_ON_UNPIN=1 run X1 2>&1)
check "X1: a second TERM during the restore's unpin does not cut it short (SMT on still runs; no RESTORE FAILED)" \
  "$?/$(calls_of smt turbo)/$(host_state)/$(grep -c 'RESTORE FAILED' "$T/out/HALT" 2>/dev/null || echo 0)" \
  "1/smt off;turbo pin 2700000;turbo unpin;smt on;/on/0/0/0/0"
# review 5106278061: a TERM while a restore helper runs cuts it short; its flag is still set, so the EXIT trap runs it
# again and the host ends as shipped
reset
bins_sha
out=$(TERM_IN=unpin run X1 2>&1)
check "X1: a TERM during the unpin between the settings (cut short): the trap unpins again, then SMT on; the host shipped" \
  "$?/$(calls_of smt turbo)/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)/$(grep -c 'RESTORE FAILED' "$T/out/HALT" 2>/dev/null || echo 0)" \
  "1/smt off;turbo pin 2700000;turbo unpin;turbo unpin;smt on;/on/0/0/0/shipped/0"
reset
bins_sha
out=$(TERM_IN=on run X1 2>&1)
check "X1: a TERM during SMT on between the settings (cut short): the trap turns SMT on again; the host shipped" \
  "$?/$(calls_of smt turbo)/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)/$(grep -c 'RESTORE FAILED' "$T/out/HALT" 2>/dev/null || echo 0)" \
  "1/smt off;turbo pin 2700000;turbo unpin;smt on;smt on;/on/0/0/0/shipped/0"
reset
bins_sha
out=$(CAL_AM=1.0 run X1 2>&1)
check "X1: a calibration run's busy clock below 98% of the pin halts (exit 4), no rung, not live, the host restored" \
  "$?/$(grep -c 'clock in the pin2700-smtoff calibration: .*2400.0 MHz, below 98% of the pin 2700 MHz' "$T/out/HALT")/$(rungs)/$([ -e "$T/out/baseline-pin2700-smtoff-e24-resident.live" ] && echo live)/$(host_state)" \
  "4/1///on/0/0/0"
reset
bins_sha
out=$(CAL_AM=1.0 run Cp-smoke 2>&1)
check "Cp-smoke: a low clock in a lowduty-pin2700 calibration halts too" "$?/$(grep -c 'clock in the lowduty-pin2700 calibration' "$T/out/HALT")/$(rungs)" "4/1/"
reset
bins_sha
rm "$T/e24out/baseline-pin2700-e24-resident.live"
out=$(run X1 2>&1)
check "X1 refuses when E24's pin2700 calibration (the SMT-on baselines') is not live pinned; nothing switched" \
  "$?/$(calls_of smt turbo rung)" "2/"
e24live

fi
if want anchor; then
echo "anchor"
reset
bins_sha
out=$(BURN_WAIT=94 run anchor 2>&1)
rc=$?
alive=0
while read -r p; do kill -0 "$p" 2>/dev/null && alive=$((alive + 1)); done <"$T/burn.pids"
check "anchor: without stress-ng, one SCHED_IDLE taskset busy loop per CPU outside cpu0's core (0,48), all killed after" \
  "$rc/$(grep -c "BURNERS taskset SCHED_IDLE on CPUs 1-47,49-95 (94 processes); cpu0's core (0,48) free" <<<"$out")/$(grep -c 'BURNERS stopped (94)' <<<"$out")/$alive" \
  "0/1/1/0"
check "anchor: every burner under chrt -i 0, none on cpu0 or cpu48" \
  "$(grep -c '^chrt -i 0 taskset$' "$T/calls")/$(grep -c '^taskset -c \(0\|48\)$' "$T/calls")/$(grep -c '^taskset -c ' "$T/calls")" "94/0/94"
check "anchor: anchor-burner.txt records the burner, its CPUs, SCHED_IDLE and the free core" "$(cat "$T/out/anchor-burner.txt")" \
  "taskset 94 CPUs (1-47,49-95) at SCHED_IDLE (chrt -i 0); cpu0's core (0,48) unburned; the calibration not pinned to it (systemd-run units do not inherit the chain's affinity)"
check "anchor: the calibration at point anchor (cell A's default calibration untouched)" "$(calls_of baseline)" \
  "baseline anchor e24-resident E26=1;"
reset
bins_sha
out=$(BASELINE_FAIL="anchor e24-resident" run anchor 2>&1)
rc=$?
alive=0
while read -r p; do kill -0 "$p" 2>/dev/null && alive=$((alive + 1)); done <"$T/burn.pids"
check "anchor: a failed calibration halts and the trap kills every burner" "$rc/$alive/$(grep -c 'BURNERS stopped (94)' <<<"$out")" "1/0/1"
reset
bins_sha
out=$(BURN_WAIT=1 SNG="$T/stress-ng" run anchor 2>&1)
rc=$?
alive=0
while read -r p; do kill -0 "$p" 2>/dev/null && alive=$((alive + 1)); done <"$T/burn.pids"
check "anchor with stress-ng: one SCHED_IDLE stress-ng on the CPUs outside cpu0's core, killed after" \
  "$rc/$(calls_of chrt stress-ng)/$alive/$(cut -d' ' -f1-4 "$T/out/anchor-burner.txt")" \
  "0/chrt -i 0 stress-ng;stress-ng --cpu 94 --taskset 1-47,49-95;/0/stress-ng 94 CPUs (1-47,49-95)"

fi
if want X2; then
echo "TC and X2"
reset
bins_sha
out=$(run TC e24-sbx 2>&1)
check "TC: lowduty, seeds 7 8 9 at 512 768 1024 1280, warm-up 3600, K x2" "$?/$(rungs | tr ';' '\n' | sort -u | wc -l | tr -d ' ')/$(rungs | cut -d';' -f1)" \
  "0/12/e24-sbx 512 tag=tc-s7 wu=3600 km=2"
reset
bins_sha
out=$(run X2 2>&1)
check "X2: exit 0, cpuidle restored" "$?/$(host_state)" "0/on/0/0/0"
check "X2: base, deep, shallow in turn (cstates.sh), base after each" "$(calls_of cstates)" "cstates deep;cstates base;cstates shallow;cstates base;"
check "X2: per setting one check rung per arm, then 1024 x seeds 1 2 per arm" "$(calls_of classprobe | tr ';' '\n' | awk '{print $3, $4}' | tr '\n' ';')/$(rungs | tr ';' '\n' | grep -c '1024 tag=x2')" \
  "e24-sbx tag=x2base-check;e24-resident tag=x2base-check;e24-sbx tag=x2deep-check;e24-resident tag=x2deep-check;e24-sbx tag=x2shallow-check;e24-resident tag=x2shallow-check;/12"
check "X2: c1e.sh status at the start and before every rung" "$(grep -c '^c1e status' "$T/calls")/$(grep -c c1e_promotion "$T/out/X2-deep-c1e.log")" "13/4"
check "X2: the manipulation check after each deep and shallow rung" "$(grep -c 'manipulation deep pass\|manipulation shallow pass' <<<"$out")" "8"
reset
bins_sha
out=$(TERM_IN=base run X2 e24-sbx 2>&1)
check "X2: a TERM during cstates.sh base after deep (cut short): the trap runs base again; every state enabled, no record (review 5106278061)" \
  "$?/$(calls_of cstates)/$(host_state)/$(grep -c 'RESTORE FAILED' "$T/out/HALT" 2>/dev/null || echo 0)" \
  "1/cstates deep;cstates base;cstates base;/on/0/0/0/0"
reset
bins_sha
out=$(C1E_ON=1 run X2 2>&1)
check "X2 refuses when c1e.sh shows C1E auto-promotion on for a package (ruling R23): exit 2, HALT, nothing switched or run" \
  "$?/$(grep -c 'REFUSED: C1E auto-promotion is on' <<<"$out")/$(grep -c 'C1E auto-promotion on (package 1 cpu 48' "$T/out/HALT")/$(calls_of cstates classprobe rung)" "2/1/1/"
reset
bins_sha
echo "e24-sbx 1024 1 0 0 0 1000" >"$T/mscen"
out=$(run X2 2>&1)
check "X2 halts on a failed manipulation check (deep: POLL + C1 + C1E 0% passes; shallow: C6 100% fails), base restored" \
  "$?/$(grep -c 'manipulation check shallow N=1024 seed=1: fail C6 share 1.0000' "$T/out/HALT")/$(rungs | tr ';' '\n' | tail -1)/$(host_state)/$(calls_of cstates | tr ';' '\n' | tail -1)" \
  "4/1/e24-sbx 1024 tag=x2shallow wu=3600 km=2/on/0/0/0/cstates base"
reset
bins_sha
echo "e24-resident 1024 1 first invalid" >"$T/ascen"
out=$(run X2 e24-resident 2>&1)
check "X2: a resident age check failed once: verdict.py's -w2 re-run at 7200 s" \
  "$?/$(rungs | cut -d';' -f1-3)" "0/e24-resident 1024 tag=x2base wu=3600 km=2;e24-resident 1024 tag=x2base-w2 wu=7200 km=2;e24-resident 1024 tag=x2base-s2 wu=3600 km=2"
reset
bins_sha
printf 'e24-resident 1024 2 first invalid\ne24-resident 1024 2 w2 invalid\n' >"$T/ascen"
out=$(run X2 e24-resident 2>&1)
check "X2: a resident age check failed twice halts" "$?/$(grep -c 'verdict.py: age check failed twice (N=1024 seed=2)' "$T/out/HALT")/$(host_state)" "4/1/on/0/0/0"

fi
if want Cp; then
echo "D, Cp-smoke, Cp"
reset
bins_sha
out=$(run D 2>&1)
check "D: exit 0; the midduty calibrations first" "$?/$(calls_of baseline)" \
  "0/baseline midduty e24-resident E26=1;baseline midduty e24-sbx E26=1;baseline midduty e24-lease E26=1;"
reset
bins_sha
python3 - "$T/pred.json" <<'P'
import json, sys
d = json.load(open(sys.argv[1])); del d["cells"]["D"]["e24-lease"]; json.dump(d, open(sys.argv[1], "w"))
P
out=$(run D 2>&1)
check "D refuses a missing start range after its calibrations (written from them, R28), before any rung, the reason logged" \
  "$?/$(calls_of baseline rung)/$(grep -c 'REFUSED: no start rung .*cells.D.e24-lease.range.*no cells.D.e24-lease.range' <<<"$out")" \
  "2/baseline midduty e24-resident E26=1;baseline midduty e24-sbx E26=1;baseline midduty e24-lease E26=1;/1"
pred true true true true
reset
bins_sha
out=$(run D 2>&1)
check "D: start two rungs below each range (resident 384 -> 256, sbx 320 -> 256)" \
  "$(rungs e24-resident | cut -d';' -f1)/$(rungs e24-sbx | cut -d';' -f1)" "e24-resident 256 tag=d wu=7200 km=2/e24-sbx 256 tag=d wu=3600 km=2"
d_res=$(rungs 'rung e24-resident' | tr ';' '\n' | grep -c . )
check "resident rungs in Cp and D get 7200 s (D: every resident rung 7200, every other 3600)" \
  "$(rungs 'rung e24-resident' | tr ';' '\n' | grep -c 'wu=7200')/$d_res/$(rungs 'rung e24-s\|rung e24-l' | tr ';' '\n' | grep -v '^$' | grep -vc 'wu=3600')" "$d_res/$d_res/0"
reset
bins_sha
out=$(run Cp-smoke 2>&1)
check "Cp-smoke: pinned; the two calibrations; N = 3072 resident and sbx, 7200 s, unmeasured; unpinned after" \
  "$?/$(calls_of turbo baseline)/$(rungs)/$(host_state)" \
  "0/turbo pin 2700000;baseline lowduty-pin2700 e24-resident E26=1;baseline lowduty-pin2700 e24-sbx E26=1;turbo unpin;/e24-resident 3072 tag=cpsmoke wu=7200 km=2;e24-sbx 3072 tag=cpsmoke wu=7200 km=2;/on/0/0/0"
: >"$T/calls"
out=$(run Cp 2>&1)
check "Cp after the smoke: the smoke's calibrations reused (live pinned), lease calibrated; exit 0" \
  "$?/$(calls_of baseline)" "0/baseline lowduty-pin2700 e24-lease E26=1;"
check "resident rungs in Cp and D get 7200 s (Cp: resident from 768 at 7200, sbx and lease at 3600)" \
  "$(rungs 'rung e24-resident' | cut -d';' -f1)/$(rungs 'rung e24-resident' | tr ';' '\n' | grep -c 'wu=3600')/$(rungs 'rung e24-sbx' | cut -d';' -f1)/$(rungs 'rung e24-lease' | tr ';' '\n' | grep -c 'wu=7200')" \
  "e24-resident 768 tag=cp wu=7200 km=2/0/e24-sbx 1536 tag=cp wu=3600 km=2/0"
check "Cp: unpinned, every policy back" "$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)" "on/0/0/0/shipped"

fi
if want bringup; then
echo "bring-up"
reset
rm -f "$T/root/corpora/midduty/band.json" # not extracted yet: bring-up runs midduty.sh
mkdir -p "$T/sys/module/overlay/parameters"
echo Y >"$T/sys/module/overlay/parameters/index"
out=$(run bringup 2>&1)
check "bringup: exit 0, the host shipped after it" "$?/$(host_state)/$([ "$(shipped_sum)" = "$SHIPPED" ] && echo shipped)" "0/on/0/0/0/shipped"
check "bringup: the checks in order (midduty before setup, so setup.sh 8d records its corpus; live tests, X1 dry run, c1e, cpuidle deep and shallow)" \
  "$(calls_of grubdefault df midduty setup hostlive nscost smt turbo pincheck c1e cstates cstate)" \
  "grubdefault ;df $T/root;midduty ;setup ;hostlive ;nscost 500;smt off;turbo pin 2700000;pincheck 2700000;turbo status;turbo unpin;smt on;c1e status;cstates deep;cstate start bringup-cpuidle-deep 60;cstates base;cstates shallow;cstate start bringup-cpuidle-shallow 60;cstates base;"
check "bringup: rung.sh's own pin check (lib.sh e15_pin_bad) passes on the SMT-off pinned host (48 online), and the snapshot is written" \
  "$(grep -c "rung.sh's pin check: pinned (SMT off)" "$T/out/bringup-x1dry.log")/$(wc -l <"$T/out/bringup-policies.shipped" | tr -d ' ')" "1/96"
check "bringup records the per-Exec unshare -m cost with 500 overlays mounted (nscost.sh)" \
  "$(grep -c '^nscost: unshare -m true: 0 overlays .* ms, 500 overlays .* ms' "$T/out/bringup-nscost.log")" "1"
check "bringup records the overlay module's index parameter (review 5106278067)" \
  "$(grep -c "^overlay index=Y ($T/sys/module/overlay/parameters/index)\$" "$T/out/bringup-ovlindex.log")" "1"
check "bringup writes binaries.sha256 last (four binaries) and records the anchor's burner" \
  "$(wc -l <"$T/out/binaries.sha256" | tr -d ' ')/$(cat "$T/out/anchor-burner.txt")" "4/taskset"
reset
echo "e15-driver-e24 v2" >"$T/bin/e15-driver-e24"
out=$(run bringup 2>&1)
check "bringup: E24's binaries not as E24's bring-up recorded them: fails first, HALT, no binaries.sha256" \
  "$?/$(calls_of grubdefault setup smt)/$([ -e "$T/out/binaries.sha256" ] && echo sha)/$(grep -c '^bringup - .* bring-up check e24-sha failed' "$T/out/HALT")" "1///1"
echo "e15-driver-e24 v1" >"$T/bin/e15-driver-e24"
# shellcheck disable=SC2016 # the literal line in chain.sh
check "every rung goes through rung-k.sh (E15's unseeded rule) around E24's rung-grace.sh (the grace-end re-run)" \
  "$(grep -c '^RUNG=${E26_RUNG:-bash $HERE/rung-k.sh}$' "$CHAIN")/$(grep -c 'GRACE=${E26_RUNG_GRACE:-bash $SRC/e24/rig/rung-grace.sh}' "$RIG/rung-k.sh")" "1/1"
reset
cp "$T/grubdefault" "$T/grubdefault.keep"
# shellcheck disable=SC2016
printf '#!/usr/bin/env bash\necho "grubdefault $*" >>"$STUB_CALLS"\necho "set default=\\"gnulinux-advanced-x>gnulinux-6.8.0-160-generic-advanced-x\\""\n' >"$T/grubdefault"
out=$(run bringup 2>&1)
check "bringup: GRUB's default entry names another kernel (the hold is off): fails at khold, HALT, setup never runs" \
  "$?/$(calls_of setup smt)/$(grep -c '^bringup - .* bring-up check khold failed' "$T/out/HALT")/$(grep -c 'does not name the running kernel 6.8.0-155-generic' "$T/out/bringup-khold.log")" "1//1/1"
cp "$T/grubdefault.keep" "$T/grubdefault"

fi

echo
if [ "$fails" = 0 ]; then echo "chain.test.sh: all passed"; else echo "chain.test.sh: $fails FAILED"; fi
[ "$fails" = 0 ]
