#!/usr/bin/env bash
# experiments/e22-restart-cost/rig/e22.sh --part 1|2|3|smoke [--only CELL] -- E22 (SPEC §4, PLAN rig steps 1-4) on the
# metal rig, under E20=1 E22=1 with E20_FPR_ORDER=4 (leaves baked-blk-o4 and orig-blk-o4).
#
#   part 1   restart cost: ship-300 and ship-30 x py_short py_import py_grep (pycache-baked) and shell_read read write
#            (E15's default point); restart_corpus.py's four calls, F after 45 s of idle; 11 sessions at N = 1.
#            No host changes. Results: $E15_ROOT/e22/part1/<arm>/<class>/ with cycles.json (analysis/restart.py).
#   part 3   zram at order 4: E19's lease and lease-zram cells at T = 35 s x py_short py_import py_grep; E19's pauser,
#            sampler and analysis. Needs E19's host-setup.sh up. Results: $E15_ROOT/e22/part3/<arm>/t35/<class>/.
#   part 2   long pauses: lease-zram on py_import, the pauser pausing at 35 s; about 240 s under ship-300 and about
#            1500 s under ship-1800; N = 3, three sessions at once. Needs host-setup.sh up. $E15_ROOT/e22/part2/<arm>/.
#   smoke    one session of each part's shape (not samples): $E15_ROOT/e22/smoke/.
# A cell whose cycles.json exists is skipped, so a rerun resumes.
set -euo pipefail
E15_PROG=e22.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] && [ "${E22:-}" = 1 ] || { printf '%s: E20=1 E22=1 are required\n' "$E15_PROG" >&2; exit 1; }
export E20_FPR_ORDER=4
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
for _d in "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20"; do [ -d "$_d/rig" ] && break; done
E20_DIR=$(cd "$_d" && pwd)
for _d in "$HERE/../../e19-pause-reclaim" "$HERE/../../e19"; do [ -d "$_d/rig" ] && break; done
E19_DIR=$(cd "$_d" && pwd)
E22_DIR=$(cd "$HERE/.." && pwd)
E15_MANIFEST=${E22_MANIFEST:-$HOME/e22-manifest.md}
PIN=(sudo -n bash "$E20_DIR/rig/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
PART="" ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
  --part) PART=${2:?}; shift ;;
  --only) ONLY=${2:?}; shift ;;
  *) die "unknown argument $1" ;;
  esac
  shift
done
case "$PART" in 1 | 2 | 3 | smoke) ;; *) die "--part 1|2|3|smoke" ;; esac
OUT=$E15_ROOT/e22/part$PART
[ "$PART" != smoke ] || OUT=$E15_ROOT/e22/smoke
CORP=$E15_ROOT/e22/corpora

point_of() { case "$1" in shell_read | read | write) echo default ;; *) echo pycache-baked ;; esac; }
src_corpus() { if [ "$(point_of "$1")" = default ]; then echo "$E15_CORPORA/default/corpus.jsonl"; else echo "$E15_CORPORA/pycache/corpus.jsonl"; fi; }

zram_on() {
  [ "$(swapon --show --noheadings | awk '{print $1}' | tr '\n' ' ')" = "/dev/zram0 " ] &&
    [ "$(cat /sys/fs/cgroup/e15.slice/e15-vms.slice/memory.swap.max)" = max ] && systemctl is-active --quiet e19-swapguard
}

preflight() {
  e20_require_pin
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  local l
  for l in baked-blk-o4 orig-blk-o4; do
    sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$l/manifest.json" || die "no leaf e20-$PIN8-$l (snapshot-e20.sh --fpr-order 4)"
  done
  case "$PART" in
  1) [ -z "$(swapon --show --noheadings 2>/dev/null)" ] || die "part 1 runs with swap off (host-setup.sh down)" ;;
  2 | 3) zram_on || die "parts 2 and 3 need E19's host-setup.sh up" ;;
  esac
}

# run_rung OUTDIR MODE N POINT CORPUS_DIR TAG [pauser args...]: one rung.sh run, sampler (and pauser) beside it; copies
# calls.jsonl, params.json and worker.log into OUTDIR. The rootfs file's cache is dropped first, as in E20 and E21.
run_rung() {
  local out=$1 mode=$2 n=$3 point=$4 cdir=$5 tag=$6 rc=0 spid ppid="" window run leaf
  shift 6
  case "$point" in default) leaf=$E15_SNAPDIR/e20-$PIN8-orig-blk-o4 ;; *) leaf=$E15_SNAPDIR/e20-$PIN8-baked-blk-o4 ;; esac
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$cdir/corpus-report.json")
  "${PIN[@]}" drop "$leaf/rootfs" >"$out/drop.json"
  run=$E15_ROOT/runs-e20/blk-o4/$point/$mode/N$n-$tag
  sudo -n python3 -I "$E20_DIR/rig/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leaf/rootfs" --zram /sys/block/zram0 --stop "$out/.stop" &
  spid=$!
  if [ $# -gt 0 ]; then
    sudo -n python3 -I "$E19_DIR/rig/pauser.py" --worker-log "$run/worker.log" --jail-base "$E15_JAIL" --vmcg "$E15_VMCG" \
      --out "$out/pauser.jsonl" --stop "$out/.stop" "$@" &
    ppid=$!
  fi
  log "rung $mode N=$n $point $tag (window $window s, log $out/rung.log)"
  env E20=1 E22=1 E20_ROOTFS=blk E20_FPR_ORDER=4 E15_CORPUS_OVERRIDE="$cdir/corpus.jsonl" E15_START_ZERO=1 \
    E15_MAX_SESSIONS="$(wc -l <"$cdir/corpus.jsonl")" E15_TAG="$tag" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" "$mode" "$n" "$point" >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  [ -z "$ppid" ] || wait "$ppid" || true
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc); see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
}

part1_cell() { # ARM CLASS SESSIONS
  local arm=$1 cls=$2 n=$3 out cdir
  [ -z "$ONLY" ] || [ "$ONLY" = "$arm/$cls" ] || return 0
  out=$OUT/$arm/$cls
  if [ -f "$out/cycles.json" ]; then log "skip $arm/$cls (done)"; return 0; fi
  cdir=$CORP/restart-s$n/$cls
  [ -f "$cdir/corpus.jsonl" ] || python3 -I "$HERE/restart_corpus.py" "$(src_corpus "$cls")" "$CORP/restart-s$n" \
    --classes "$cls" --sessions "$n" >/dev/null
  rm -rf -- "${out:?}"; mkdir -p "$out"
  run_rung "$out" "$arm" 1 "$(point_of "$cls")" "$cdir" "e22-$PART-$arm-$cls"
  python3 -I "$E22_DIR/analysis/restart.py" cycles --dir "$out" --arm "$arm" >"$out/cycles.json.tmp"
  mv "$out/cycles.json.tmp" "$out/cycles.json"
  log "cell $arm/$cls done"
}

zram_cell() { # STAGE-ARM(lease|lease-zram) MODE T CLASS SESSIONS N OUTDIR
  local arm=$1 mode=$2 t=$3 cls=$4 n=$5 nn=$6 out=$7 cdir foff
  if [ -f "$out/cycles.json" ]; then log "skip $out (done)"; return 0; fi
  cdir=$CORP/zram-s$n/t$t/$cls
  [ -f "$cdir/corpus.jsonl" ] || python3 -I "$E19_DIR/rig/stage_a_corpus.py" "$(src_corpus "$cls")" "$CORP/zram-s$n" \
    --t "$t" --classes "$cls" --sessions "$n" --prefix e22z >/dev/null
  foff=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["e19"]["f_offset_ms"])' "$cdir/corpus-report.json")
  rm -rf -- "${out:?}"; mkdir -p "$out"
  run_rung "$out" "$mode" "$nn" pycache-baked "$cdir" "e22-$PART-$arm-$mode-t$t-$cls" --arm "$arm" --t 35 --f-offset-ms "$foff"
  python3 -I "$E19_DIR/analysis/stage_a.py" cycles --dir "$out" --arm "$arm" --t 35 >"$out/cycles.json.tmp"
  mv "$out/cycles.json.tmp" "$out/cycles.json"
  log "cell $out done: $(python3 -I "$E19_DIR/analysis/stage_a.py" brief "$out/cycles.json")"
}

main() {
  preflight
  mkdir -p "$OUT"
  m_init
  m_section "E22 part $PART"
  local a c
  case "$PART" in
  1)
    for c in py_short py_import py_grep shell_read read write; do
      for a in ship-300 ship-30; do part1_cell "$a" "$c" 11; done
    done
    python3 -I "$E22_DIR/analysis/restart.py" summary "$OUT" >"$OUT/summary.json"
    ;;
  3)
    for c in py_short py_import py_grep; do
      for a in lease lease-zram; do
        [ -z "$ONLY" ] || [ "$ONLY" = "$a/$c" ] || continue
        zram_cell "$a" ship-300 35 "$c" 11 1 "$OUT/$a/t35/$c"
      done
    done
    python3 -I "$E19_DIR/analysis/stage_a.py" summary "$OUT" >"$OUT/summary.json"
    ;;
  2)
    # The pause lasts about T - 19 s (E19's cycle: py_analyze ~16 s, the pause at its end + 35 s, the resume 3 s
    # before F), and F must come before the lease's idle timeout: T = 259 under ship-300, 1519 under ship-1800.
    [ -z "$ONLY" ] || [ "$ONLY" = ship-300 ] && zram_cell lease-zram ship-300 259 py_import 3 3 "$OUT/ship-300"
    [ -z "$ONLY" ] || [ "$ONLY" = ship-1800 ] && zram_cell lease-zram ship-1800 1519 py_import 3 3 "$OUT/ship-1800"
    ;;
  smoke)
    for c in py_import shell_read; do part1_cell ship-30 "$c" 2; done
    if zram_on; then zram_cell lease-zram ship-300 35 py_import 2 1 "$OUT/zram"; else log "smoke: zram is off; the zram smoke is skipped"; fi
    ;;
  esac
  log "part $PART done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
