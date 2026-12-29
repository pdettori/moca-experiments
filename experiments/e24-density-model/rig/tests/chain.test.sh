#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/chain.test.sh: chain.sh's stages, guards, seeds, halts and idempotence, and
# rung-grace.sh's grace-end re-run, with stub commands (E24_RUNG, E24_LADDER, E24_BASELINE, E24_SETUP, E24_SNAPSHOT,
# E24_JUDGE: its calls in $T/jcalls, so the other calls read as before; E24_MEASURED_DELTA: its calls in $T/mcalls, and
# each rung's and ladder's E15_WS_DELTA_MB and E15_K_MULT in $T/dcalls),
# cap.sh and turbo.sh on fake /proc and /sys roots (cpufreq policies and cpu0's base_frequency for cell A′'s pin and
# clock check; the ladder stub writes each rung's samples.jsonl, params.json and perf.jsonl from $T/cscen), a fake
# predictions.json and a sudo stub. Nothing waits on a clock.
# Run: bash experiments/e24-density-model/rig/tests/chain.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG=$HERE/..
CHAIN=$RIG/chain.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/out" "$T/runs" "$T/path" "$T/proc" "$T/snap" "$T/state" \
  "$T/sys/devices/system/cpu/cpu0/cpufreq" "$T/sys/devices/system/cpu/intel_pstate"
echo intel_pstate >"$T/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver"
BASEF=$T/sys/devices/system/cpu/cpu0/cpufreq/base_frequency
echo 2400000 >"$BASEF"
NT=$T/sys/devices/system/cpu/intel_pstate/no_turbo
echo 0 >"$NT"
# two cpufreq policies, cpuinfo range 800000-3800000 kHz, scaling range the whole of it (turbo.sh pin and unpin)
POL=$T/sys/devices/system/cpu/cpufreq
for p in 0 1; do
  mkdir -p "$POL/policy$p"
  echo 800000 >"$POL/policy$p/cpuinfo_min_freq"
  echo 3800000 >"$POL/policy$p/cpuinfo_max_freq"
  echo 800000 >"$POL/policy$p/scaling_min_freq"
  echo 3800000 >"$POL/policy$p/scaling_max_freq"
done
# pol: policy0's scaling range, "MIN/MAX"
pol() { echo "$(cat "$POL/policy0/scaling_min_freq")/$(cat "$POL/policy0/scaling_max_freq")"; }
for b in microvm-worker-e24 null-responder-e24 e15-driver-e24; do echo "$b v1" >"$T/bin/$b"; done
PIN=0123456789abcdef0123456789abcdef01234567
pins() { printf 'E24_MOCA_PIN=%s\n' "$1" >"$T/pins.sh"; }
pins 0000000000000000000000000000000000000000
# host FULL|CAPPED [MEMAVAILABLE_KB]: the fake /proc (MemTotal 377 or 188 GiB; mem=192G on the capped command line).
host() {
  local kb=395316224 cmd="ro quiet"
  [ "$1" = full ] || { kb=197132288; cmd="ro quiet mem=192G"; }
  printf 'MemTotal:       %s kB\nMemFree:        1000 kB\nMemAvailable:   %s kB\n' "$kb" "${2:-150000000}" >"$T/proc/meminfo"
  echo "BOOT_IMAGE=/vmlinuz $cmd" >"$T/proc/cmdline"
}
# pred SEALED CAPPED_SEALED [AP_SEALED]: the fake predictions.json (ruling R1's schema; cell A′'s ap_sealed, default false).
pred() {
  cat >"$T/pred.json" <<J
{"sealed": $1, "capped_sealed": $2, "ap_sealed": ${3:-false},
 "cells": {"A": {"e24-resident": {"range": [448, 512], "label": "cpu"}, "e24-sbx": {"range": [128, 192], "label": "cpu"},
                 "e24-lease": {"range": [256, 320], "label": "cpu"}},
           "B": {"e24-resident": {"range": [448, 512], "label": "cpu"}},
           "C": {"e24-resident": {"range": [1024, 1280], "label": "memory_host"},
                 "e24-sbx": {"range": [1280, 1536], "label": "cpu"}, "e24-lease": {"range": [1280, 1536], "label": "cpu"}},
           "Ap": {"e24-resident": {"range": [384, 448], "label": "cpu"}, "e24-sbx": {"range": [128, 192], "label": "cpu"},
                  "e24-lease": {"range": [256, 320], "label": "cpu"}}},
 "freq": {}, "claims": {}, "model": {"cells": {}, "crossover_duty": 0.04}}
J
}
pred false false

# Stubs. Every call is a line in $STUB_CALLS.
cat >"$T/rung" <<'S'
#!/usr/bin/env bash
echo "rung $1 $2 $3 tag=${E15_TAG:-} seed=${E15_SEED:-} wu=${E15_WARMUP_S:-} grace=${E15_GRACE_S:-} E24=${E24:-}${E15_K_MULT:+ km=$E15_K_MULT}" >>"$STUB_CALLS"
d=$E24_RUNS/$3/$1/N$2${E15_TAG:+-$E15_TAG}
mkdir -p "$d"
echo "2026-12-18T00:00:00Z microvm-worker: relay=127.0.0.1:9643 lease=on lease_fpr_order=kernel" >"$d/worker.log"
echo "rung $1 $2 $3 tag=${E15_TAG:-} delta=${E15_WS_DELTA_MB:-} km=${E15_K_MULT:-}" >>"$DCALLS"
echo "rung $1 $2 no_turbo=$(cat "$NT_FILE") pin=$(cat "$POL_DIR/policy0/scaling_min_freq")/$(cat "$POL_DIR/policy0/scaling_max_freq")" >>"$TCALLS"
[ "$1 $2 $3" != "${RUNG_FAIL:-}" ] || exit 1
S
cat >"$T/baseline" <<'S'
#!/usr/bin/env bash
echo "baseline $1 $2 E24=${E24:-}" >>"$STUB_CALLS"
echo "baseline $1 $2 delta=${E15_WS_DELTA_MB:-}" >>"$DCALLS"
mkdir -p "$E24_RUNS/$1/$2/N1"
# as baseline.py lists its runs: two evaluable seeds (rig paths), seed 2 skipped by tag, one class probe
r=/srv/e15/runs/$1/$2
printf '{"from": "%s %s no_turbo=%s", "pin": "%s", "runs": [{"dir": "%s/N1-s1"}, {"dir": "%s/N1-s3"}], "evaluable": [{"seed": 1, "dir": "%s/N1-s1"}], "skipped": [{"seed": 2, "tag": "s2"}], "probe_runs": [{"dir": "%s/N1-probe-build"}]}\n' \
  "$1" "$2" "$(cat "$NT_FILE")" "$(cat "$POL_DIR/policy0/scaling_min_freq")/$(cat "$POL_DIR/policy0/scaling_max_freq")" \
  "$r" "$r" "$r" "$r" >"$E24_RUNS/$1/$2/N1/baseline.json"
S
# The judge stub: one line per call in $JUDGE_CALLS (the rung dir under $E24_RUNS); exit 3 when the dir's name is in
# $JUDGE_FAIL.
cat >"$T/judge" <<'S'
#!/usr/bin/env bash
echo "judge ${1#"$E24_RUNS"/} $2${3:+ $3}" >>"$JUDGE_CALLS"
case " ${JUDGE_FAIL:-} " in *" $(basename "$1") "*) echo "judge.py: rig error: resident guard: lease ends idle=1" >&2; exit 3 ;; esac
exit 0
S
# The ladder stub: one ladder.sh call (E15_LADDER_RUNGS is one rung). Its verdict is the last line of $SCEN matching
# "ARM N SEED VERDICT", else "ARM * * upto:M" (holds up to M, cpu above), else hold. VERDICT: hold | fail:LABEL | none
# (exit 4) | none-nojson (exit 4, no ladder.json) | rigerr (exit 1, no ladder.json) | stale (exit 1 after writing a
# ladder.json that says the rung held).
# The rung directory gets cell A′'s clock inputs: samples.jsonl's first line re-based as rung.sh leaves it (origin, the
# launch, 1000; the driver's t0 1003), params.json (the call's warm-up, window 900) and perf.jsonl: three rows inside the
# window (t0 = 1000 + warm-up + 0, 300, 600; 60 s each) at aperf_mperf IN and three outside it (one before, one
# straddling its end, one at its end) at OUT, "IN OUT" the last line of $CSCEN matching "ARM N SEED IN OUT" (N, SEED
# may be *), else "1.125 0.5" (2700 MHz at base 2400000 kHz inside); "-" writes no rows there.
# Two more VERDICTs hold with a counted record elsewhere, as ladder.sh and rung-grace.sh leave it. repeat: the drift
# repeat N<n>[-tag]-repeat is the row's dir, warm-up doubled, the clock inputs in its own window and low rows (1.0) in
# the first warm-up's window; the first record N<n>[-tag] is low (1.0) in its window. grace: N<n>[-tag] is a symlink to
# the re-run N<n>[-tag]-g900 (the clock inputs); the first record N<n>[-tag]-g300 is low (1.0) in its window.
cat >"$T/ladder" <<'S'
#!/usr/bin/env bash
point=$1 arm=$2 n=$E15_LADDER_RUNGS seed=${E15_SEED:-1} tag=${E15_LADDER_TAG:-}
echo "ladder $point $arm $n s$seed tag=$tag wu=${E15_WARMUP_S:-} rung=$(basename "${E15_RUNG:-}") E24=${E24:-} km=${E15_K_MULT:-}" >>"$STUB_CALLS"
echo "ladder $arm $n s$seed delta=${E15_WS_DELTA_MB:-} km=${E15_K_MULT:-}" >>"$DCALLS"
echo "ladder $arm $n s$seed no_turbo=$(cat "$NT_FILE") pin=$(cat "$POL_DIR/policy0/scaling_min_freq")/$(cat "$POL_DIR/policy0/scaling_max_freq")" >>"$TCALLS"
v=$(awk -v a="$arm" -v n="$n" -v s="$seed" '$1 == a && $2 == n && $3 == s { v = $4 } END { print v }' "$SCEN")
if [ -z "$v" ]; then
  m=$(awk -v a="$arm" '$1 == a && $2 == "*" { sub("upto:", "", $4); v = $4 } END { print v }' "$SCEN")
  v=hold
  [ -z "$m" ] || [ "$n" -le "$m" ] || v=fail:cpu
fi
holds=false lab=null by=fail rc=0
case "$v" in
hold | stale | repeat | grace) holds=true by=top_of_ladder ;;
fail:*) lab="\"${v#fail:}\"" ;;
none) lab='"none"' by=none rc=4 ;;
rigerr) exit 1 ;;
none-nojson) exit 4 ;;
esac
dir=$E24_RUNS/$point/$arm/N$n${tag:+-$tag}
c=$(awk -v a="$arm" -v n="$n" -v s="$seed" '$1 == a && ($2 == n || $2 == "*") && ($3 == s || $3 == "*") { v = $4 " " $5 } END { print v }' "$CSCEN")
[ -n "$c" ] || c="1.125 0.5"
wu=${E15_WARMUP_S:-1200}
# fix DIR WARMUP IN OUT: DIR's clock inputs (origin 1000, the window [1000 + WARMUP, 1000 + WARMUP + 900]).
fix() {
  local s0=$((1000 + $2))
  mkdir -p "$1"
  printf '{"t":0.5,"ts":1003.5,"t_launch":3.5}\n' >"$1/samples.jsonl"
  printf '{"warmup_s": %s, "window_s": 900}\n' "$2" >"$1/params.json"
  : >"$1/perf.jsonl"
  [ "$3" = - ] || for k in 0 300 600; do
    printf '{"t0": %s, "secs": 60, "aperf_mperf": %s}\n' $((s0 + k)) "$3"
  done >>"$1/perf.jsonl"
  [ "$4" = - ] || for t in $((s0 - 70)) $((s0 + 870)) $((s0 + 900)); do
    printf '{"t0": %s, "secs": 60, "aperf_mperf": %s}\n' "$t" "$4"
  done >>"$1/perf.jsonl"
}
counted=$dir
case "$v" in
repeat)
  fix "$dir" "$wu" 1.0 -
  counted=$dir-repeat
  fix "$counted" $((wu * 2)) "${c% *}" "${c#* }"
  for k in 0 300 600; do
    printf '{"t0": %s, "secs": 60, "aperf_mperf": 1.0}\n' $((1000 + wu + k))
  done >>"$counted/perf.jsonl"
  ;;
grace)
  fix "$dir-g300" "$wu" 1.0 -
  fix "$dir-g900" "$wu" "${c% *}" "${c#* }"
  ln -sfn "$(basename "$dir")-g900" "$dir"
  ;;
*) fix "$dir" "$wu" "${c% *}" "${c#* }" ;;
esac
printf '{"point": "%s", "arm": "%s", "e24": {"stopped_by": "%s", "rungs": [{"n": %s, "holds": %s, "label": %s, "dir": "%s"}]}}\n' \
  "$point" "$arm" "$by" "$n" "$holds" "$lab" "$counted" >"$E24_RUNS/$point/$arm/ladder.json"
[ "$v" != stale ] || exit 1
exit "$rc"
S
# The measured_delta.py stub: one line per call in $MCALLS (the rung dir under $E24_RUNS); prints the last value $MSCEN
# gives that dir ("point/arm/N<n>[-tag] MIB"), else fails as measured_delta.py does without disk samples.
cat >"$T/mdelta" <<'S'
#!/usr/bin/env bash
r=${1#"$E24_RUNS"/}
echo "mdelta $r" >>"$MCALLS"
v=$(awk -v r="$r" '$1 == r { v = $2 } END { print v }' "$MSCEN")
[ -n "$v" ] || { echo "measured_delta: no disk_used_kb samples or no workspaces_precreated in $1" >&2; exit 1; }
echo "$v"
S
cat >"$T/setup" <<'S'
#!/usr/bin/env bash
echo "setup E24=${E24:-} profile=${E15_HOST_PROFILE:-}" >>"$STUB_CALLS"
S
cat >"$T/snapshot" <<'S'
#!/usr/bin/env bash
echo "snapshot $* E24=${E24:-} E17B=${E17B:-}" >>"$STUB_CALLS"
mkdir -p "$E24_SNAPDIR/$4" && echo '{}' >"$E24_SNAPDIR/$4/manifest.json"
S
cat >"$T/cap" <<'S'
#!/usr/bin/env bash
echo "cap $*" >>"$STUB_CALLS"
exec bash "$REAL_CAP" "$@"
S
# The turbo.sh stub runs the real one; PIN_SHORT (after a pin) and UNPIN_BREAK (after an unpin) then write that kHz to
# policy0's scaling_max_freq, as if something else changed the clock. PIN_PART=1: policy1's scaling_min_freq is not
# writable while the pin runs (a write failure part-way: policy0 already pinned), writable again after it.
cat >"$T/turbo" <<'S'
#!/usr/bin/env bash
echo "turbo $*" >>"$STUB_CALLS"
[ "$1 ${PIN_PART:-}" != "pin 1" ] || chmod 444 "$POL_DIR/policy1/scaling_min_freq"
bash "$REAL_TURBO" "$@"
rc=$?
[ "$1 ${PIN_PART:-}" != "pin 1" ] || chmod 644 "$POL_DIR/policy1/scaling_min_freq"
[ "$1" != pin ] || [ -z "${PIN_SHORT:-}" ] || echo "$PIN_SHORT" >"$POL_DIR/policy0/scaling_max_freq"
[ "$1" != unpin ] || [ -z "${UNPIN_BREAK:-}" ] || echo "$UNPIN_BREAK" >"$POL_DIR/policy0/scaling_max_freq"
exit "$rc"
S
for c in sudo reboot; do
  # shellcheck disable=SC2016 # the stub's body, expanded when it runs
  printf '#!/usr/bin/env bash\necho "%s $*" >>"$STUB_CALLS"\n[ -z "${SUDO_OUT:-}" ] || printf "%%s\\n" "$SUDO_OUT" >&2\n[ "$1 ${SUDO_FAIL:-}" != "-n 1" ] || exit 1\n' "$c" >"$T/path/$c"
done
chmod +x "$T"/mdelta "$T"/rung "$T"/baseline "$T"/ladder "$T"/setup "$T"/snapshot "$T"/cap "$T"/turbo "$T"/judge "$T"/path/*
# perfsample.sh's event list (experiments/e16-low-duty/rig/perfsample.sh), the bring-up check's
PERFSAMPLE=$RIG/../../e16-low-duty/rig/perfsample.sh
PERF="sudo -n perf stat -a -x, -e cycles,instructions,LLC-loads,LLC-load-misses,msr/aperf/,msr/mperf/,uncore_imc/cas_count_read/,uncore_imc/cas_count_write/ sleep 1"
: >"$T/calls"
: >"$T/jcalls"
: >"$T/scen"
: >"$T/dcalls"
: >"$T/mcalls"
: >"$T/mscen"
: >"$T/tcalls"
: >"$T/cscen"
run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" SCEN="$T/scen" CSCEN="$T/cscen" NT_FILE="$NT" POL_DIR="$POL" REAL_CAP="$RIG/cap.sh" REAL_TURBO="$RIG/turbo.sh" \
    JUDGE_CALLS="$T/jcalls" E24_JUDGE="$T/judge" E24_PERFSAMPLE="${PERFSAMPLE_AT:-$PERFSAMPLE}" \
    DCALLS="$T/dcalls" MCALLS="$T/mcalls" MSCEN="$T/mscen" E24_MEASURED_DELTA="$T/mdelta" TCALLS="$T/tcalls" \
    E24_OUT="${OUT_AT:-$T/out}" E24_BIN="$T/bin" E24_RUNS="$T/runs" E24_PROC="$T/proc" E24_SYS="$T/sys" E24_SNAPDIR="$T/snap" \
    E24_PINS="$T/pins.sh" E24_PREDICTIONS="$T/pred.json" E24_MANIFEST="$T/state/manifest.md" \
    E24_RUNG="$T/rung" E24_LADDER="$T/ladder" E24_BASELINE="$T/baseline" E24_SETUP="$T/setup" E24_SNAPSHOT="$T/snapshot" \
    E24_CAP="$T/cap" E24_TURBO="$T/turbo" bash "$CHAIN" "$@"
}
calls() { tr '\n' ';' <"$T/calls"; }
jcalls() { tr '\n' ';' <"$T/jcalls"; }
ncalls() { grep -c "$1" "$T/calls"; }
dcalls() { grep "${1:-.}" "$T/dcalls" | tr '\n' ';'; }
mcalls() { tr '\n' ';' <"$T/mcalls"; }
reset() { : >"$T/calls"; : >"$T/jcalls"; : >"$T/dcalls"; : >"$T/mcalls"; : >"$T/tcalls"; }
# jget FILE EXPR: a value from a JSON file (python expression over d).
jget() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2"; }
host full

echo "usage and bring-up"
out=$(run bogus 2>&1)
check "unknown stage: usage, exit 2" "$?/$(calls)" "2/"
out=$(run smoke e24-bogus 2>&1)
check "unknown arm: exit 2, nothing run" "$?/$(calls)" "2/"
out=$(run bringup 2>&1)
check "bringup refuses the placeholder pin, nothing run" "$?/$(grep -c 'REFUSED.*placeholder' <<<"$out")/$(calls)" "2/1/"
pins "$PIN"
out=$(SUDO_FAIL=1 run bringup 2>&1)
check "bringup refuses when sudo -n perf stat fails, nothing built" "$?/$(grep -c 'REFUSED.*perf' <<<"$out")/$(calls)" \
  "2/1/$PERF;"
reset
for bad in '<not supported>,,uncore_imc/cas_count_read/,0,100.00,,' '<not counted>,,msr/mperf/,0,0.00,,'; do
  out=$(SUDO_OUT="$bad" run bringup 2>&1)
  check "bringup refuses when perf stat reports an event ${bad%%,*} (perfsample.sh's whole sample would be null), nothing built" \
    "$?/$(grep -c "REFUSED: perf stat reports events perfsample.sh needs as unusable: $bad" <<<"$out")/$(calls)" "2/1/$PERF;"
  reset
done
out=$(SUDO_OUT='1000,,cycles,1000,100.00,,' run bringup 2>&1)
check "bringup: counted events pass the perf check (exit 0)" "$?/$(grep -c REFUSED <<<"$out")" "0/0"
rm -f "$T"/out/bringup-*.done "$T/out/binaries.sha256"
rm -rf "$T/snap"/*
reset
out=$(PERFSAMPLE_AT="$T/no-perfsample.sh" run bringup 2>&1)
check "bringup refuses without perfsample.sh's event list (no perf call, nothing built)" \
  "$?/$(grep -c 'REFUSED: no perf stat event list in' <<<"$out")/$(calls)" "2/1/"
reset
out=$(JUDGE_FAIL=N1-e24banner run bringup 2>&1)
check "bringup: a tripped guard on the banner rung (judge.py --guard-only exit 3) fails the step as a rig error" \
  "$?/$(jcalls)/$(grep -c '^E24 bringup e24-resident banner RIG_ERROR judge.py --guard-only exit 3 on' <<<"$out")/$([ -e "$T/out/bringup-banner.done" ] && echo "done" || echo none)" \
  "1/judge default/e24-resident/N1-e24banner e24-resident --guard-only;/1/none"
rm -f "$T"/out/bringup-*.done "$T/out/binaries.sha256"
rm -rf "$T/snap"/*
reset
host capped
out=$(run bringup 2>&1)
check "bringup on the capped host: refused (host shape), nothing run" "$?/$(grep -c 'REFUSED.*MemTotal' <<<"$out")/$(calls)" "2/1/"
host full
out=$(run bringup 2>&1)
check "bringup: exit 0" "$?" "0"
check "bringup: perf, setup, the leaf, setup again, the banner rung" "$(calls)" \
  "$PERF;setup E24=1 profile=fresh-metal;snapshot --ram-mb 1024 --leaf e17b-01234567-1024 E24=1 E17B=1;setup E24=1 profile=fresh-metal;rung e24-resident 1 default tag=e24banner seed= wu=0 grace= E24=1;"
check "bringup: the banner rung's resident guard, judge.py --guard-only" "$(jcalls)" \
  "judge default/e24-resident/N1-e24banner e24-resident --guard-only;"
check "bringup prints the worker's banner" "$(grep -c 'banner.*lease_fpr_order=kernel' <<<"$out")" "1"
check "bringup writes binaries.sha256 (three -e24 binaries)" "$(wc -l <"$T/out/binaries.sha256" | tr -d ' ')/$(grep -c e15-driver-e24 "$T/out/binaries.sha256")" "3/1"
reset
out=$(run bringup 2>&1)
check "bringup again: every step skipped (the perf check only)" "$?/$(grep -c SKIP <<<"$out")/$(calls)" "0/5/$PERF;"
reset

echo "sha guard"
echo "e15-driver-e24 v2" >"$T/bin/e15-driver-e24"
out=$(run smoke 2>&1)
check "sha guard: a changed binary refuses the stage, nothing run" "$?/$(grep -c 'REFUSED.*e15-driver-e24' <<<"$out")/$(calls)" "2/1/"
echo "e15-driver-e24 v1" >"$T/bin/e15-driver-e24"
mv "$T/out/binaries.sha256" "$T/sha.keep"
out=$(run cal-full 2>&1)
check "sha guard: no binaries.sha256 refuses the stage" "$?/$(grep -c 'REFUSED.*binaries.sha256' <<<"$out")/$(calls)" "2/1/"
mv "$T/sha.keep" "$T/out/binaries.sha256"

echo "calibration and smoke"
out=$(run smoke 2>&1)
check "smoke before cal-full: refused (no full-host baseline live)" "$?/$(grep -c 'REFUSED.*baseline' <<<"$out")/$(calls)" "2/1/"
host capped
out=$(run cal-full 2>&1)
check "host shape: cal-full on 188 GiB refused" "$?/$(calls)" "2/"
host full
out=$(JUDGE_FAIL=N1-s2 run cal-full e24-sbx 2>&1)
check "cal-full: a tripped guard on a calibration seed fails the step as a rig error; the baseline is not live" \
  "$?/$(grep -c '^E24 cal-full e24-sbx default RIG_ERROR judge.py --guard-only exit 3 on .*N1-s2' <<<"$out")/$(cat "$T/out/baseline-default-e24-sbx.live" 2>/dev/null || echo none)/$([ -e "$T/out/cal-full-default-e24-sbx.done" ] && echo "done" || echo none)" \
  "1/1/none/none"
reset
out=$(run cal-full 2>&1)
check "cal-full: baseline.sh default ARM, three arms" "$?/$(calls)" \
  "0/baseline default e24-resident E24=1;baseline default e24-sbx E24=1;baseline default e24-lease E24=1;"
check "cal-full: every seed (run, skipped) and class probe of each arm guard-checked, judge.py --guard-only" "$(jcalls)" \
  "$(for a in e24-resident e24-sbx e24-lease; do for n in s1 s3 s2 probe-build; do printf 'judge default/%s/N1-%s %s --guard-only;' "$a" "$n" "$a"; done; done)"
check "cal-full keeps a copy of each baseline" "$(jget "$T/out/cal-full-default-e24-sbx-baseline.json" 'd["from"]')" "default e24-sbx no_turbo=0"
reset
out=$(run smoke 2>&1)
check "smoke: rung.sh ARM 8 default, tag e24smoke" "$?/$(calls)" \
  "0/rung e24-resident 8 default tag=e24smoke seed= wu= grace= E24=1;rung e24-sbx 8 default tag=e24smoke seed= wu= grace= E24=1;rung e24-lease 8 default tag=e24smoke seed= wu= grace= E24=1;"
check "smoke: one OK line per arm" "$(grep -c '^E24 smoke e24-.* OK ' <<<"$out")" "3"
check "smoke: each arm's N=8 rung judged (judge.py DIR ARM, the rule and the resident guard)" "$(jcalls)" \
  "judge default/e24-resident/N8-e24smoke e24-resident;judge default/e24-sbx/N8-e24smoke e24-sbx;judge default/e24-lease/N8-e24smoke e24-lease;"
reset
rm -f "$T/out/smoke-e24-resident.done"
out=$(JUDGE_FAIL=N8-e24smoke run smoke 2>&1)
check "smoke: a judge rig error (exit 3) fails the step as a rig error, exit 1, step not done" \
  "$?/$(grep -c '^E24 smoke e24-resident N=8 RIG_ERROR judge.py exit 3 on .*N8-e24smoke' <<<"$out")/$([ -e "$T/out/smoke-e24-resident.done" ] && echo "done" || echo none)/$(ncalls 'rung e24-sbx')" \
  "1/1/none/0"
reset
out=$(run smoke 2>&1)
check "smoke rerun after the rig error: the failed arm only" "$?/$(calls)" "0/rung e24-resident 8 default tag=e24smoke seed= wu= grace= E24=1;"
reset

echo "cell A"
out=$(run A 2>&1)
check "seal guard: A refused while unsealed, nothing run" "$?/$(grep -c 'REFUSED.*sealed' <<<"$out")/$(calls)" "2/1/"
out=$(run freq 2>&1)
check "seal guard: freq refused while unsealed" "$?/$(calls)" "2/"
pred true false
host capped
out=$(run A 2>&1)
check "host shape: A on 188 GiB refused, nothing run" "$?/$(grep -c 'REFUSED.*MemTotal' <<<"$out")/$(calls)" "2/1/"
host full
# resident: holds to 448, cpu at 512, seeds agree. sbx: 192 s2 fails, s3 holds (majority hold); 256 fails. lease: the top.
cat >"$T/scen" <<'X'
e24-resident * * upto:448
e24-sbx * * upto:192
e24-sbx 192 2 fail:cpu
e24-lease * * upto:1024
X
out=$(run A 2>&1)
check "A: exit 0" "$?" "0"
check "start two rungs below the sealed range (448-512 -> 320)" "$(grep -m1 'ladder default e24-resident' "$T/calls" | cut -d' ' -f4)" "320"
check "start clamped to the ladder's first rung (sbx 128-192 -> 128)" "$(grep -m1 'ladder default e24-sbx' "$T/calls" | cut -d' ' -f4)" "128"
check "A ladders: E24=1, rung-grace.sh as the rung, warm-up 1200" \
  "$(grep '^ladder' "$T/calls" | grep -vc 'wu=1200 rung=rung-grace.sh E24=1')" "0"
check "A ladders: no E15_K_MULT (K x1, ruling R10 is C's)" "$(grep '^ladder' "$T/calls" | grep -vc ' km=$')" "0"
check "resident: one rung per call, seed 1 up to the failure, then seed 2 at the last hold and the first failure" \
  "$(grep 'ladder default e24-resident' "$T/calls" | cut -d' ' -f4,5,6 | tr '\n' ';')" \
  "320 s1 tag=;384 s1 tag=;448 s1 tag=;512 s1 tag=;448 s2 tag=s2;512 s2 tag=s2;"
check "resident: seeds.json n_max 448, stopped at 512, cpu" \
  "$(jget "$T/out/A-e24-resident-seeds.json" '(d["n_max"], d["stopped_at"], d["stopped_by"], d["label"])')" "(448, 512, 'fail', 'cpu')"
check "seed majority: sbx 192 s1 hold, s2 fail, s3 hold -> hold" \
  "$(grep 'ladder default e24-sbx' "$T/calls" | cut -d' ' -f4,5,6 | tr '\n' ';')" \
  "128 s1 tag=;192 s1 tag=;256 s1 tag=;192 s2 tag=s2;192 s3 tag=s3;256 s2 tag=s2;"
check "seed majority: sbx n_max 192" "$(jget "$T/out/A-e24-sbx-seeds.json" '(d["n_max"], [r["holds"] for r in d["rungs"] if r["n"] == 192][0])')" "(192, True)"
check "lease: the ladder's top, seed 2 there, censored" \
  "$(jget "$T/out/A-e24-lease-seeds.json" '(d["n_max"], d["stopped_by"], d["censored"], [len(r["seeds"]) for r in d["rungs"]][-1])')" \
  "(1024, 'top_of_ladder', True, 2)"
check "control at the top: rung.sh control 1024 default, after every arm" "$(tail -1 "$T/calls")" \
  "rung control 1024 default tag=a2 seed= wu=1200 grace= E24=1"
check "A: one DONE line per arm" "$(grep -c '^E24 A e24-[a-z]* DONE' <<<"$out")" "3"
check "A: the ladders' rungs are judged by ladder.sh, the control rung not at all: no chain judge call" "$(jcalls)" ""
reset
out=$(run A 2>&1)
check "rerun skips done: A again runs nothing" "$?/$(calls)/$(grep -c SKIP <<<"$out")" "0//4"
check "the chain never touched cap apply/undo or reboot" "$(grep -cE 'cap (apply|undo)|^reboot' "$T/calls")" "0"

echo "frequency check"
reset
out=$(RUNG_FAIL="e24-resident 160 default" run freq 2>&1)
check "freq: a failed rung exits 1" "$?/$(grep -c 'FAILED' <<<"$out")" "1/1"
check "freq: turbo back on after the failed step" "$(cat "$NT")/$(ncalls 'turbo on')" "0/1"
check "freq: the turbo-off baseline ran with no_turbo 1" "$(jget "$T/out/freq-default-e24-resident-baseline.json" 'd["from"]')" \
  "default e24-resident no_turbo=1"
reset
out=$(run freq 2>&1)
check "freq rerun: exit 0" "$?" "0"
check "freq rerun: turbo off, baseline skipped, rungs 160 and 256 (tag noturbo, seed 1), turbo on, status" "$(calls)" \
  "turbo off;rung e24-resident 160 default tag=noturbo seed=1 wu=1200 grace= E24=1;rung e24-resident 256 default tag=noturbo seed=1 wu=1200 grace= E24=1;turbo on;turbo status;"
check "freq: both rungs judged (judge.py DIR e24-resident)" "$(jcalls)" \
  "judge default/e24-resident/N160-noturbo e24-resident;judge default/e24-resident/N256-noturbo e24-resident;"
check "freq: no_turbo restored and matches the manifest" "$(cat "$NT")/$(grep -c 'TURBO .*no_turbo 0.*matches the manifest' <<<"$out")" "0/1"
reset
out=$(run freq 2>&1)
check "freq again: all done, turbo not switched, its status checked against the manifest (R12)" "$?/$(calls)" "0/turbo status;"
echo 1 >"$NT"
reset
out=$(run freq 2>&1)
check "freq rerun, all done, no_turbo not as the manifest recorded: exit 1, MISMATCH" \
  "$?/$(grep -c 'TURBO MISMATCH no_turbo 1, the manifest recorded 0' <<<"$out")/$(calls)" "1/1/turbo status;"
echo 0 >"$NT"
reset

echo "capped host"
pred true true
out=$(run cal-capped 2>&1)
check "host shape: cal-capped on 377 GiB refused (cap.sh verify)" "$?/$(calls)" "2/cap verify;"
host capped
out=$(run B 2>&1)
check "B before cal-capped: refused (the capped default baseline is not live)" "$?/$(grep -c 'REFUSED.*baseline' <<<"$out")" "2/1"
host capped 3000000
reset
out=$(run cal-capped 2>&1)
check "cal-capped: MemAvailable at idle under floor + 2048 MiB refused" "$?/$(grep -c 'REFUSED.*floor' <<<"$out")/$(calls)" "2/1/cap verify;"
host capped
reset
out=$(run cal-capped 2>&1)
check "cal-capped: default e24-resident, then lowduty for three arms" "$?/$(calls)" \
  "0/cap verify;baseline default e24-resident E24=1;baseline lowduty e24-resident E24=1;baseline lowduty e24-sbx E24=1;baseline lowduty e24-lease E24=1;"
check "cal-capped: the capped calibrations' seeds and probes guard-checked too (default e24-resident, lowduty x3)" \
  "$(cut -d' ' -f2 "$T/jcalls" | cut -d/ -f1,2 | uniq | tr '\n' ';')/$(grep -c -- ' --guard-only$' "$T/jcalls")" \
  "default/e24-resident;lowduty/e24-resident;lowduty/e24-sbx;lowduty/e24-lease;/16"
check "cal-capped records the floor check" "$(tail -1 "$T/out/capped-host.txt" | grep -c 'cal-capped .*floor 1536 MiB, need > 3584 MiB: ok')" "1"
reset
pred true false
out=$(run B 2>&1)
check "seal guard: B refused without capped_sealed" "$?/$(grep -c 'REFUSED.*capped_sealed' <<<"$out")/$(calls)" "2/1/cap verify;"
pred true true
host full
reset
out=$(run C 2>&1)
check "host shape: C on 377 GiB refused" "$?/$(calls)" "2/cap verify;"
host capped
reset
printf 'e24-resident * * upto:256\n' >"$T/scen"
out=$(run B 2>&1)
check "B: exit 0, e24-resident only, tag b (b-s2 for seed 2); the start rung 320 fails, step down to 256 (R9)" \
  "$?/$(grep 'ladder default' "$T/calls" | cut -d' ' -f3-6 | tr '\n' ';')" \
  "0/e24-resident 320 s1 tag=b;e24-resident 256 s1 tag=b;e24-resident 256 s2 tag=b-s2;e24-resident 320 s2 tag=b-s2;"
check "step-down: n_max is the rung that held, stopped at the start rung" \
  "$(jget "$T/out/B-e24-resident-seeds.json" '(d["n_max"], d["stopped_at"], d["stepped_down"], d["start_n"], d["sealed_start_n"], d["below_ladder"])')" \
  "(256, 320, True, 256, 320, False)"
check "B: no control rung" "$(ncalls 'rung control')" "0"

echo "cell C: rig error, rerun, halt"
printf 'e24-sbx 1024 1 stale\n' >"$T/scen"
reset
out=$(run C e24-sbx 2>&1)
check "a ladder rig error stops the stage, exit 1" "$?/$(grep -c 'RIG_ERROR' <<<"$out")" "1/1"
check "C ladders: lowduty, warm-up 3600, E15_K_MULT=2 (R10), from two below 1280" \
  "$(grep '^ladder' "$T/calls" | cut -d' ' -f2,4,7,10 | tr '\n' ';')" "lowduty 768 wu=3600 km=2;lowduty 1024 wu=3600 km=2;"
check "a stale ladder.json after a rig error is never read (no row)" "$([ -e "$T/out/C-e24-sbx/N1024-s1.json" ] && echo row)" ""
: >"$T/scen"
reset
out=$(run C e24-sbx 2>&1)
check "rerun skips done rungs: resumes at 1024" "$?/$(grep '^ladder' "$T/calls" | head -1 | cut -d' ' -f4,5)" "0/1024 s1"
check "no control while the cell's arms are not done" "$(ncalls 'rung control')/$(grep -c 'control WAIT' <<<"$out")" "0/1"
printf 'e24-lease * * upto:256\n' >"$T/scen"
reset
out=$(run C e24-lease 2>&1)
check "step-down to the ladder's first rung, which fails: seeds there, then done" \
  "$?/$(grep '^ladder' "$T/calls" | cut -d' ' -f4,5 | tr '\n' ';')" "0/768 s1;512 s1;512 s2;"
check "the ladder's first rung fails: n_max null, below_ladder" \
  "$(jget "$T/out/C-e24-lease-seeds.json" '(d["n_max"], d["stopped_at"], d["below_ladder"])')" "(None, 512, True)"
printf 'e24-resident 512 1 none-nojson\n' >"$T/scen"
reset
out=$(run C 2>&1)
check "exit 4 whose ladder.json cannot be moved: still halts (HALT written first, R12)" \
  "$?/$([ -s "$T/out/HALT" ] && echo halt)/$(grep -c 'RIG_ERROR' <<<"$out")/$(grep -c 'HALT none' <<<"$out")" "4/halt/1/1"
out=$(run smoke 2>&1)
check "... and the next stage is refused" "$?/$(grep -c 'REFUSED.*HALT' <<<"$out")" "2/1"
rm -f "$T/out/HALT"
printf 'e24-resident 768 1 none\n' >"$T/scen"
reset
out=$(run C 2>&1)
check "none halts chain: exit 4 and a HALT line" "$?/$(grep -c '^E24 C e24-resident HALT none' <<<"$out")" "4/1"
check "none halts chain: nothing after the none rung" "$(tail -1 "$T/calls")/$(ncalls 'e24-lease')/$(ncalls 'rung control')" \
  "ladder lowduty e24-resident 768 s1 tag= wu=3600 rung=rung-grace.sh E24=1 km=2/0/0"
reset
out=$(run C 2>&1)
check "after a halt every stage is refused until HALT is cleared" "$?/$(grep -c 'REFUSED.*HALT' <<<"$out")/$(calls)" "2/1/"
rm -f "$T/out/HALT"
: >"$T/scen"
reset
out=$(run C e24-resident 2>&1)
check "C: once every arm is done, control runs at the top with the cell's K x2 (E15_K_MULT=2, ruling R10)" \
  "$?/$(tail -1 "$T/calls")" "0/rung control 3072 lowduty tag=a2 seed= wu=3600 grace= E24=1 km=2"

echo "workspace delta (F1)"
# A second chain state ($O2): every rung of an e24 arm gets E15_WS_DELTA_MB, the arm's delta (E24_WS_DELTA0_MB, 4, then
# measured_delta.py on the arm's last rung); the N = 1 calibrations none.
O2=$T/out2
mkdir -p "$O2"
cp "$T/out/binaries.sha256" "$O2/"
host full
reset
out=$(OUT_AT=$O2 E15_WS_DELTA_MB=99 run cal-full 2>&1)
check "cal-full: the N = 1 calibrations get no E15_WS_DELTA_MB (not even one from the environment)" "$?/$(dcalls)" \
  "0/baseline default e24-resident delta=;baseline default e24-sbx delta=;baseline default e24-lease delta=;"
reset
printf 'default/e24-resident/N8-e24smoke 3\n' >"$T/mscen"
out=$(OUT_AT=$O2 run smoke 2>&1)
check "smoke: each arm's first rung gets E15_WS_DELTA_MB=4" "$?/$(dcalls)" \
  "0/rung e24-resident 8 default tag=e24smoke delta=4 km=;rung e24-sbx 8 default tag=e24smoke delta=4 km=;rung e24-lease 8 default tag=e24smoke delta=4 km=;"
check "smoke: the delta on each START line" "$(grep -c '^E24 smoke e24-[a-z]* N=8 START .*delta=4MiB' <<<"$out")" "3"
check "smoke: measured_delta.py on each rung after it ran" "$(mcalls)" \
  "mdelta default/e24-resident/N8-e24smoke;mdelta default/e24-sbx/N8-e24smoke;mdelta default/e24-lease/N8-e24smoke;"
check "smoke: the measured 3 MiB is the arm's delta; a failed measurement keeps it (one keep line, no file), step OK" \
  "$(cat "$O2/delta-smoke-e24-resident")/$([ -e "$O2/delta-smoke-e24-sbx" ] && echo file)/$(grep -c '^E24 smoke e24-sbx delta keep' <<<"$out")/$(grep -c '^E24 smoke e24-sbx N=8 OK ' <<<"$out")" \
  "3//1/1"
reset
out=$(OUT_AT=$O2 run smoke 2>&1)
check "smoke again: done steps are not re-measured" "$?/$(mcalls)" "0/"
pred true true
cat >"$T/scen" <<'X'
e24-resident * * upto:320
e24-sbx * * upto:128
e24-lease * * upto:128
X
printf '%s\n' 'default/e24-resident/N320 3' 'default/e24-resident/N320-s2 5' 'default/e24-resident/N384-s2 7' \
  'default/e24-sbx/N128 2' 'default/e24-lease/N192-s2 9' >"$T/mscen"
reset
out=$(OUT_AT=$O2 run A e24-resident 2>&1)
check "A: 4 MiB first, then the delta measured on the arm's previous rung; a failed measurement (N384) keeps 3" \
  "$?/$(dcalls '^ladder')" \
  "0/ladder e24-resident 320 s1 delta=4 km=;ladder e24-resident 384 s1 delta=3 km=;ladder e24-resident 320 s2 delta=3 km=;ladder e24-resident 384 s2 delta=5 km=;"
check "A: one keep line for the failed measurement, the arm done" \
  "$(grep -c '^E24 A e24-resident delta keep' <<<"$out")/$(grep -c '^E24 A e24-resident DONE' <<<"$out")/$(cat "$O2/delta-A-e24-resident")" "1/1/7"
check "A: measured_delta.py on each call's counted rung" "$(mcalls)" \
  "mdelta default/e24-resident/N320;mdelta default/e24-resident/N384;mdelta default/e24-resident/N320-s2;mdelta default/e24-resident/N384-s2;"
check "A: the delta on the START line" "$(grep -c '^E24 A e24-resident N=384 seed=1 START .* delta=3MiB ' <<<"$out")" "1"
check "A: the ledger rows and seeds.json record ws_delta_mb" \
  "$(jget "$O2/A-e24-resident/N384-s1.json" 'd["ws_delta_mb"]')/$(jget "$O2/A-e24-resident-seeds.json" '[s["ws_delta_mb"] for r in d["rungs"] for s in r["seeds"]]')" \
  "3/[4, 3, 3, 5]"
reset
out=$(OUT_AT=$O2 run A e24-sbx 2>&1)
check "deltas are per arm: e24-sbx starts at 4 (not e24-resident's 7), then its own 2" "$?/$(dcalls '^ladder')" \
  "0/ladder e24-sbx 128 s1 delta=4 km=;ladder e24-sbx 192 s1 delta=2 km=;ladder e24-sbx 128 s2 delta=2 km=;ladder e24-sbx 192 s2 delta=2 km=;"
check "deltas are per arm: e24-sbx's measurement leaves e24-resident's" "$(cat "$O2/delta-A-e24-resident")/$(cat "$O2/delta-A-e24-sbx")" "7/2"
reset
out=$(OUT_AT=$O2 E24_WS_DELTA0_MB=6 run A e24-lease 2>&1)
check "E24_WS_DELTA0_MB=6: the arm's first rung gets 6" "$?/$(dcalls '^ladder' | cut -d';' -f1)" "0/ladder e24-lease 128 s1 delta=6 km="
check "control: the delta of the cell's last arm (e24-lease, 9), not measured" \
  "$(dcalls '^rung')/$(grep -c '^E24 A control N=384 START .*delta=9MiB' <<<"$out")/$(grep -c control "$T/mcalls")" \
  "rung control 384 default tag=a2 delta=9 km=;/1/0"
printf 'default/e24-resident/N160-noturbo 3\n' >"$T/mscen"
reset
out=$(OUT_AT=$O2 run freq 2>&1)
check "freq: N160 gets 4, N256 the 3 MiB measured on N160; the turbo-off baseline none" "$?/$(dcalls)" \
  "0/baseline default e24-resident delta=;rung e24-resident 160 default tag=noturbo delta=4 km=;rung e24-resident 256 default tag=noturbo delta=3 km=;"
host capped
reset
out=$(OUT_AT=$O2 run cal-capped 2>&1)
check "cal-capped: no E15_WS_DELTA_MB" "$?/$(dcalls | grep -c 'delta=[0-9]')" "0/0"
printf 'e24-resident * * upto:512\n' >"$T/scen"
printf 'lowduty/e24-resident/N512 3\n' >"$T/mscen"
reset
out=$(OUT_AT=$O2 run C e24-resident 2>&1)
check "C: every rung carries E15_K_MULT=2 and the arm's delta" "$?/$(dcalls '^ladder')" \
  "0/ladder e24-resident 512 s1 delta=4 km=2;ladder e24-resident 768 s1 delta=3 km=2;ladder e24-resident 512 s2 delta=3 km=2;ladder e24-resident 768 s2 delta=3 km=2;"
: >"$T/scen"
: >"$T/mscen"

echo "acknowledged none (none-ack-STAGE-ARM)"
# A third chain state ($O3): the controller investigated a none on (A, e24-resident) and wrote $O3/none-ack-A-e24-resident
# (first line: the reason). Its exit 4s are failed rungs; any other (stage, arm)'s still halt.
O3=$T/out3
mkdir -p "$O3"
cp "$T/out/binaries.sha256" "$O3/"
for a in e24-resident e24-sbx e24-lease; do echo full >"$O3/baseline-default-$a.live"; done
printf 'turbo frequency loss, every CPU class slower together (investigated 2026-12-20)\nmore notes\n' \
  >"$O3/none-ack-A-e24-resident"
host full
pred true true
# the start rung 320 is none on seeds 1 and 2; 256 holds, above it cpu
printf '%s\n' 'e24-resident * * upto:256' 'e24-resident 320 1 none' 'e24-resident 320 2 none' >"$T/scen"
reset
out=$(OUT_AT=$O3 run A e24-resident 2>&1)
check "acked none: exit 0, no HALT, no HALT line" \
  "$?/$([ -e "$O3/HALT" ] && echo halt)/$(grep -c 'HALT' <<<"$out")" "0//0"
check "acked none: one ACKED line per exit 4 (seed 1 and the seed run), with the reason" \
  "$(grep -c '^E24 A e24-resident N=320 seed=[12] none ACKED (turbo frequency loss, every CPU class slower together (investigated 2026-12-20))$' <<<"$out")" "2"
check "acked none: a failed rung for the plan: step down to 256 (R9), then seeds at 256 and 320" \
  "$(grep 'ladder default e24-resident' "$T/calls" | cut -d' ' -f4,5 | tr '\n' ';')" "320 s1;256 s1;256 s2;320 s2;"
check "acked none: label none kept in the row, the moved ladder.json and seeds.json" \
  "$(jget "$O3/A-e24-resident/N320-s1.json" '(d["holds"], d["label"])')/$(jget "$O3/A-e24-resident/ladder-N320-s1.json" 'd["e24"]["rungs"][0]["label"]')/$(jget "$O3/A-e24-resident-seeds.json" '(d["n_max"], d["stopped_at"], d["stepped_down"], d["label"])')" \
  "(False, 'none')/none/(256, 320, True, 'none')"
check "acked none: the arm is done" "$(grep -c '^E24 A e24-resident DONE' <<<"$out")/$([ -e "$O3/A-e24-resident.done" ] && echo "done")" "1/done"
reset
out=$(OUT_AT=$O3 run A e24-resident 2>&1)
check "acked none: a rerun skips the done arm" "$?/$(grep -c '^ladder' "$T/calls")/$(grep -c '^E24 A e24-resident SKIP' <<<"$out")" "0/0/1"
printf 'e24-sbx 128 1 none\n' >"$T/scen"
reset
out=$(OUT_AT=$O3 run A e24-sbx 2>&1)
check "the ack is per arm: e24-sbx's none (no ack for it) still halts, exit 4, HALT written, no ACKED line" \
  "$?/$([ -s "$O3/HALT" ] && echo halt)/$(grep -c '^E24 A e24-sbx HALT none' <<<"$out")/$(grep -c ACKED <<<"$out")" "4/halt/1/0"
out=$(OUT_AT=$O3 run A e24-resident 2>&1)
check "an existing HALT still refuses every stage, the acked arm's too" "$?/$(grep -c 'REFUSED.*HALT' <<<"$out")" "2/1"
rm -f "$O3/HALT"
printf 'e24-lease 128 1 none-nojson\n' >"$T/scen"
echo "investigated" >"$O3/none-ack-A-e24-lease"
reset
out=$(OUT_AT=$O3 run A e24-lease 2>&1)
check "an acked exit 4 with no ladder.json: a rig error (exit 1, no row), no HALT" \
  "$?/$(grep -c 'RIG_ERROR' <<<"$out")/$([ -e "$O3/HALT" ] && echo halt)/$([ -e "$O3/A-e24-lease/N128-s1.json" ] && echo row)" "1/1//"
rm -f "$O3/none-ack-A-e24-lease"
host capped
echo capped >"$O3/baseline-default-e24-resident.live"
printf 'e24-resident 320 1 none\n' >"$T/scen"
reset
out=$(OUT_AT=$O3 run B 2>&1)
check "the ack is per stage: stage A's ack does not apply in B, exit 4, HALT written" \
  "$?/$([ -s "$O3/HALT" ] && echo halt)/$(grep -c '^E24 B e24-resident HALT none' <<<"$out")/$(grep -c ACKED <<<"$out")" "4/halt/1/0"
rm -f "$O3/HALT"
: >"$T/scen"

echo "cell A′ (Ap at its own point pin2700: the clock pinned at 2.7 GHz for the whole cell, a clock check per rung)"
# A fourth chain state ($O4): cell A, done, left every default baseline live as full, its N = 1 baselines and its
# calibration directories (N1-s1, N1-s3, N1-probe-build) in place under runs/default.
O4=$T/out4
mkdir -p "$O4"
cp "$T/out/binaries.sha256" "$O4/"
for a in e24-resident e24-sbx e24-lease; do
  echo full >"$O4/baseline-default-$a.live"
  for d in N1-s1 N1-s3 N1-probe-build; do
    mkdir -p "$T/runs/default/$a/$d"
    echo "{\"cell\": \"A\", \"dir\": \"$d\"}" >"$T/runs/default/$a/$d/record.json"
  done
done
# defsig: every path under runs/default (dirs, files with their sha256, symlinks with their target) and every default
# file in the Ap chain dirs ($O4..$O7: live markers, baseline copies, Ap-default-*), one line each, sorted.
defsig() {
  python3 - "$T/runs/default" "$T"/out[4-7] <<'P'
import hashlib, os, sys
out = []
for top in sys.argv[1:]:
    for root, dirs, files in os.walk(top):
        if top.endswith("/default"):
            out += ["d " + os.path.relpath(os.path.join(root, d), top) for d in dirs]
        for f in files:
            p = os.path.join(root, f)
            if not top.endswith("/default") and "default" not in f:
                continue
            r = os.path.relpath(p, os.path.dirname(top))
            out.append("l %s -> %s" % (r, os.readlink(p)) if os.path.islink(p)
                       else "f %s %s" % (r, hashlib.sha256(open(p, "rb").read()).hexdigest()))
print("\n".join(sorted(out)))
P
}
defsig >"$T/defsig.before"
host full
pred false false true
: >"$T/scen"
: >"$T/mscen"
: >"$T/cscen"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap refused while not \"sealed\": exit 2, nothing run" "$?/$(grep -c 'REFUSED.*\"sealed\"' <<<"$out")/$(calls)" "2/1/"
pred true false true
host capped
out=$(OUT_AT=$O4 run Ap 2>&1)
check "host shape: Ap on 188 GiB refused, nothing run" "$?/$(grep -c 'REFUSED.*MemTotal' <<<"$out")/$(calls)" "2/1/"
host full
out=$(OUT_AT=$O4 run Ap e24-bogus 2>&1)
check "Ap: an arm outside its three: usage, exit 2" "$?/$(calls)" "2/"
out=$(OUT_AT=$O4 E24_AP_PIN_KHZ=2.7GHz run Ap 2>&1)
check "Ap: E24_AP_PIN_KHZ not a whole number of kHz: refused, nothing run" \
  "$?/$(grep -c "REFUSED: E24_AP_PIN_KHZ '2.7GHz' is not a whole number of kHz" <<<"$out")/$(calls)" "2/1/"
# points.sh hard-codes pin2700's clock and rung.sh runs a rung only at it: any other pin is refused before the pin
for khz in 2600000 3000000; do
  out=$(OUT_AT=$O4 E24_AP_PIN_KHZ=$khz run Ap 2>&1)
  check "Ap: E24_AP_PIN_KHZ $khz is not points.sh's 2700000: refused before the pin, nothing run" \
    "$?/$(grep -c "REFUSED: E24_AP_PIN_KHZ $khz is not points.sh's E15_P_PIN_KHZ 2700000 for point pin2700" <<<"$out")/$(calls)/$(pol)" \
    "2/1//800000/3800000"
done
check "chain.sh's pin is points.sh's pin2700 E15_P_PIN_KHZ" \
  "$(grep -c '^    E15_P_PIN_KHZ=2700000$' "$RIG/../../e15-session-density/rig/points.sh")/$(grep -c '^POINT_PIN_KHZ=2700000 ' "$CHAIN")" "1/1"
mv "$BASEF" "$T/basef.keep"
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap without cpu0's base_frequency: a rig error before the pin, nothing run" \
  "$?/$(grep -c '^E24 Ap - RIG_ERROR no base_frequency in .*cpu0/cpufreq/base_frequency' <<<"$out")/$(calls)/$(pol)" "1/1//800000/3800000"
out=$(OUT_AT=$O4 E24_AP_PIN_KHZ=2700000 run Ap 2>&1)
check "Ap: E24_AP_PIN_KHZ=2700000 set explicitly passes the pin guards (to the base_frequency check)" \
  "$?/$(grep -c 'REFUSED' <<<"$out")/$(grep -c 'RIG_ERROR no base_frequency' <<<"$out")" "1/0/1"
mv "$T/basef.keep" "$BASEF"
# SPEC §10.1: cells.Ap is written from A′'s pinned-clock calibrations, sealed before A′'s first measured rung
pred true false false
reset
out=$(OUT_AT=$O4 PIN_SHORT=2600000 run Ap 2>&1)
check "Ap: a calibration whose turbo.sh status does not show the pin: a rig error, no calibration, the pin released" \
  "$?/$(grep -c '^E24 Ap e24-resident pin2700 (pinned) RIG_ERROR turbo.sh status shows policy0 scaling_min_freq/scaling_max_freq 2700000 2600000, not the pin 2700000 kHz: nothing run$' <<<"$out")/$(calls)/$(pol)" \
  "1/1/turbo pin 2700000;turbo status;turbo unpin;turbo status;/800000/3800000"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap while ap_sealed is false (R27): pinned before the first calibration, each calibration after a pin check, refused before any measured rung, then unpinned (EXIT trap) and checked" \
  "$?/$(grep -c 'REFUSED.*ap_sealed.*pinned-clock calibrations are done (live pinned)' <<<"$out")/$(calls)" \
  "2/1/turbo pin 2700000;turbo status;baseline pin2700 e24-resident E24=1;turbo status;baseline pin2700 e24-sbx E24=1;turbo status;baseline pin2700 e24-lease E24=1;turbo unpin;turbo status;"
check "Ap: the pin released after the refusal, and it matches the manifest's last pin line" \
  "$(pol)/$(grep -c '^E24 Ap - PIN 2700000 kHz$' <<<"$out")/$(grep -c '^E24 Ap - PIN unpinned: policy0 scaling_min_freq/scaling_max_freq 800000 3800000, matches the manifest$' <<<"$out")" \
  "800000/3800000/1/1"
check "Ap: each calibration ran pinned, turbo on, and is marked live as pinned" \
  "$(for a in e24-resident e24-sbx e24-lease; do printf '%s %s %s;' "$(cat "$O4/baseline-pin2700-$a.live")" "$(jget "$O4/Ap-pin2700-$a-baseline.json" 'd["pin"]')" "$(jget "$O4/Ap-pin2700-$a-baseline.json" 'd["from"]')"; done)" \
  "pinned 2700000/2700000 pin2700 e24-resident no_turbo=0;pinned 2700000/2700000 pin2700 e24-sbx no_turbo=0;pinned 2700000/2700000 pin2700 e24-lease no_turbo=0;"
check "Ap: every calibration seed and probe guard-checked (judge.py --guard-only), nothing else judged" \
  "$(grep -c -- ' --guard-only$' "$T/jcalls")/$(grep -vc -- '--guard-only' "$T/jcalls")" "12/0"
check "Ap touches no freq step: no freq .done" "$(find "$O4" -name 'freq-*' | wc -l | tr -d ' ')" "0"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap again, calibrated, still not ap_sealed: refused before the clock is pinned" \
  "$?/$(grep -c 'REFUSED.*ap_sealed' <<<"$out")/$(calls)" "2/1/"
pred true false true
printf 'e24-resident 256 1 rigerr\n' >"$T/scen"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap sealed, a failed step (ladder rig error): pinned, calibrations skipped, the pin checked, the call, then unpinned (EXIT trap) and checked" \
  "$?/$(cut -d' ' -f1-5 "$T/calls" | tr '\n' ';')/$(pol)" \
  "1/turbo pin 2700000;turbo status;ladder pin2700 e24-resident 256 s1;turbo unpin;turbo status;/800000/3800000"
: >"$T/scen"
reset
out=$(OUT_AT=$O4 PIN_SHORT=2600000 run Ap 2>&1)
check "Ap: a ladder call whose turbo.sh status does not show the pin: a rig error, no ladder call, the pin released" \
  "$?/$(grep -c '^E24 Ap e24-resident N=256 seed=1 RIG_ERROR turbo.sh status shows policy0 .* 2700000 2600000, not the pin 2700000 kHz: nothing run$' <<<"$out")/$(ncalls '^ladder')/$(pol)" \
  "1/1/0/800000/3800000"
echo full >"$O4/baseline-pin2700-e24-sbx.live"
reset
out=$(OUT_AT=$O4 run Ap e24-sbx 2>&1)
check "Ap's rungs need the pinned baseline: a full one live refuses the arm, no ladder call, the pin released" \
  "$?/$(grep -c "REFUSED: the live pin2700 N = 1 baseline is 'full', this step needs 'pinned'" <<<"$out")/$(ncalls '^ladder')/$(pol)" \
  "2/1/0/800000/3800000"
echo pinned >"$O4/baseline-pin2700-e24-sbx.live"
# resident: the start rung 256 is none on seeds 1 and 2 (acknowledged for Ap's resident); 192 holds; every rung at the
# pin. sbx: its start rung 128 holds, but its busy clock is low (2400 MHz inside the window, 3600 MHz outside it): halts.
printf '%s\n' 'e24-resident * * upto:192' 'e24-resident 256 1 none' 'e24-resident 256 2 none' >"$T/scen"
printf 'e24-sbx 128 1 1.0 1.5\n' >"$T/cscen"
echo "pinned: no host resource binds at the fixed clock (investigated)" >"$O4/none-ack-Ap-e24-resident"
echo "stage A's ack" >"$O4/none-ack-A-e24-sbx"
echo "another arm's clock ack" >"$O4/clock-ack-Ap-e24-lease"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap: pinned, calibrations skipped, the pin checked before every ladder call, no §9 rung; halted (exit 4), then unpinned and checked" \
  "$?/$(head -3 "$T/calls" | cut -d' ' -f1-5 | tr '\n' ';')/$(grep -c '^turbo status' "$T/calls")/$(ncalls '^ladder')/$(ncalls noturbo)/$(tail -2 "$T/calls" | tr '\n' ';')" \
  "4/turbo pin 2700000;turbo status;ladder pin2700 e24-resident 256 s1;/6/5/0/turbo unpin;turbo status;"
check "Ap: every ladder call ran pinned (policy0 at 2700000), turbo on; restored after the halt" \
  "$(grep -vc 'no_turbo=0 pin=2700000/2700000$' "$T/tcalls")/$(grep -c . "$T/tcalls")/$(pol)" "0/5/800000/3800000"
check "Ap: resident ladder from two below 384 (256), tag prefix p (p-s2), warm-up 1200, K x1; acked none steps down (R9)" \
  "$(grep 'ladder pin2700 e24-resident' "$T/calls" | cut -d' ' -f4-7,10 | tr '\n' ';')" \
  "256 s1 tag=p wu=1200 km=;192 s1 tag=p wu=1200 km=;192 s2 tag=p-s2 wu=1200 km=;256 s2 tag=p-s2 wu=1200 km=;"
check "Ap: the rungs' directories carry the p tag (cell A's stay)" \
  "$(jget "$O4/Ap-e24-resident/N192-s2.json" 'd["dir"].split("/")[-1]')/$(jget "$O4/Ap-e24-resident/N256-s1.json" 'd["dir"].split("/")[-1]')" \
  "N192-p-s2/N256-p"
check "Ap: none-ack-Ap-e24-resident acknowledges that arm: ACKED lines, its seeds.json (stage Ap) done" \
  "$(grep -c '^E24 Ap e24-resident N=256 seed=[12] none ACKED (pinned: no host resource binds at the fixed clock (investigated))$' <<<"$out")/$(jget "$O4/Ap-e24-resident-seeds.json" '(d["stage"], d["n_max"], d["stopped_at"], d["label"], d["sealed_start_n"])')/$([ -e "$O4/Ap-e24-resident.done" ] && echo "done")" \
  "2/('Ap', 192, 256, 'none', 256)/done"
check "clock check at the pin: the window's rows only (3 inside, 3 outside at 0.5), 1.125 x 2400000 kHz = 2700 MHz in the sidecar" \
  "$(jget "$O4/Ap-e24-resident/N192-s1.clock.json" '(d["clock_mhz"], d["pin_mhz"], d["rows"], d["aperf_mperf_mean"], d["below"])')" \
  "(2700.0, 2700.0, 3, 1.125, False)"
check "clock check: every counted rung of every seed has its sidecar" \
  "$(find "$O4/Ap-e24-resident" -name 'N*-s*.clock.json' | wc -l | tr -d ' ')" "4"
check "clock check: clock_mhz on the rung's holds line" \
  "$(grep -c '^E24 Ap e24-resident N=192 seed=1 holds=true label=- clock_mhz=2700.0$' <<<"$out")/$(grep -c '^E24 Ap e24-resident N=[0-9]* seed=[12] holds=.* clock_mhz=2700.0$' <<<"$out")" "1/4"
check "clock check below 98% of the pin (a low row inside the window, high ones outside): HALT naming the clock, exit 4, nothing after it (lease never runs)" \
  "$(grep -c '^E24 Ap e24-sbx HALT clock (N=128 seed=1: busy clock 2400.0 MHz, below 98% of the pin 2700 MHz' <<<"$out")/$(head -1 "$O4/HALT" | cut -d' ' -f1-7)/$(grep 'ladder pin2700 e24-sbx' "$T/calls" | cut -d' ' -f4-6 | tr '\n' ';')/$(ncalls e24-lease)" \
  "1/Ap e24-sbx N=128 seed=1 clock 2400.0 MHz/128 s1 tag=p;/0"
check "a low clock: the rung's verdict stays recorded as it is (its row, holds), its sidecar says below" \
  "$(jget "$O4/Ap-e24-sbx/N128-s1.json" '(d["holds"], d["label"])')/$(jget "$O4/Ap-e24-sbx/N128-s1.clock.json" '(d["clock_mhz"], d["rows"], d["below"])')/$(grep -c '^E24 Ap e24-sbx N=128 seed=1 holds=true label=- clock_mhz=2400.0$' <<<"$out")" \
  "(True, None)/(2400.0, 3, True)/1"
check "Ap ran no freq step: no freq .done, no noturbo rung" "$(find "$O4" -name 'freq-*' | wc -l | tr -d ' ')/$(ncalls noturbo)" "0/0"
out=$(OUT_AT=$O4 run Ap 2>&1)
check "a clock HALT refuses every stage until it is removed" "$?/$(grep -c 'REFUSED: HALT present (Ap e24-sbx N=128 seed=1 clock 2400.0 MHz' <<<"$out")" "2/1"
rm -f "$O4/HALT" "$O4/none-ack-A-e24-sbx"
# the user ruled: sbx goes on past low clocks (clock-ack-Ap-e24-sbx); every later sbx rung is low too
echo "fixed clock not held on sbx (investigated 2026-12-22); the user rules to go on" >"$O4/clock-ack-Ap-e24-sbx"
printf '%s\n' 'e24-sbx * * upto:192' 'e24-lease * * upto:192' >"$T/scen"
printf 'e24-sbx * * 1.0 1.5\n' >"$T/cscen"
reset
out=$(OUT_AT=$O4 run Ap e24-sbx 2>&1)
check "clock-ack-Ap-e24-sbx: each low clock an ACKED line with the reason, no HALT, the arm goes on to done" \
  "$?/$(grep -c '^E24 Ap e24-sbx N=[0-9]* seed=[12] clock ACKED (fixed clock not held on sbx (investigated 2026-12-22); the user rules to go on)$' <<<"$out")/$(ncalls '^ladder')/$([ -e "$O4/HALT" ] && echo halt)/$(jget "$O4/Ap-e24-sbx-seeds.json" '(d["stage"], d["n_max"])')" \
  "0/4/4//('Ap', 192)"
# lease: no perf.jsonl row inside its first rung's window (only outside ones): a rig error, the row moved aside
printf 'e24-lease 128 1 - 1.5\n' >"$T/cscen"
reset
out=$(OUT_AT=$O4 run Ap e24-lease 2>&1)
check "no perf row in the window: a rig error (exit 1), the row moved aside, no sidecar, the pin released" \
  "$?/$(grep -c '^E24 Ap e24-lease N=128 seed=1 RIG_ERROR no busy clock for .*N128-p (infolib: no perf.jsonl row with an aperf_mperf inside the window \[2200.000, 3100.000\]' <<<"$out")/$([ -e "$O4/Ap-e24-lease/N128-s1.json" ] && echo row)/$([ -e "$O4/Ap-e24-lease/N128-s1.json.noclock" ] && echo noclock)/$([ -e "$O4/Ap-e24-lease/N128-s1.clock.json" ] && echo sidecar)/$(pol)" \
  "1/1//noclock//800000/3800000"
: >"$T/cscen"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap rerun after the rig error: exit 0, resident and sbx skipped, lease runs its 128 again, then done" \
  "$?/$(ncalls 'ladder pin2700 e24-resident')/$(ncalls 'ladder pin2700 e24-sbx')/$(grep 'ladder pin2700 e24-lease' "$T/calls" | head -1 | cut -d' ' -f4-6)/$(grep -c '^E24 Ap e24-[a-z]* DONE' <<<"$out")" \
  "0/0/0/128 s1 tag=p/1"
check "Ap: no control rung (A2 is cell A's), unpinned and checked" \
  "$(ncalls 'rung control')/$(pol)/$(tail -2 "$T/calls" | tr '\n' ';')" "0/800000/3800000/turbo unpin;turbo status;"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap again: all done, the clock not changed, the unpinned range checked against the manifest (R12)" \
  "$?/$(calls)/$(grep -c '^E24 Ap - PIN rerun check: policy0 scaling_min_freq/scaling_max_freq 800000 3800000, matches the manifest$' <<<"$out")" \
  "0/turbo status;/1"
echo 3000000 >"$POL/policy0/scaling_max_freq"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap rerun, all done, policy0 not as the manifest recorded: exit 1, MISMATCH, the clock not changed" \
  "$?/$(grep -c '^E24 Ap - PIN MISMATCH policy0 scaling_min_freq/scaling_max_freq 800000 3000000, the manifest recorded 800000 3800000$' <<<"$out")/$(calls)/$(pol)" \
  "1/1/turbo status;/800000/3000000"
echo 3800000 >"$POL/policy0/scaling_max_freq"
# A fifth chain state ($O5): Ap's resident calibrated (pinned), nothing else.
O5=$T/out5
mkdir -p "$O5"
cp "$T/out/binaries.sha256" "$O5/"
echo pinned >"$O5/baseline-pin2700-e24-resident.live"
echo 2026-12-22T00:00:00Z >"$O5/Ap-pin2700-e24-resident.done"
printf 'e24-resident 256 1 none\n' >"$T/scen"
printf 'e24-resident 256 1 1.0 1.5\n' >"$T/cscen"
reset
out=$(OUT_AT=$O5 run Ap e24-resident 2>&1)
check "a none and a low clock on the same rung: exit 4, the clock's HALT line first, then the none's; HALT names both, the clock first" \
  "$?/$(grep -E '^E24 Ap e24-resident HALT (clock|none)' <<<"$out" | cut -d' ' -f5 | tr '\n' ';')/$(sed 's/ [0-9TZ:-]*$//' "$O5/HALT" | tr '\n' ';')" \
  "4/clock;none;/Ap e24-resident N=256 seed=1 clock 2400.0 MHz;Ap e24-resident N=256 seed=1;"
rm -f "$O5/HALT"
echo full >"$O5/baseline-pin2700-e24-resident.live"
: >"$T/scen"
: >"$T/cscen"
reset
out=$(OUT_AT=$O5 UNPIN_BREAK=3000000 run Ap e24-resident 2>&1)
check "the unpin check in the EXIT trap: a range unpin did not restore is an error (exit 1, MISMATCH), even after a refusal" \
  "$?/$(grep -c '^E24 Ap - PIN MISMATCH policy0 scaling_min_freq/scaling_max_freq 800000 3000000, the manifest recorded 800000 3800000$' <<<"$out")/$(tail -2 "$T/calls" | tr '\n' ';')" \
  "1/1/turbo unpin;turbo status;"
echo 3800000 >"$POL/policy0/scaling_max_freq"
echo pinned >"$O5/baseline-pin2700-e24-resident.live"
# one clock mode at a time
TB() { env E24_SYS="$T/sys" E24_PROC="$T/proc" E24_MANIFEST="$T/state/manifest.md" bash "$RIG/turbo.sh" "$@" >/dev/null 2>&1; }
TB pin 2700000
reset
out=$(OUT_AT=$O4 run freq 2>&1)
check "freq while Ap's pin is still recorded: exit 1, a clear TURBO FAILED line, nothing run, turbo not switched" \
  "$?/$(grep -c '^E24 freq e24-resident TURBO turbo.sh off FAILED exit 3: the clock is pinned (cell A′.s turbo.sh pin is still recorded' <<<"$out")/$(calls)/$(cat "$NT")" \
  "1/1/turbo off;/0"
TB unpin
TB off
reset
out=$(OUT_AT=$O5 run Ap e24-resident 2>&1)
check "Ap while freq's turbo off is still recorded: exit 1, a clear PIN FAILED line, nothing run" \
  "$?/$(grep -c '^E24 Ap - PIN turbo.sh pin 2700000 FAILED exit 3: turbo is off' <<<"$out")/$(calls)" "1/1/turbo pin 2700000;"
TB on
reset
out=$(OUT_AT=$O5 PIN_PART=1 run Ap e24-resident 2>&1)
check "a pin that fails part-way (policy1's write refused, policy0 already pinned): exit 1, the FAILED line says so, the way out unpins every policy and checks it" \
  "$?/$(grep -c '^E24 Ap - PIN turbo.sh pin 2700000 FAILED exit [0-9]* (.*); the clock may be partly pinned: released on the way out (turbo.sh unpin)$' <<<"$out")/$(calls)/$(pol)/$(cat "$POL/policy1/scaling_min_freq")/$(cat "$POL/policy1/scaling_max_freq")/$([ -e "$T/state/e24-pin.prev" ] && echo state)/$(grep -c '^E24 Ap - PIN unpinned: .* 800000 3800000, matches the manifest$' <<<"$out")" \
  "1/1/turbo pin 2700000;turbo unpin;turbo status;/800000/3800000/800000/3800000//1"
# A sixth chain state ($O6): Ap's resident calibrated (pinned). Its counted records: N256 seed 1 a drift repeat (warm-up
# 2400), N320 seed 1 a grace-end re-run (N320-p -> N320-p-g900); each first record and the repeat's 1200 s window low.
O6=$T/out6
mkdir -p "$O6"
cp "$T/out/binaries.sha256" "$O6/"
echo pinned >"$O6/baseline-pin2700-e24-resident.live"
echo 2026-12-22T00:00:00Z >"$O6/Ap-pin2700-e24-resident.done"
printf '%s\n' 'e24-resident * * upto:320' 'e24-resident 256 1 repeat' 'e24-resident 320 1 grace' >"$T/scen"
: >"$T/cscen"
reset
out=$(OUT_AT=$O6 run Ap e24-resident 2>&1)
check "a drift repeat and a grace re-run at the pin: exit 0, no HALT, the arm done" \
  "$?/$([ -e "$O6/HALT" ] && echo halt)/$(grep -c '^E24 Ap e24-resident DONE' <<<"$out")" "0//1"
check "drift repeat: the clock is the counted record's (N256-p-repeat), in its own doubled warm-up's window [3400, 4300]" \
  "$(jget "$O6/Ap-e24-resident/N256-s1.clock.json" '(d["dir"].split("/")[-1], d["window"], d["rows"], d["clock_mhz"])')" \
  "('N256-p-repeat', [3400.0, 4300.0], 3, 2700.0)"
check "grace re-run: the clock read through N320-p, the re-run's (N320-p-g900), not the first record's" \
  "$(jget "$O6/Ap-e24-resident/N320-s1.clock.json" '(d["dir"].split("/")[-1], __import__("os").path.basename(__import__("os").path.realpath(d["dir"])), d["window"], d["rows"], d["clock_mhz"])')" \
  "('N320-p', 'N320-p-g900', [2200.0, 3100.0], 3, 2700.0)"
# A seventh chain state ($O7): the floor's boundary. N256 at 2646.0 MHz (= 0.98 x 2700) goes on; N320 at 2645.9 halts.
O7=$T/out7
mkdir -p "$O7"
cp "$T/out/binaries.sha256" "$O7/"
echo pinned >"$O7/baseline-pin2700-e24-resident.live"
echo 2026-12-22T00:00:00Z >"$O7/Ap-pin2700-e24-resident.done"
printf 'e24-resident * * upto:1024\n' >"$T/scen"
printf '%s\n' 'e24-resident 256 1 1.1025 0.5' 'e24-resident 320 1 1.102458333333 0.5' >"$T/cscen"
reset
out=$(OUT_AT=$O7 UNPIN_BREAK=3000000 run Ap e24-resident 2>&1)
rc=$?
check "the floor: 2646.0 MHz (exactly 98% of the pin) goes on, 2645.9 MHz halts" \
  "$(grep -c '^E24 Ap e24-resident N=256 seed=1 holds=true label=- clock_mhz=2646.0$' <<<"$out")/$(grep -c 'HALT clock (N=256' <<<"$out")/$(grep -c '^E24 Ap e24-resident HALT clock (N=320 seed=1: busy clock 2645.9 MHz' <<<"$out")" \
  "1/0/1"
check "a halt whose unpin check then fails (MISMATCH) still exits 4" \
  "$rc/$(grep -c '^E24 Ap - PIN MISMATCH policy0 scaling_min_freq/scaling_max_freq 800000 3000000' <<<"$out")/$([ -s "$O7/HALT" ] && echo halt)" \
  "4/1/halt"
echo 3800000 >"$POL/policy0/scaling_max_freq"
: >"$T/scen"
: >"$T/cscen"
# Every Ap run above (calibrations, the R27 refusal, ladders, halts, acks, reruns, in $O4..$O7) is at pin2700 only
# (ruling R31): the default point's live markers, N = 1 baselines and run directories are as cell A left them.
defsig >"$T/defsig.after"
check "Ap leaves the default point untouched: every default live marker, baseline and run directory as before" \
  "$(if cmp -s "$T/defsig.before" "$T/defsig.after"; then echo same; else diff "$T/defsig.before" "$T/defsig.after" | head -3 | tr '\n' ';'; fi)" \
  "same"
check "Ap writes no default file and no stopped-run name: no Ap-default-*, no Ap-turbo.log, no baseline-default-* in \$O5..\$O7" \
  "$(find "$T"/out[4-7] \( -name 'Ap-default-*' -o -name 'Ap-turbo.log' \) | wc -l | tr -d ' ')/$(find "$T"/out[5-7] -name 'baseline-default-*' | wc -l | tr -d ' ')" \
  "0/0"
check "Ap's calibrations and ladders are pin2700's: its N = 1 baselines, its rung directories, its turbo log" \
  "$(for a in e24-resident e24-sbx e24-lease; do [ -f "$T/runs/pin2700/$a/N1/baseline.json" ] && printf b; done)/$(jget "$O4/Ap-e24-sbx/N128-s1.json" 'd["dir"].split("/")[-3]')/$([ -s "$O4/Ap-pin2700-turbo.log" ] && echo log)" \
  "bbb/pin2700/log"
reset
out=$(OUT_AT=$O4 run freq 2>&1)
check "freq after Ap: its own turbo-off baseline and rungs 160 and 256, turbo on, status (it shares no step with Ap)" \
  "$?/$(cut -d' ' -f1-4 "$T/calls" | tr '\n' ';')/$(cat "$O4/baseline-default-e24-resident.live")" \
  "0/turbo off;baseline default e24-resident E24=1;rung e24-resident 160 default;rung e24-resident 256 default;turbo on;turbo status;/noturbo"
: >"$T/scen"
: >"$T/cscen"

echo "rung-grace.sh"
G=$RIG/rung-grace.sh
mkdir -p "$T/g"
cat >"$T/g/rung" <<'S'
#!/usr/bin/env bash
echo "rung $* tag=${E15_TAG:-} grace=${E15_GRACE_S:-}" >>"$STUB_CALLS"
echo "grace-rung tag=${E15_TAG:-} grace=${E15_GRACE_S:-} delta=${E15_WS_DELTA_MB:-} km=${E15_K_MULT:-}" >>"$DCALLS"
[ -z "${RUNG_RC:-}" ] || exit "$RUNG_RC"
d=$E24_RUNS/$3/$1/N$2${E15_TAG:+-$E15_TAG}
[ ! -e "$d" ] || mv "$d" "$d.prev-x"
mkdir -p "$d"
echo "{\"unseeded_sessions\": ${UNSEEDED:-0}, \"repeat_required\": ${REPEAT:-false}, \"grace\": ${E15_GRACE_S:-300}}" >"$d/record.json"
echo "{\"grace_s\": ${E15_GRACE_S:-300}}" >"$d/params.json"
S
cat >"$T/g/art.py" <<'P'
import sys
print("yes" if '"grace": 300' in open(sys.argv[1] + "/record.json").read() else "no")
P
chmod +x "$T/g/rung"
grun() { env STUB_CALLS="$T/calls" DCALLS="$T/dcalls" E24_RUNS="$T/runs" E24_RUNG="$T/g/rung" E24_GRACE_ARTEFACT="$T/g/art.py" bash "$G" "$@"; }
printf 'import sys\nprint("no")\n' >"$T/g/no.py"
reset
E15_TAG=s2 E24_GRACE_ARTEFACT="$T/g/no.py" env STUB_CALLS="$T/calls" DCALLS="$T/dcalls" E24_RUNS="$T/runs" E24_RUNG="$T/g/rung" bash "$G" e24-sbx 256 default
check "no grace-end artefact: one rung, the directory as rung.sh left it" "$?/$(calls)/$([ -L "$T/runs/default/e24-sbx/N256-s2" ] && echo link)" \
  "0/rung e24-sbx 256 default tag=s2 grace=;/"
reset
E15_TAG=s2 grun e24-sbx 320 default
rc=$?
D=$T/runs/default/e24-sbx/N320-s2
check "grace-end artefact: re-run once with E15_GRACE_S=900, tag s2-g900" "$rc/$(calls)" \
  "0/rung e24-sbx 320 default tag=s2 grace=;rung e24-sbx 320 default tag=s2-g900 grace=900;"
check "the re-run's record is the one ladder.sh reads" "$(jget "$D/record.json" 'd["grace"]')/$(readlink "$D")" "900/N320-s2-g900"
check "the first record is kept as N320-s2-g300" "$(jget "$D-g300/record.json" 'd["grace"]')" "300"
check "grace-rerun.json names both records" "$(jget "$D-g900/grace-rerun.json" '(d["first_dir"].endswith("N320-s2-g300"), d["rerun_dir"].endswith("N320-s2-g900"))')" "(True, True)"
reset
grun e24-sbx 384 default
check "seed 1 (no tag): the re-run is tag g900, the first N384-g300" \
  "$(calls)/$(readlink "$T/runs/default/e24-sbx/N384")/$([ -d "$T/runs/default/e24-sbx/N384-g300" ] && echo kept)" \
  "rung e24-sbx 384 default tag= grace=;rung e24-sbx 384 default tag=g900 grace=900;/N384-g900/kept"
reset
REPEAT=true grun e24-sbx 448 default
check "a record ladder.sh will repeat is not counted: no re-run" "$(calls)" "rung e24-sbx 448 default tag= grace=;"
reset
REPEAT=true E15_TAG=s2-repeat grun e24-sbx 448 default
check "the repeat's record counts: re-run" "$(ncalls 'tag=s2-repeat-g900 grace=900')" "1"
reset
UNSEEDED=3 grun e24-sbx 512 default
check "an unseeded record (ladder.sh re-runs it with K doubled) is not counted: no re-run" "$(calls)" "rung e24-sbx 512 default tag= grace=;"
reset
RUNG_RC=1 grun e24-sbx 576 default
check "a rung.sh failure: exit 1, no re-run" "$?/$(calls)" "1/rung e24-sbx 576 default tag= grace=;"
reset
grun e24-sbx 384 default
check "a second artefact at the same tag moves the older first record aside" \
  "$(readlink "$T/runs/default/e24-sbx/N384")/$(find "$T/runs/default/e24-sbx" -maxdepth 1 -name 'N384-g300.prev-*' | wc -l | tr -d ' ')" "N384-g900/1"
reset
E15_WS_DELTA_MB=5 E15_K_MULT=2 grun e24-sbx 640 lowduty
check "the grace-900 re-run keeps the E15_WS_DELTA_MB (and E15_K_MULT) it was called with" "$?/$(dcalls)" \
  "0/grace-rung tag= grace= delta=5 km=2;grace-rung tag=g900 grace=900 delta=5 km=2;"

echo "pull.sh"
# A local stand-in for the rig (E24_PULL_ROOT): its hostname, E24's manifest, a rung directory and the chain's files,
# each naming the host as ip-10-1-2-3 or 10.1.2.3.
P=$T/pull
R=$P/root
mkdir -p "$R/etc" "$R/home" "$R/srv/e15/runs/default/e24-resident/N320-g900" "$R/srv/e15/e24/A-e24-resident" "$P/res"
echo ip-10-1-2-3.ec2.internal >"$R/etc/hostname"
printf '# E15 rig manifest (ip-10-1-2-3)\n\n- 2026-12-18T00:00:00Z e24 cap.sh verify on ip-10-1-2-3 (10.1.2.3): MemTotal 188.0 GiB, PASS\n- 2026-12-25T00:00:00Z data volume vol-0123456789abcdef0 of i-0fedcba9876543210 grown\n' \
  >"$R/home/e24-manifest.md"
RD=$R/srv/e15/runs/default/e24-resident
echo '{"host": "ip-10-1-2-3.ec2.internal", "holds": true}' >"$RD/N320-g900/record.json"
echo 'worker on 10.1.2.3' >"$RD/N320-g900/worker.log"
ln -s N320-g900 "$RD/N320"
mkdir -p "$R/srv/e15/runs/pin2700/e24-sbx/N128-p" "$R/srv/e15/runs/pin2700/e24-sbx/N1"
echo '{"point": "pin2700", "holds": true}' >"$R/srv/e15/runs/pin2700/e24-sbx/N128-p/record.json"
echo '{"point_sig": "p"}' >"$R/srv/e15/runs/pin2700/e24-sbx/N1/baseline.json"
echo '{"n_max": 448}' >"$R/srv/e15/e24/A-e24-resident-seeds.json"
echo 'ladder.sh on ip-10-1-2-3: N=320 holds' >"$R/srv/e15/e24/A-e24-resident/N320-s1.ladder.log"
echo 'relay peer ip-10-9-8-7 attached' >"$R/srv/e15/e24/A-e24-resident/N320-s2.ladder.log"
echo 2026-12-18T00:00:00Z >"$R/srv/e15/e24/A-e24-resident.done"
prun() { env RIG_IP=10.1.2.3 E24_PULL_ROOT="$R" E24_RESULTS="$1" bash "$RIG/pull.sh" "$2"; }
out=$(prun "$P/res" "$P/raw" 2>&1)
check "pull: exit 0" "$?" "0"
check "pull: the ip-10-1-2-3 hostname, any other ip-N-N-N-N name and 10.1.2.3 never land in results/" \
  "$(grep -rlE 'ip-10-1-2-3|ip-10-9-8-7|10\.1\.2\.3' "$P/res" | wc -l | tr -d ' ')/$(cat "$P/res/chain/A-e24-resident/N320-s2.ladder.log")" \
  "0/relay peer <RIG_HOST> attached"
check "pull: E24's manifest, scrubbed" "$(grep -c '<RIG_HOST> (<RIG_IP>)' "$P/res/e24-manifest.md")" "1"
check "pull: AWS volume and instance ids never land in results/" \
  "$(grep -rlE 'vol-0123456789abcdef0|i-0fedcba9876543210' "$P/res" | wc -l | tr -d ' ')/$(grep -c '<EBS-VOLUME> of <INSTANCE>' "$P/res/e24-manifest.md")" "0/1"
check "pull: the chain's json, .done and logs, scrubbed" \
  "$(jget "$P/res/chain/A-e24-resident-seeds.json" 'd["n_max"]')/$([ -f "$P/res/chain/A-e24-resident.done" ] && echo "done")/$(cat "$P/res/chain/A-e24-resident/N320-s1.ladder.log")" \
  "448/done/ladder.sh on <RIG_HOST>: N=320 holds"
check "pull: small rung files and the re-run symlink only (no worker.log)" \
  "$(jget "$P/res/runs/default/e24-resident/N320/record.json" 'd["host"]')/$(readlink "$P/res/runs/default/e24-resident/N320")/$(find "$P/res" -name worker.log | wc -l | tr -d ' ')" \
  "<RIG_HOST>/N320-g900/0"
check "pull: cell A′'s point pin2700 too (its rung records and N = 1 baseline)" \
  "$(jget "$P/res/runs/pin2700/e24-sbx/N128-p/record.json" 'd["point"]')/$(jget "$P/res/runs/pin2700/e24-sbx/N1/baseline.json" 'd["point_sig"]')" \
  "pin2700/p"
check "pull: the raw copy keeps everything as on the rig" "$(cat "$P/raw/runs/default/e24-resident/N320-g900/worker.log")" "worker on 10.1.2.3"
echo 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123' >>"$R/srv/e15/e24/A-e24-resident/N320-s1.ladder.log"
mkdir -p "$P/res2"
out=$(prun "$P/res2" "$P/raw2" 2>&1)
check "pull: a token anywhere: exit 1, nothing in results/" "$?/$(find "$P/res2" -mindepth 1 | wc -l | tr -d ' ')" "1/0"

for ip in 10.20.30.40 172.31.5.6 192.168.0.12; do
  rm -rf "$P/res3" "$P/raw3"
  mkdir -p "$P/res3"
  echo "setup: worker bound $ip:9646" >"$R/srv/e15/e24/bringup-setup.log"
  sed -i.bak '/Bearer/d' "$R/srv/e15/e24/A-e24-resident/N320-s1.ladder.log" && rm -f "$R/srv/e15/e24/A-e24-resident/N320-s1.ladder.log.bak"
  out=$(prun "$P/res3" "$P/raw3" 2>&1)
  check "pull: a dotted private IPv4 address ($ip) in a published file: exit 1, nothing in results/" \
    "$?/$(find "$P/res3" -mindepth 1 | wc -l | tr -d ' ')/$(grep -c 'survived the scrub' <<<"$out")" "1/0/1"
done
for ok in 127.0.0.1 172.32.0.1 10.1.2 1.10.0.0.1 192.169.0.1; do
  rm -rf "$P/res3" "$P/raw3"
  mkdir -p "$P/res3"
  echo "setup: listener $ok:9646" >"$R/srv/e15/e24/bringup-setup.log"
  out=$(prun "$P/res3" "$P/raw3" 2>&1)
  check "pull: $ok is not a private IPv4 address: pulled (exit 0)" "$?/$(cat "$P/res3/chain/bringup-setup.log")" "0/setup: listener $ok:9646"
done
# AWS ids the scrub does not rewrite refuse the copy: the NVMe serial (no hyphen), snapshot, ENI and AMI ids, an ARN.
for leak in 'nvme0n1 Amazon Elastic Block Store vol0123456789abcdef0' \
  '/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_vol0123456789abcdef0' 'from snap-0123456789abcdef0' \
  'eni-0123456789abcdef0 attached' 'image ami-0123456789abcdef0' 'role arn:aws:iam::000000000000:role/x'; do
  rm -rf "$P/res3" "$P/raw3"
  mkdir -p "$P/res3"
  echo "setup: $leak" >"$R/srv/e15/e24/bringup-setup.log"
  out=$(prun "$P/res3" "$P/raw3" 2>&1)
  check "pull: an AWS id the scrub misses ($leak) in a published file: exit 1, nothing in results/" \
    "$?/$(find "$P/res3" -mindepth 1 | wc -l | tr -d ' ')/$(grep -c 'survived the scrub' <<<"$out")" "1/0/1"
done
# The instance-id scrub keeps a token whose tail only looks like one; a 12-digit slice_memory_max is not an AWS id.
rm -rf "$P/res3" "$P/raw3"
mkdir -p "$P/res3"
echo 'setup: build xyzi-0123456789abcdef, host i-0123456789abcdef0' >"$R/srv/e15/e24/bringup-setup.log"
echo '{"slice_memory_max": 206158430208}' >"$RD/N320-g900/params.json"
out=$(prun "$P/res3" "$P/raw3" 2>&1)
check "pull: xyzi-<hex> is not rewritten (i-<hex> after a space is), a 12-digit slice_memory_max passes" \
  "$?/$(cat "$P/res3/chain/bringup-setup.log")/$(jget "$P/res3/runs/default/e24-resident/N320-g900/params.json" 'd["slice_memory_max"]')" \
  "0/setup: build xyzi-0123456789abcdef, host <INSTANCE>/206158430208"

if [ "$fails" = 0 ]; then
  echo "chain.test.sh: all checks passed"
else
  echo "chain.test.sh: $fails check(s) FAILED"
  exit 1
fi
