#!/usr/bin/env bash
# shellcheck disable=SC2086 # RUNG, LADDER, BASELINE, SETUP, SNAPSHOT, CAP, TURBO, MDELTA and CL are command lines, split on purpose
# experiments/e24-density-model/rig/chain.sh STAGE [ARM...] -- E24's run chain on the E15 metal host (SPEC §8; PLAN Task 10).
#
# Run by the controller only, detached, from the staged copy:
#   cd /srv/e15 && nohup bash /srv/e15/src/e24/rig/chain.sh A >>/srv/e15/e24/A.out 2>&1 &
#
# Stages, in SPEC §8's order (the cap and the uncap between them are manual steps: this chain never reboots and never
# runs cap.sh apply or undo):
#   bringup     full    refuse the placeholder E24_MOCA_PIN (e24-pins.sh: the controller sets it by hand); check that
#                       `sudo -n perf stat -a -x, -e EVENTS sleep 1` works with perfsample.sh's own event list (E16's
#                       $SRC/e16/rig/perfsample.sh, which every rung runs; §3, §9): refused when it fails or reports any
#                       event <not supported> or <not counted>; setup.sh (E24=1); the leaf
#                       e17b-<pin8>-1024 (snapshot-e17b.sh, when missing) and setup.sh again for its end-to-end check;
#                       $OUT/binaries.sha256 of the three -e24 binaries; one short e24-resident N = 1 rung (tag
#                       e24banner) whose start banner rung.sh checks against SPEC §5's settings
#   cal-full    full    baseline.sh default ARM, per arm
#   smoke       full    rung.sh ARM 8 default, tag e24smoke, per arm (after cal-full: N = 8 needs the baseline)
#   A           full    cell A: default ladders, three arms, with seeds; then control
#   freq        full    turbo.sh off; baseline.sh default e24-resident; rungs 160 and 256 (tag noturbo, seed 1); turbo.sh
#                       on (also on a failed step: EXIT trap); turbo.sh status must show the no_turbo the manifest recorded
#   Ap          full    cell A′ (SPEC §6, added 2026-12-20), turbo off for the whole cell, as freq: turbo.sh off;
#                       baseline.sh default ARM per arm, each live as noturbo (Ap's resident one also counts as freq's
#                       baseline step); the ap_sealed check (below); with e24-resident, freq's two rungs (§9: the same
#                       steps, judged as freq judges them, their .done freq's, freq-N160.done and freq-N256.done, so each
#                       runs once, in whichever stage comes first); cell A's default ladders, three arms, with seeds,
#                       tag prefix p (cell A's directories stay), no control rung (A2 is cell A's); turbo.sh on and its
#                       status (EXIT trap)
#   cal-capped  capped  baseline.sh default e24-resident; baseline.sh lowduty ARM, three arms
#   B           capped  cell B: default ladder, e24-resident only, tag prefix b (cell A's directories stay), with seeds
#   C           capped  cell C: lowduty ladders, three arms, warm-up 3600 (ladder.sh's repeat: 7200, K doubled); control
# ARMs: a subset of the stage's (default all: e24-resident e24-sbx e24-lease; freq and B e24-resident; Ap runs freq's
# rungs only when e24-resident is one).
#
# Guards, each a refusal (exit 2) before anything runs: a HALT left by a none label; binaries.sha256 (every stage after
# bringup); host shape: bringup, smoke, cal-full, A, freq and Ap need MemTotal > 300 GiB, cal-capped, B and C need
# `cap.sh verify` and MemAvailable at idle above SH_HOST_MEM_FLOOR_MB (1536) + 2048 MiB (SPEC §6, recorded in
# capped-host.txt); predictions.json "sealed" for A, freq and Ap, "capped_sealed" for B and C (ruling R1). Ap's own
# "ap_sealed" (cells.Ap) is checked after its calibrations, before its first measured rung: SPEC §10.1 writes cells.Ap
# from A′'s turbo-off calibration, so an unsealed Ap calibrates, then refuses (exit 2, turbo back on). Before a step runs,
# the N = 1 baseline it is judged on must be live ($OUT/baseline-POINT-ARM.live: full, noturbo or capped, written by
# the baseline steps; freq and cal-capped replace default/e24-resident's, Ap every default one).
#
# Cells (SPEC §7): ladder A/B/A′ 128 192 256 320 384 448 512 576 640 768 896 1024, warm-up 1200 s; C 512 768 1024 1280 1536
# 1792 2048 2560 3072, warm-up 3600 s. Start: two rungs below predictions.json cells[CELL][ARM].range[0], clamped to the
# first rung; a start rung that fails steps down one rung at a time until a rung holds (E16's rule, ruling R9; N_max
# null, below_ladder, when the ladder's first rung fails). C's rungs run with E15_K_MULT=2 from the start (ruling R10,
# as E16 at low duty: its drift repeat then runs at K x4). Each ladder rung is one ladder.sh call (E15_LADDER_RUNGS=<n>,
# E15_RUNG=rung-grace.sh: the grace-end re-run), so a rerun after a rig error resumes at the rung that failed.
# chainlib.py plan decides the next call: seed 1 up to the first failure, then seed 2 (E15_LADDER_TAG s2) at the last
# hold and the first failure, seed 3 (s3) where they disagree, majority decides (v0.1 D4 (b)); a failure the seeds
# overturn climbs on. Each call's ladder.json moves
# to $OUT/STAGE-ARM/ladder-N<n>-s<seed>.json and its row to N<n>-s<seed>.json; the result is $OUT/STAGE-ARM-seeds.json.
# A ladder exit other than 0 or 4 is a rig error (its ladder.json is never read: it may be stale). Exit 4 (label none,
# SPEC §2), on any call, a seed run's too, writes $OUT/HALT first (before ladder.json is read; ruling R12), prints
# "E24 STAGE ARM HALT none" and runs nothing after it (rm HALT after the investigation). An investigated none can be
# acknowledged for one (stage, arm): the controller writes $OUT/none-ack-STAGE-ARM by hand (first line: the reason),
# then removes HALT. That (stage, arm)'s later exit 4s write no HALT: each is a failed rung for the climb, the step-down
# and the seeds, label none kept in its row, ladder.json and seeds.json, with one line "E24 STAGE ARM N=<n> seed=<s>
# none ACKED (<reason>)"; with no ladder.json row it is a rig error. Any other (stage, arm) still halts. A freq rerun
# (or Ap rerun) with every step done still checks turbo.sh status against the manifest (R12), without switching turbo. Control (A2): A and C end, once every
# arm of the cell is done, with rung.sh control TOP POINT (tag a2, the cell's warm-up and K: C's x2), TOP the highest
# rung any arm ran.
#
# The resident guard on every e24 rung (SPEC §5; final review I3): ladder rungs are judged by ladder.sh; every other e24
# rung step (smoke, the freq rungs) runs `judge.py RUNG_DIR ARM` after its rung, and the N = 1 ones (the banner rung,
# every calibration seed and class probe that baseline.json lists) `judge.py RUNG_DIR ARM --guard-only` (a rule verdict
# at N = 1 means nothing). Any non-zero judge exit fails the step as a rig error (RIG_ERROR line); a calibration whose
# guard trips is not marked live. Control (A2) is not an e24 arm: no judge.
#
# Workspace delta (finding F1; E16's chain, ruling 2026-11-06): rung.sh refuses a rung when N x K workspace deltas
# + 10% exceed the free disk, and its default delta (the template's allocated 22 MiB per image) overstates a reflinked
# image's use ~10x. Every e24 rung but the N = 1 ones (the calibrations, the banner) gets E15_WS_DELTA_MB (lib.sh
# workspace_delta_kb), next to its K multiplier: the (stage, arm)'s $OUT/delta-STAGE-ARM, else E24_WS_DELTA0_MB (4).
# After every counted rung (a ladder call's counted record, a smoke or freq rung) measured_delta.py (E16's, staged at
# $SRC/e16/rig/) writes the rung's measured delta there; when it fails the previous value stays ("E24 STAGE ARM delta
# keep"), never failing the step. Control gets the delta of the cell's last arm (e24-lease). rung-grace.sh's re-run
# inherits it. The delta is on each rung's START line (delta=NMiB) and in the ladder rows (ws_delta_mb). The < 10 GiB
# free sentinel stays the real guard.
#
# Output: "E24 <stage> <arm> ..." lines (arm "-" for the stage); a .done file per (stage, step) in $OUT, so a rerun skips
# finished steps. Exit 0 done, 1 a failed step or rig error, 2 refused or usage, 4 halted (none).
# Test hooks: E24_RUNG E24_LADDER E24_BASELINE E24_SETUP E24_SNAPSHOT E24_CAP E24_TURBO E24_JUDGE E24_MEASURED_DELTA
# replace the commands (command lines); E24_OUT E24_BIN E24_RUNS E24_PROC E24_SNAPDIR E24_PINS E24_PREDICTIONS E24_MANIFEST E24_PERFSAMPLE the
# paths.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGE=${1:-}
[ $# -eq 0 ] || shift
SRC=${E24_SRC:-/srv/e15/src}
OUT=${E24_OUT:-/srv/e15/e24}
BIN=${E24_BIN:-/srv/e15/bin}
RUNS=${E24_RUNS:-/srv/e15/runs}
PROC=${E24_PROC:-/proc}
SNAPDIR=${E24_SNAPDIR:-/srv/e15/snapshots}
PINS=${E24_PINS:-$HERE/e24-pins.sh}
PRED=${E24_PREDICTIONS:-$SRC/e24/predictions.json}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
RUNG=${E24_RUNG:-bash $SRC/e15/rig/rung.sh}
LADDER=${E24_LADDER:-bash $SRC/e15/rig/ladder.sh}
BASELINE=${E24_BASELINE:-bash $SRC/e15/rig/baseline.sh}
SETUP=${E24_SETUP:-bash $SRC/e15/rig/setup.sh}
SNAPSHOT=${E24_SNAPSHOT:-bash $SRC/e17/rig/snapshot-e17b.sh}
CAP=${E24_CAP:-bash $HERE/cap.sh}
TURBO=${E24_TURBO:-bash $HERE/turbo.sh}
JUDGE=${E24_JUDGE:-python3 $SRC/e24/analysis/judge.py}
PERFSAMPLE=${E24_PERFSAMPLE:-$SRC/e16/rig/perfsample.sh}
MDELTA=${E24_MEASURED_DELTA:-python3 $SRC/e16/rig/measured_delta.py}
CL="python3 $HERE/chainlib.py"
LADDER_AB=(128 192 256 320 384 448 512 576 640 768 896 1024)
LADDER_C=(512 768 1024 1280 1536 1792 2048 2560 3072)
ARMS3=(e24-resident e24-sbx e24-lease)
FLOOR_MB=1536 # lib.sh E15_FLOOR_MB, the worker's SH_HOST_MEM_FLOOR_MB
BINS=("$BIN/microvm-worker-e24" "$BIN/null-responder-e24" "$BIN/e15-driver-e24")
export E24=1 E15_HOST_PROFILE=fresh-metal
unset E15_TAG E15_SEED E15_WARMUP_S E15_WINDOW_S E15_SPREAD_S E15_GRACE_S E15_K_MULT E15_LADDER_RUNGS E15_LADDER_TAG \
  E15_RUNG E15_MAX_SESSIONS E15_START_ZERO E15_WS_DELTA_MB

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "E24 $STAGE $*"; }
refuse() {
  say "$1 REFUSED: $2"
  exit 2
}
usage() {
  echo "usage: chain.sh bringup|cal-full|smoke|A|freq|Ap|cal-capped|B|C [ARM...]" >&2
  exit 2
}

case "$STAGE" in
bringup | cal-full | smoke | A | Ap) HOST=full STAGE_ARMS=("${ARMS3[@]}") ;;
freq) HOST=full STAGE_ARMS=(e24-resident) ;;
cal-capped | C) HOST=capped STAGE_ARMS=("${ARMS3[@]}") ;;
B) HOST=capped STAGE_ARMS=(e24-resident) ;;
*) usage ;;
esac
ARMS=("$@")
[ $# -gt 0 ] || ARMS=("${STAGE_ARMS[@]}")
for a in "${ARMS[@]}"; do
  case " ${STAGE_ARMS[*]} " in *" $a "*) ;; *)
    echo "chain.sh: stage $STAGE runs ${STAGE_ARMS[*]}, not '$a'" >&2
    usage
    ;;
  esac
done
mkdir -p "$OUT"

# --- guards (exit 2, before anything runs) ------------------------------------------------------------------------
[ ! -e "$OUT/HALT" ] || refuse - "HALT present ($(cat "$OUT/HALT")): a none label stopped the chain (SPEC §2); investigate, report, then rm $OUT/HALT"
if [ "$STAGE" = bringup ]; then
  pin=$(sed -n 's/^E24_MOCA_PIN=//p' "$PINS" 2>/dev/null | tail -1)
  [[ "$pin" =~ ^[0-9a-f]{40}$ ]] && [ "$pin" != 0000000000000000000000000000000000000000 ] ||
    refuse - "E24_MOCA_PIN '${pin:-missing}' in $PINS is the placeholder or not a full sha: the controller sets it by hand before bring-up"
else
  [ -f "$OUT/binaries.sha256" ] || refuse - "no $OUT/binaries.sha256 (chain.sh bringup writes it)"
  bad=$($CL sha-check "$OUT/binaries.sha256") || refuse - "binaries changed since bring-up: $(echo "$bad" | tr '\n' ' ')"
fi
mem_kb() { awk -v k="$1:" '$1 == k && $2 ~ /^[0-9]+$/ { print $2; exit }' "$PROC/meminfo" 2>/dev/null; }
gib() { awk -v kb="$1" 'BEGIN { printf "%.1f", kb / 1048576 }'; }
total=$(mem_kb MemTotal)
[ -n "$total" ] || refuse - "no parseable MemTotal in $PROC/meminfo"
if [ "$HOST" = full ]; then
  [ "$total" -gt $((300 * 1048576)) ] || refuse - "the full host (SPEC §6) needs MemTotal > 300 GiB, this one has $(gib "$total") GiB"
else
  capout=$($CAP verify 2>&1) || refuse - "cap.sh verify failed: the capped host (SPEC §6) is not booted: $(echo "$capout" | tr '\n' ' ')"
  avail=$(mem_kb MemAvailable)
  need=$((FLOOR_MB + 2048))
  line="$(utc) $STAGE MemTotal $(gib "$total") GiB, MemAvailable $((${avail:-0} / 1024)) MiB at idle, floor $FLOOR_MB MiB, need > $need MiB"
  if [ -z "$avail" ] || [ $((avail / 1024)) -le "$need" ]; then
    echo "$line: FAIL" >>"$OUT/capped-host.txt"
    refuse - "MemAvailable at idle $((${avail:-0} / 1024)) MiB is not above the floor $FLOOR_MB MiB + 2048 MiB (SPEC §6)"
  fi
  echo "$line: ok" >>"$OUT/capped-host.txt"
  say "- capped host: $line: ok"
fi
case "$STAGE" in
A | freq) $CL sealed "$PRED" sealed || refuse - "predictions.json ($PRED) is not \"sealed\": true (SPEC §10)" ;;
B | C) $CL sealed "$PRED" capped_sealed || refuse - "predictions.json ($PRED) is not \"capped_sealed\": true (SPEC §10)" ;;
Ap) $CL sealed "$PRED" sealed || refuse - "predictions.json ($PRED) is not \"sealed\": true (SPEC §10)" ;; # ap_sealed: below
esac
if [ "$STAGE" = bringup ]; then
  # perfsample.sh's event list, as it runs on every rung: one unknown event fails its whole perf stat call, and every
  # field of that sample is null, aperf/mperf included (§9; final review M3)
  events=$(sed -n 's/.*sudo -n perf stat -a -x, -e \([^ ]*\) sleep .*/\1/p' "$PERFSAMPLE" 2>/dev/null | head -1)
  [ -n "$events" ] || refuse - "no perf stat event list in $PERFSAMPLE (run E24's sync.sh)"
  # shellcheck disable=SC2024 # the log is the login user's on purpose; sudo runs perf only
  sudo -n perf stat -a -x, -e "$events" sleep 1 >"$OUT/bringup-perf.log" 2>&1 || # timing: perf stat's own 1 s sample
    refuse - "sudo -n perf stat -a -x, -e $events sleep 1 failed (perf must work for SPEC §3, §9; $OUT/bringup-perf.log)"
  bad=$(grep -E '<not supported>|<not counted>' "$OUT/bringup-perf.log" | tr '\n' ' ')
  [ -z "$bad" ] || refuse - "perf stat reports events perfsample.sh needs as unusable: $bad($OUT/bringup-perf.log)"
fi

# --- steps -----------------------------------------------------------------------------------------------------------
# DONE_AS, when set (for one call), names the stage whose .done a step reads and writes: freq's rungs, which Ap runs too.
is_done() { [ -f "$OUT/${DONE_AS:-$STAGE}-$1.done" ]; }
skip_line() { say "$1 SKIP (done $(cat "$OUT/${DONE_AS:-$STAGE}-$2.done"))"; }
# step LABEL KEY CMD...: CMD once, its output in $OUT/STAGE-KEY.log; skipped when STAGE-KEY.done exists (DONE_AS-KEY.done
# when DONE_AS is set). STEP_NOTE, when set, goes on the START line.
step() {
  local label=$1 key=$2 st=0 log=$OUT/$STAGE-$2.log
  shift 2
  if is_done "$key"; then
    skip_line "$label" "$key"
    return 0
  fi
  say "$label START $(utc)${STEP_NOTE:+ $STEP_NOTE} log $log"
  "$@" >"$log" 2>&1 || st=$?
  if [ "$st" = 0 ]; then
    utc >"$OUT/${DONE_AS:-$STAGE}-$key.done"
    say "$label OK $(utc)"
  else
    say "$label FAILED exit $st (log $log)"
    ! grep -q '^chain.sh: RIG_ERROR' "$log" || say "$label $(grep -m1 '^chain.sh: RIG_ERROR' "$log" | cut -c11-)"
  fi
  return "$st"
}
# shellcheck disable=SC2329 # called from judged, baseline and banner, which run through step "$@"
# judge_dir DIR ARM [--guard-only]: judge.py on one e24 rung; any non-zero exit is a rig error (1).
judge_dir() {
  local jrc=0
  $JUDGE "$1" "$2" ${3:-} || jrc=$?
  [ "$jrc" = 0 ] || {
    echo "chain.sh: RIG_ERROR judge.py${3:+ $3} exit $jrc on $1 (its e24-verdict.json says why)"
    return 1
  }
}
# shellcheck disable=SC2329 # judged runs through step "$@"
# judged ARM DIR CMD...: CMD (a rung.sh call writing DIR), then judge.py DIR ARM (SPEC §5's guard, and the rule).
judged() {
  local arm=$1 dir=$2
  shift 2
  "$@" || return
  judge_dir "$dir" "$arm"
}
# delta STAGE ARM: the per-image workspace delta (MiB) for the arm's next rung: measured on its last counted rung, else
# E24_WS_DELTA0_MB (4).
delta() {
  local f=$OUT/delta-$1-$2
  if [ -s "$f" ]; then cat "$f"; else echo "${E24_WS_DELTA0_MB:-4}"; fi
}
# note_delta STAGE ARM DIR: measured_delta.py DIR into the arm's delta file; on its failure the delta stays (one keep
# line). Always 0: a measurement never fails the step.
note_delta() {
  local d
  if d=$($MDELTA "$3" 2>/dev/null) && [[ "$d" =~ ^[0-9]+$ ]] && [ "$d" -gt 0 ]; then
    echo "$d" >"$OUT/delta-$1-$2"
    echo "E24 $1 $2 delta ${d}MiB (measured on $3)"
  else
    echo "E24 $1 $2 delta keep $(delta "$1" "$2")MiB (measured_delta.py found no disk samples in $3)"
  fi
  return 0
}
# rung_step LABEL KEY ARM DIR CMD...: a judged e24 rung step (CMD writes DIR) with the arm's delta; DIR measured when
# the step ran now (a done step is not re-measured).
rung_step() {
  local label=$1 key=$2 arm=$3 dir=$4 ran=1 dl
  shift 4
  ! is_done "$key" || ran=0
  dl=$(delta "$STAGE" "$arm")
  STEP_NOTE="delta=${dl}MiB" step "$label" "$key" judged "$arm" "$dir" env E15_WS_DELTA_MB="$dl" "$@" || return
  [ "$ran" = 0 ] || note_delta "$STAGE" "$arm" "$dir"
}
# need_live POINT ARM WANT: the N = 1 baseline live for POINT/ARM must be WANT, else refuse.
need_live() {
  local got
  got=$(cat "$OUT/baseline-$1-$2.live" 2>/dev/null || echo none)
  [ "$got" = "$3" ] || refuse "$2" "the live $1 N = 1 baseline is '$got', this step needs '$3' (run the stage that calibrates it)"
}
# shellcheck disable=SC2329 # baseline and banner run through step "$@"
# baseline POINT ARM LIVE: baseline.sh POINT ARM; keep a copy in $OUT and mark it live (unmarked while it runs: baseline.sh
# removes the old baseline.json first).
# Every calibration seed and class probe baseline.json lists is guard-checked first (judge.py --guard-only).
baseline() {
  local d dirs
  rm -f "$OUT/baseline-$1-$2.live"
  $BASELINE "$1" "$2" || return
  dirs=$($CL cal-dirs "$RUNS/$1/$2/N1/baseline.json" "$RUNS/$1/$2") || return 1
  for d in $dirs; do judge_dir "$d" "$2" --guard-only || return 1; done
  cp -p "$RUNS/$1/$2/N1/baseline.json" "$OUT/$STAGE-$1-$2-baseline.json" && echo "$3" >"$OUT/baseline-$1-$2.live"
}
# shellcheck disable=SC2329
banner() {
  env E15_TAG=e24banner E15_WARMUP_S=0 E15_WINDOW_S=60 E15_SPREAD_S=0 E15_MAX_SESSIONS=1 E15_START_ZERO=1 \
    $RUNG e24-resident 1 default || return
  judge_dir "$RUNS/default/e24-resident/N1-e24banner" e24-resident --guard-only || return 1
  local b
  b=$(grep -m1 'microvm-worker: relay=' "$RUNS/default/e24-resident/N1-e24banner/worker.log" 2>/dev/null)
  [ -n "$b" ] || {
    echo "chain.sh: no start banner in $RUNS/default/e24-resident/N1-e24banner/worker.log"
    return 1
  }
  echo "banner: $b"
}

# ladder_call POINT ARM N SEED WARMUP TAGP KMULT DIR: one ladder.sh call (E15_K_MULT=KMULT unless empty); its row into
# DIR. 0, 1 rig error, 4 halted.
ladder_call() {
  local point=$1 arm=$2 n=$3 seed=$4 wu=$5 tag=$6 km=$7 rd=$8 lrc=0 res dl cdir
  [ "$seed" = 1 ] || tag=${tag:+$tag-}s$seed
  local log=$rd/N$n-s$seed.ladder.log inv=$rd/ladder-N$n-s$seed.json
  dl=$(delta "$STAGE" "$arm")
  local envs=(E15_LADDER_RUNGS="$n" E15_SEED="$seed" E15_WARMUP_S="$wu" E15_WS_DELTA_MB="$dl" E15_RUNG="$HERE/rung-grace.sh")
  [ -z "$tag" ] || envs+=(E15_LADDER_TAG="$tag")
  [ -z "$km" ] || envs+=(E15_K_MULT="$km")
  say "$arm N=$n seed=$seed START $(utc)${tag:+ tag $tag} delta=${dl}MiB log $log"
  env "${envs[@]}" $LADDER "$point" "$arm" >"$log" 2>&1 || lrc=$?
  if [ "$lrc" != 0 ] && [ "$lrc" != 4 ]; then
    say "$arm N=$n seed=$seed RIG_ERROR ladder.sh exit $lrc ($(tail -1 "$log")); its ladder.json is not read"
    return 1
  fi
  # A none the controller acknowledged for this (stage, arm) ($OUT/none-ack-STAGE-ARM, first line the reason) is a
  # failed rung like any other: no HALT, its label none kept in the row and the moved ladder.json.
  local ack=$OUT/none-ack-$STAGE-$arm reason
  if [ "$lrc" = 4 ] && [ -e "$ack" ]; then
    reason=$(head -1 "$ack")
    lrc=0
  fi
  # A none label halts first (ruling R12): HALT is written before ladder.json is moved or read, so the chain halts even
  # when they fail.
  [ "$lrc" != 4 ] || echo "$STAGE $arm N=$n seed=$seed $(utc)" >"$OUT/HALT"
  if ! mv "$RUNS/$point/$arm/ladder.json" "$inv" 2>/dev/null || ! res=$($CL row "$inv" "$rd/N$n-s$seed.json" "$n" "$seed" "$dl"); then
    say "$arm N=$n seed=$seed RIG_ERROR no e24 row for N=$n in $RUNS/$point/$arm/ladder.json"
    res=""
    [ "$lrc" = 4 ] || return 1
  fi
  [ -z "$res" ] || say "$arm N=$n seed=$seed holds=${res% *} label=${res#* }"
  if [ "$lrc" = 4 ]; then
    say "$arm HALT none (N=$n seed=$seed: no host resource ran out, SPEC §2; investigate and report before the next cell, then rm $OUT/HALT; to go on past later ones, write the reason to $ack first)"
    return 4
  fi
  [ -z "${reason+x}" ] || say "$arm N=$n seed=$seed none ACKED (${reason:-no reason in $ack})"
  # the counted record's directory (the repeat's, the re-run's): the arm's next delta
  cdir=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["dir"] or "")' "$rd/N$n-s$seed.json" 2>/dev/null)
  note_delta "$STAGE" "$arm" "${cdir:-$RUNS/$point/$arm/N$n${tag:+-$tag}}"
}

# cell_arm CELL POINT ARM WARMUP TAGP LIVE KMULT RUNG...: one cell x arm, seeds and all, into $OUT/STAGE-ARM-seeds.json.
cell_arm() {
  local cell=$1 point=$2 arm=$3 wu=$4 tagp=$5 live=$6 km=$7 start nx rc sum
  shift 7
  local lad=("$@") rd=$OUT/$STAGE-$arm
  if is_done "$arm"; then
    skip_line "$arm" "$arm"
    return 0
  fi
  need_live "$point" "$arm" "$live"
  start=$($CL start "$PRED" "$cell" "$arm" "${lad[@]}") || refuse "$arm" "no start rung from $PRED (cells.$cell.$arm.range)"
  mkdir -p "$rd"
  say "$arm START $(utc) cell $cell point $point start N=$start warm-up ${wu}s"
  while :; do
    nx=$($CL next "$rd" "$start" "${lad[@]}") || return 1
    [ "$nx" != "done" ] || break
    rc=0
    ladder_call "$point" "$arm" "${nx% *}" "${nx#* }" "$wu" "$tagp" "$km" "$rd" || rc=$?
    [ "$rc" = 0 ] || return "$rc"
  done
  sum=$($CL assemble "$rd" "$OUT/$STAGE-$arm-seeds.json" "$STAGE" "$point" "$arm" "$start" "${lad[@]}") || return 1
  utc >"$OUT/$STAGE-$arm.done"
  say "$arm DONE $(utc) $sum ($OUT/$STAGE-$arm-seeds.json)"
}

# control POINT WARMUP [KMULT]: rung.sh control TOP POINT once every arm of the cell is done (A2); E15_K_MULT=KMULT
# unless empty, as the cell's arms (C: x2, ruling R10); E15_WS_DELTA_MB the delta of the cell's last arm (not measured:
# no rung follows it).
control() {
  local a top dl dirs=() missing=() km=()
  [ -z "${3:-}" ] || km=(E15_K_MULT="$3")
  for a in "${ARMS3[@]}"; do
    is_done "$a" || missing+=("$a")
    dirs+=("$OUT/$STAGE-$a")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    say "control WAIT (arms not done: ${missing[*]})"
    return 0
  fi
  if is_done control; then
    skip_line control control
    return 0
  fi
  top=$($CL top "${dirs[@]}") || return 1
  dl=$(delta "$STAGE" "${ARMS3[${#ARMS3[@]} - 1]}")
  STEP_NOTE="delta=${dl}MiB" step "control N=$top" control \
    env E15_TAG=a2 E15_WARMUP_S="$2" "${km[@]}" E15_WS_DELTA_MB="$dl" $RUNG control "$top" "$1"
}

# freq and Ap: turbo off for the stage (turbo_off), back on and checked against the manifest's recorded no_turbo (also
# from the EXIT trap). Their lines name the arm e24-resident in freq, "-" (the stage) in Ap; the log is STAGE-turbo.log.
TURBO_OFF=0
TURBO_LOG=$OUT/$STAGE-turbo.log
TURBO_WHO=-
[ "$STAGE" != freq ] || TURBO_WHO=e24-resident
turbo_off() {
  $TURBO off >>"$TURBO_LOG" 2>&1 || {
    say "$TURBO_WHO TURBO turbo.sh off FAILED ($TURBO_LOG; exit 5: no intel_pstate, pin with cpupower, SPEC §9)"
    exit 1
  }
  TURBO_OFF=1
  say "$TURBO_WHO TURBO off"
}
# shellcheck disable=SC2329 # turbo_back and on_exit run from the EXIT trap
turbo_back() {
  [ "$TURBO_OFF" = 1 ] || return 0
  TURBO_OFF=0
  $TURBO on >>"$TURBO_LOG" 2>&1 || {
    say "$TURBO_WHO TURBO turbo.sh on FAILED ($TURBO_LOG): restore by hand"
    return 1
  }
  turbo_check on
}
# turbo_check WHAT: turbo.sh status's no_turbo must be the one the manifest's last turbo.sh off line recorded.
turbo_check() {
  local got want
  got=$($TURBO status 2>>"$TURBO_LOG" | awk '$1 == "no_turbo" { print $2 }')
  want=$(sed -n 's/.* e24 turbo.sh off: no_turbo \([^ ]*\) -> 1 .*/\1/p' "$MANIFEST" 2>/dev/null | tail -1)
  if [ -z "$want" ] || [ "$got" != "$want" ]; then
    say "$TURBO_WHO TURBO MISMATCH no_turbo ${got:-unknown}, the manifest recorded ${want:-nothing}"
    return 1
  fi
  say "$TURBO_WHO TURBO $1: no_turbo $got, matches the manifest"
}
# freq_rungs: SPEC §9's rungs 160 and 256 (tag noturbo, seed 1, warm-up 1200), each judged (judge.py DIR e24-resident),
# against the live noturbo baseline. Their .done are freq's in either stage (DONE_AS=freq): each runs once.
freq_rungs() {
  local n
  for n in 160 256; do
    DONE_AS=freq is_done "N$n" || need_live default e24-resident noturbo
    DONE_AS=freq rung_step "e24-resident N=$n (turbo off)" "N$n" e24-resident "$RUNS/default/e24-resident/N$n-noturbo" \
      env E15_TAG=noturbo E15_SEED=1 E15_WARMUP_S=1200 $RUNG e24-resident "$n" default || return 1
  done
}
# shellcheck disable=SC2329
on_exit() {
  local st=$?
  turbo_back || st=1
  exit "$st"
}
trap on_exit EXIT
trap 'exit 1' INT TERM

rc=0
case "$STAGE" in
bringup)
  leaf=e17b-${pin:0:8}-1024
  step setup setup $SETUP || exit 1
  if [ -f "$SNAPDIR/$leaf/manifest.json" ] && ! is_done snapshot; then
    say "snapshot leaf $leaf exists" && utc >"$OUT/$STAGE-snapshot.done"
  fi
  step "snapshot $leaf" snapshot env E17B=1 $SNAPSHOT --ram-mb 1024 --leaf "$leaf" || exit 1
  step "setup (end-to-end check)" setup-e2e $SETUP || exit 1
  step binaries.sha256 sha256 $CL sha-write "$OUT/binaries.sha256" "${BINS[@]}" || exit 1
  step "e24-resident banner" banner banner || exit 1
  say "- banner: $(grep -m1 '^banner: ' "$OUT/$STAGE-banner.log" 2>/dev/null | cut -c9-)"
  ;;
cal-full)
  for arm in "${ARMS[@]}"; do step "$arm default" "default-$arm" baseline default "$arm" full || exit 1; done
  ;;
smoke)
  for arm in "${ARMS[@]}"; do
    is_done "$arm" || need_live default "$arm" full
    rung_step "$arm N=8" "$arm" "$arm" "$RUNS/default/$arm/N8-e24smoke" env E15_TAG=e24smoke $RUNG "$arm" 8 default || exit 1
  done
  ;;
A | C)
  # C: K x2 from the start (ruling R10, E16's low-duty ruling), so ladder.sh's drift repeat runs at K x4
  if [ "$STAGE" = A ]; then set -- A default 1200 full "" "${LADDER_AB[@]}"; else set -- C lowduty 3600 capped 2 "${LADDER_C[@]}"; fi
  for arm in "${ARMS[@]}"; do
    cell_arm "$1" "$2" "$arm" "$3" "" "$4" "$5" "${@:6}" || exit $?
  done
  control "$2" "$3" "$5" || rc=1
  ;;
B)
  cell_arm B default e24-resident 1200 b capped "" "${LADDER_AB[@]}" || exit $?
  ;;
freq)
  if is_done baseline && is_done N160 && is_done N256; then
    for k in baseline N160 N256; do skip_line "e24-resident $k" "$k"; done
    turbo_check "rerun check" || exit 1 # ruling R12: a restore that failed its check never reruns as a success
    exit 0
  fi
  turbo_off
  step "e24-resident baseline (turbo off)" baseline baseline default e24-resident noturbo || exit 1
  freq_rungs || exit 1
  ;;
Ap)
  left=0
  for arm in "${ARMS[@]}"; do is_done "default-$arm" && is_done "$arm" || left=1; done
  case " ${ARMS[*]} " in *" e24-resident "*) DONE_AS=freq is_done N160 && DONE_AS=freq is_done N256 || left=1 ;; esac
  if [ "$left" = 0 ]; then
    for arm in "${ARMS[@]}"; do skip_line "$arm" "$arm"; done
    turbo_check "rerun check" || exit 1 # ruling R12, as freq
    exit 0
  fi
  # SPEC §10.1: cells.Ap is written from A′'s calibrations and sealed before its first measured rung
  ap_gate() {
    $CL sealed "$PRED" ap_sealed || refuse - "predictions.json ($PRED) is not \"ap_sealed\": true: A′'s turbo-off calibrations are done (live noturbo); write cells.Ap from them and cell A's rungs, seal it (SPEC §10.1), then rerun Ap"
  }
  cal_left=0
  for arm in "${ARMS[@]}"; do is_done "default-$arm" || cal_left=1; done
  [ "$cal_left" = 1 ] || ap_gate # calibrated already: refuse before switching turbo
  turbo_off
  for arm in "${ARMS[@]}"; do
    step "$arm default (turbo off)" "default-$arm" baseline default "$arm" noturbo || exit 1
  done
  case " ${ARMS[*]} " in *" e24-resident "*)
    # Ap's resident calibration is the §9 check's baseline (SPEC §8 step 4): freq's baseline step is done
    [ -e "$OUT/freq-baseline.done" ] || cp -p "$OUT/Ap-default-e24-resident.done" "$OUT/freq-baseline.done"
    ;;
  esac
  ap_gate
  case " ${ARMS[*]} " in *" e24-resident "*) freq_rungs || exit 1 ;; esac
  for arm in "${ARMS[@]}"; do
    cell_arm Ap default "$arm" 1200 p noturbo "" "${LADDER_AB[@]}" || exit $?
  done
  ;;
cal-capped)
  for arm in "${ARMS[@]}"; do
    [ "$arm" != e24-resident ] || step "$arm default" "default-$arm" baseline default "$arm" capped || exit 1
  done
  for arm in "${ARMS[@]}"; do step "$arm lowduty" "lowduty-$arm" baseline lowduty "$arm" capped || exit 1; done
  ;;
esac
exit "$rc"
