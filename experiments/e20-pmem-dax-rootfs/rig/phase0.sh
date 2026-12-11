#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/phase0.sh [--only FIXTURE/ROOTFS/MODE/CLASS] -- E20 Phase 0 (SPEC §6,
# PLAN Tasks 5 and 8) on the metal rig, under E20=1, after the snapshots, the baked template and the pin
# helper exist (rig/README.md's bring-up order).
#
# Every cell is one rung.sh run at N = 1 (N = 2 for a pair) on an idle worker, with E15_CORPUS_OVERRIDE set to
# phase0_corpus.py's session for the class, and vm_sampler.py sampling every VM at 1 Hz meanwhile:
#
#   baked x {blk, pmem-nodax, pmem-dax, pmem-dax-pin} x {ship-300, sbx} x the five classes   (steps 2, 3)
#   orig  x {blk, pmem-dax-pin} x {ship-300, sbx} x py_import                               (context)
#   baked x {pmem-dax, pmem-dax-pin} x ship-300 x pair-py_import: two sessions in turn     (step 5)
#
# Every cell runs at N = 1: rung.sh needs an N = 1 baseline for any N > 1. A pair's two sessions run one after
# the other, and the first session's lease outlives it (idle timeout 300 s), so both VMs map the rootfs file
# at the second session's readings; pair.json is phase0_readings.py's pair summary of that tick.
#
# Before each cell the rootfs file's clean page cache is dropped (pin-file.sh drop), so every cell starts
# cold and its first reader is charged; in a pmem-dax-pin cell rung.sh starts the pin, which drops and then
# locks the file before the worker starts. Results go to $E15_ROOT/e20/phase0/<fixture>/<rootfs>/<mode>/<class>/:
# samples.jsonl, calls.jsonl, params.json, rung.log and readings.json (analysis/phase0_readings.py). A cell
# whose readings.json exists is skipped, so a rerun resumes. gate.json is SPEC §6's gate: baked, ship-300,
# py_import, plus15, blk against pmem-dax-pin. Step 4 (the write test) is snapshot-e20.sh --write-test.
set -euo pipefail
E15_PROG=phase0.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || {
  printf '%s: E20=1 is required\n' "$E15_PROG" >&2
  exit 1
}
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do
  [ -f "$_lib" ] && break
done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
E20_DIR=$(cd "$HERE/.." && pwd)
P0=$E15_ROOT/e20/phase0
PIN=(sudo -n bash "$HERE/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs FIXTURE/ROOTFS/MODE/CLASS}

dev_of() { case "$1" in blk) echo blk ;; pmem-nodax) echo pmem ;; pmem-dax | pmem-dax-pin) echo dax ;; esac; }
point_of() { if [ "$1" = baked ]; then echo pycache-baked; else echo pycache; fi; }

preflight() {
  e20_require_pin
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on; E20 runs with swap off"
  local l
  for l in baked-blk baked-pmem baked-dax orig-blk orig-dax; do
    sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$l/manifest.json" || die "no snapshot e20-$PIN8-$l (snapshot-e20.sh)"
  done
  [ -f "$E15_ROOT/template-pycache-d256-baked/workspace.img" ] || die "no baked template (template-e20.sh)"
  [ -x "$E15_ROOT/bin/e20-pin-file" ] || die "no $E15_ROOT/bin/e20-pin-file (pin-file.sh build)"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  [ -f "$E15_CORPORA/pycache/corpus.jsonl" ] || die "no pycache corpus at $E15_CORPORA/pycache"
}

run_cell() { # FIXTURE ROOTFS MODE CLASS [SESSIONS]
  local fx=$1 rootfs=$2 mode=$3 cls=$4 sessions=${5:-1} n=1 leafdir out tag corpus window rc=0 spid run
  [ -z "$ONLY" ] || [ "$ONLY" = "$fx/$rootfs/$mode/$cls" ] || return 0
  out=$P0/$fx/$rootfs/$mode/$cls
  if [ -f "$out/readings.json" ]; then
    log "skip $fx/$rootfs/$mode/$cls (done)"
    return 0
  fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-$fx-$(dev_of "$rootfs")
  corpus=$P0/corpora/$cls/corpus.jsonl
  tag=e20p0-$fx-$rootfs-$cls
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$P0/corpora/$cls/corpus-report.json")
  [ "$rootfs" = pmem-dax-pin ] || "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$HERE/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leafdir/rootfs" --file "memfile=$leafdir/memfile" --stop "$out/.stop" &
  spid=$!
  log "cell $fx/$rootfs/$mode/$cls: rung.sh $mode $n $(point_of "$fx") (window $window s, log $out/rung.log)"
  env E20=1 E20_ROOTFS="$rootfs" E15_CORPUS_OVERRIDE="$corpus" E15_START_ZERO=1 E15_MAX_SESSIONS="$sessions" \
    E15_TAG="$tag" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" "$mode" "$n" "$(point_of "$fx")" >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  # lib.sh's E20 runs root is per rootfs arm: $E15_ROOT/runs-e20/<E20_ROOTFS>.
  run=$E15_ROOT/runs-e20/$rootfs/$(point_of "$fx")/$mode/N$n-$tag
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for $fx/$rootfs/$mode/$cls; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$out/"
  python3 -I "$E20_DIR/analysis/phase0_readings.py" readings --calls "$out/calls.jsonl" \
    --samples "$out/samples.jsonl" --arm "$fx/$rootfs/$mode" >"$out/readings.json.tmp"
  if [ "$sessions" -gt 1 ]; then
    python3 -I "$E20_DIR/analysis/phase0_readings.py" pair --calls "$out/calls.jsonl" \
      --samples "$out/samples.jsonl" >"$out/pair.json"
  fi
  mv "$out/readings.json.tmp" "$out/readings.json"
  log "cell $fx/$rootfs/$mode/$cls done: $(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("; ".join("%s ok=%s first %.0f ms second %.0f ms" % (s["session"], s["ok"], s["first_ms"], s["second_ms"]) for s in d["sessions"]))' "$out/readings.json")"
}

main() {
  preflight
  mkdir -p "$P0"
  m_init
  m_section "E20 Phase 0"
  if [ ! -f "$P0/corpora/py_short/corpus.jsonl" ]; then
    python3 -I "$HERE/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora" --pair py_import >/dev/null
  fi
  m_note "E20 Phase 0 results under $P0 (runs under $E15_RUNS)"
  local rootfs mode cls
  # The gate's two cells first, so a rig error shows before the long tail.
  run_cell baked blk ship-300 py_import
  run_cell baked pmem-dax-pin ship-300 py_import
  for rootfs in blk pmem-nodax pmem-dax pmem-dax-pin; do
    for mode in ship-300 sbx; do
      for cls in py_short py_import py_grep py_analyze py_test; do
        run_cell baked "$rootfs" "$mode" "$cls"
      done
    done
  done
  for rootfs in blk pmem-dax-pin; do
    for mode in ship-300 sbx; do run_cell orig "$rootfs" "$mode" py_import; done
  done
  for rootfs in pmem-dax pmem-dax-pin; do run_cell baked "$rootfs" ship-300 pair-py_import 2; done
  if [ -z "$ONLY" ]; then
    python3 -I "$E20_DIR/analysis/phase0_readings.py" gate \
      --blk "$P0/baked/blk/ship-300/py_import/readings.json" \
      --dax "$P0/baked/pmem-dax-pin/ship-300/py_import/readings.json" >"$P0/gate.json"
    log "gate: $(cat "$P0/gate.json" | tr -d '\n ')"
  fi
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
