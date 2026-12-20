#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/chain.test.sh: chain.sh's stages, guards, seeds, halts and idempotence, and
# rung-grace.sh's grace-end re-run, with stub commands (E24_RUNG, E24_LADDER, E24_BASELINE, E24_SETUP, E24_SNAPSHOT,
# E24_JUDGE: its calls in $T/jcalls, so the other calls read as before; E24_MEASURED_DELTA: its calls in $T/mcalls, and
# each rung's and ladder's E15_WS_DELTA_MB and E15_K_MULT in $T/dcalls),
# cap.sh and turbo.sh on fake /proc and /sys roots, a fake predictions.json and a sudo stub. Nothing waits on a clock.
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
NT=$T/sys/devices/system/cpu/intel_pstate/no_turbo
echo 0 >"$NT"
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
echo "rung $1 $2 no_turbo=$(cat "$NT_FILE")" >>"$TCALLS"
[ "$1 $2 $3" != "${RUNG_FAIL:-}" ] || exit 1
S
cat >"$T/baseline" <<'S'
#!/usr/bin/env bash
echo "baseline $1 $2 E24=${E24:-}" >>"$STUB_CALLS"
echo "baseline $1 $2 delta=${E15_WS_DELTA_MB:-}" >>"$DCALLS"
mkdir -p "$E24_RUNS/$1/$2/N1"
# as baseline.py lists its runs: two evaluable seeds (rig paths), seed 2 skipped by tag, one class probe
r=/srv/e15/runs/$1/$2
printf '{"from": "%s %s no_turbo=%s", "runs": [{"dir": "%s/N1-s1"}, {"dir": "%s/N1-s3"}], "evaluable": [{"seed": 1, "dir": "%s/N1-s1"}], "skipped": [{"seed": 2, "tag": "s2"}], "probe_runs": [{"dir": "%s/N1-probe-build"}]}\n' \
  "$1" "$2" "$(cat "$NT_FILE")" "$r" "$r" "$r" "$r" >"$E24_RUNS/$1/$2/N1/baseline.json"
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
cat >"$T/ladder" <<'S'
#!/usr/bin/env bash
point=$1 arm=$2 n=$E15_LADDER_RUNGS seed=${E15_SEED:-1} tag=${E15_LADDER_TAG:-}
echo "ladder $point $arm $n s$seed tag=$tag wu=${E15_WARMUP_S:-} rung=$(basename "${E15_RUNG:-}") E24=${E24:-} km=${E15_K_MULT:-}" >>"$STUB_CALLS"
echo "ladder $arm $n s$seed delta=${E15_WS_DELTA_MB:-} km=${E15_K_MULT:-}" >>"$DCALLS"
echo "ladder $arm $n s$seed no_turbo=$(cat "$NT_FILE")" >>"$TCALLS"
v=$(awk -v a="$arm" -v n="$n" -v s="$seed" '$1 == a && $2 == n && $3 == s { v = $4 } END { print v }' "$SCEN")
if [ -z "$v" ]; then
  m=$(awk -v a="$arm" '$1 == a && $2 == "*" { sub("upto:", "", $4); v = $4 } END { print v }' "$SCEN")
  v=hold
  [ -z "$m" ] || [ "$n" -le "$m" ] || v=fail:cpu
fi
holds=false lab=null by=fail rc=0
case "$v" in
hold | stale) holds=true by=top_of_ladder ;;
fail:*) lab="\"${v#fail:}\"" ;;
none) lab='"none"' by=none rc=4 ;;
rigerr) exit 1 ;;
none-nojson) exit 4 ;;
esac
dir=$E24_RUNS/$point/$arm/N$n${tag:+-$tag}
mkdir -p "$dir"
printf '{"point": "%s", "arm": "%s", "e24": {"stopped_by": "%s", "rungs": [{"n": %s, "holds": %s, "label": %s, "dir": "%s"}]}}\n' \
  "$point" "$arm" "$by" "$n" "$holds" "$lab" "$dir" >"$E24_RUNS/$point/$arm/ladder.json"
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
cat >"$T/turbo" <<'S'
#!/usr/bin/env bash
echo "turbo $*" >>"$STUB_CALLS"
exec bash "$REAL_TURBO" "$@"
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
run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" SCEN="$T/scen" NT_FILE="$NT" REAL_CAP="$RIG/cap.sh" REAL_TURBO="$RIG/turbo.sh" \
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

echo "cell A′ (Ap: turbo off for the whole cell)"
# A fourth chain state ($O4): cell A, done, left every default baseline live as full.
O4=$T/out4
mkdir -p "$O4"
cp "$T/out/binaries.sha256" "$O4/"
for a in e24-resident e24-sbx e24-lease; do echo full >"$O4/baseline-default-$a.live"; done
host full
pred false false true
: >"$T/scen"
: >"$T/mscen"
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
# SPEC §10.1: cells.Ap is written from A′'s turbo-off calibrations, sealed before A′'s first measured rung
pred true false false
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap while ap_sealed is false: turbo off before the first calibration, the three calibrations, then refused before any measured rung, turbo on (EXIT trap) and its status" \
  "$?/$(grep -c 'REFUSED.*ap_sealed.*calibrations are done' <<<"$out")/$(calls)" \
  "2/1/turbo off;baseline default e24-resident E24=1;baseline default e24-sbx E24=1;baseline default e24-lease E24=1;turbo on;turbo status;"
check "Ap: no_turbo restored after the refusal, and matches the manifest" \
  "$(cat "$NT")/$(grep -c '^E24 Ap - TURBO on: no_turbo 0, matches the manifest' <<<"$out")/$(grep -c '^E24 Ap - TURBO off$' <<<"$out")" "0/1/1"
check "Ap: each calibration ran with turbo off and is marked live as noturbo" \
  "$(for a in e24-resident e24-sbx e24-lease; do printf '%s %s;' "$(cat "$O4/baseline-default-$a.live")" "$(jget "$O4/Ap-default-$a-baseline.json" 'd["from"]')"; done)" \
  "noturbo default e24-resident no_turbo=1;noturbo default e24-sbx no_turbo=1;noturbo default e24-lease no_turbo=1;"
check "Ap: every calibration seed and probe guard-checked (judge.py --guard-only), nothing else judged" \
  "$(grep -c -- ' --guard-only$' "$T/jcalls")/$(grep -vc -- '--guard-only' "$T/jcalls")" "12/0"
check "Ap: the resident calibration is the §9 baseline: freq's baseline step counts as done" \
  "$([ -e "$O4/freq-baseline.done" ] && echo "done")/$([ -e "$O4/freq-N160.done" ] && echo "done")" "done/"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap again, calibrated, still not ap_sealed: refused before turbo is switched" \
  "$?/$(grep -c 'REFUSED.*ap_sealed' <<<"$out")/$(calls)" "2/1/"
pred true false true
reset
out=$(OUT_AT=$O4 RUNG_FAIL="e24-resident 160 default" run Ap 2>&1)
check "Ap sealed: turbo off, calibrations skipped, the failed N=160 rung, then turbo on (EXIT trap) and its status" \
  "$?/$(calls)/$(cat "$NT")" \
  "1/turbo off;rung e24-resident 160 default tag=noturbo seed=1 wu=1200 grace= E24=1;turbo on;turbo status;/0"
# resident: the start rung 256 is none on seeds 1 and 2 (acknowledged for Ap's resident); 192 holds. sbx: none at its
# start rung, not acknowledged: halts.
printf '%s\n' 'e24-resident * * upto:192' 'e24-resident 256 1 none' 'e24-resident 256 2 none' 'e24-sbx 128 1 none' >"$T/scen"
echo "turbo off: no host resource binds at the fixed clock (investigated)" >"$O4/none-ack-Ap-e24-resident"
echo "stage A's ack" >"$O4/none-ack-A-e24-sbx"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap rerun: calibrations skipped, the two §9 rungs (tag noturbo, seed 1), the ladders, then turbo on and its status" \
  "$?/$(head -3 "$T/calls" | tr '\n' ';')/$(tail -2 "$T/calls" | tr '\n' ';')" \
  "4/turbo off;rung e24-resident 160 default tag=noturbo seed=1 wu=1200 grace= E24=1;rung e24-resident 256 default tag=noturbo seed=1 wu=1200 grace= E24=1;/turbo on;turbo status;"
check "Ap: the §9 rungs judged as freq judges them" "$(jcalls)" \
  "judge default/e24-resident/N160-noturbo e24-resident;judge default/e24-resident/N256-noturbo e24-resident;"
check "Ap: turbo off at every rung and ladder call, restored after the halt" \
  "$(grep -vc 'no_turbo=1$' "$T/tcalls")/$(grep -c . "$T/tcalls")/$(cat "$NT")" "0/7/0"
check "Ap: resident ladder from two below 384 (256), tag prefix p (p-s2), warm-up 1200, K x1; acked none steps down (R9)" \
  "$(grep 'ladder default e24-resident' "$T/calls" | cut -d' ' -f4-7,10 | tr '\n' ';')" \
  "256 s1 tag=p wu=1200 km=;192 s1 tag=p wu=1200 km=;192 s2 tag=p-s2 wu=1200 km=;256 s2 tag=p-s2 wu=1200 km=;"
check "Ap: the rungs' directories carry the p tag (cell A's stay)" \
  "$(jget "$O4/Ap-e24-resident/N192-s2.json" 'd["dir"].split("/")[-1]')/$(jget "$O4/Ap-e24-resident/N256-s1.json" 'd["dir"].split("/")[-1]')" \
  "N192-p-s2/N256-p"
check "Ap: none-ack-Ap-e24-resident acknowledges that arm: ACKED lines, its seeds.json (stage Ap) done" \
  "$(grep -c '^E24 Ap e24-resident N=256 seed=[12] none ACKED (turbo off: no host resource binds at the fixed clock (investigated))$' <<<"$out")/$(jget "$O4/Ap-e24-resident-seeds.json" '(d["stage"], d["n_max"], d["stopped_at"], d["label"], d["sealed_start_n"])')/$([ -e "$O4/Ap-e24-resident.done" ] && echo "done")" \
  "2/('Ap', 192, 256, 'none', 256)/done"
check "Ap: e24-sbx's none (no Ap ack; stage A's does not count) halts: start 128 (clamped), exit 4, HALT, lease never runs" \
  "$(grep 'ladder default e24-sbx' "$T/calls" | cut -d' ' -f4-6 | tr '\n' ';')/$([ -s "$O4/HALT" ] && echo halt)/$(grep -c '^E24 Ap e24-sbx HALT none' <<<"$out")/$(ncalls e24-lease)" \
  "128 s1 tag=p;/halt/1/0"
check "Ap: the §9 rungs' .done are freq's" "$([ -e "$O4/freq-N160.done" ] && [ -e "$O4/freq-N256.done" ] && echo "done")" "done"
rm -f "$O4/HALT" "$O4/none-ack-A-e24-sbx"
printf '%s\n' 'e24-sbx * * upto:192' 'e24-lease * * upto:192' >"$T/scen"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap rerun after the halt: exit 0, the §9 rungs and resident skipped, sbx resumes, lease from 128 (clamped)" \
  "$?/$(ncalls '^rung')/$(ncalls 'ladder default e24-resident')/$(grep 'ladder default e24-lease' "$T/calls" | head -1 | cut -d' ' -f4-6)" \
  "0/0/0/128 s1 tag=p"
check "Ap: one DONE line per arm run, no control rung (A2 is cell A's), turbo restored" \
  "$(grep -c '^E24 Ap e24-[a-z]* DONE' <<<"$out")/$(ncalls 'rung control')/$(cat "$NT")/$(tail -2 "$T/calls" | tr '\n' ';')" \
  "2/0/0/turbo on;turbo status;"
check "Ap: seeds.json per arm" "$(for a in e24-sbx e24-lease; do jget "$O4/Ap-$a-seeds.json" '(d["stage"], d["n_max"])'; done | tr '\n' ';')" \
  "('Ap', 192);('Ap', 192);"
reset
out=$(OUT_AT=$O4 run Ap 2>&1)
check "Ap again: all done, turbo not switched, its status checked against the manifest (R12)" "$?/$(calls)" "0/turbo status;"
reset
out=$(OUT_AT=$O4 run freq 2>&1)
check "freq after Ap: what Ap ran is skipped (baseline, N160, N256), turbo not switched, status checked" \
  "$?/$(calls)/$(grep -c '^E24 freq e24-resident .* SKIP' <<<"$out")" "0/turbo status;/3"
: >"$T/scen"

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
printf '# E15 rig manifest (ip-10-1-2-3)\n\n- 2026-12-18T00:00:00Z e24 cap.sh verify on ip-10-1-2-3 (10.1.2.3): MemTotal 188.0 GiB, PASS\n' \
  >"$R/home/e24-manifest.md"
RD=$R/srv/e15/runs/default/e24-resident
echo '{"host": "ip-10-1-2-3.ec2.internal", "holds": true}' >"$RD/N320-g900/record.json"
echo 'worker on 10.1.2.3' >"$RD/N320-g900/worker.log"
ln -s N320-g900 "$RD/N320"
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
check "pull: the chain's json, .done and logs, scrubbed" \
  "$(jget "$P/res/chain/A-e24-resident-seeds.json" 'd["n_max"]')/$([ -f "$P/res/chain/A-e24-resident.done" ] && echo "done")/$(cat "$P/res/chain/A-e24-resident/N320-s1.ladder.log")" \
  "448/done/ladder.sh on <RIG_HOST>: N=320 holds"
check "pull: small rung files and the re-run symlink only (no worker.log)" \
  "$(jget "$P/res/runs/default/e24-resident/N320/record.json" 'd["host"]')/$(readlink "$P/res/runs/default/e24-resident/N320")/$(find "$P/res" -name worker.log | wc -l | tr -d ' ')" \
  "<RIG_HOST>/N320-g900/0"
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

if [ "$fails" = 0 ]; then
  echo "chain.test.sh: all checks passed"
else
  echo "chain.test.sh: $fails check(s) FAILED"
  exit 1
fi
