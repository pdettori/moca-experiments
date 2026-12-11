#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/phase1.sh [--only FIXTURE/ROOTFS/MODE/CLASS] -- E20 Phase 1 (SPEC §7, PLAN Task 10,
# sealed deviation D1) on the metal rig, under E20=1, after Phase 0. phase0.sh's procedure with eleven sessions per
# cell, one after another in one rung at N = 1: session 00 warms the host page cache and is excluded, sessions
# 01-10 are the ten samples. Lease cells idle 55 s after each session's second call (its +15 s and +45 s readings);
# per-Exec cells close 1 s after (the driver's sampler needs three calls a session; deviation D1a). Lease readings follow each session's own VM by the worker's lease start
# lines (earlier sessions' leases are still alive). Results: $E15_ROOT/e20/phase1/<fixture>/<rootfs>/<mode>/<class>/.
#
# The rest of this header is phase0.sh's.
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
E15_PROG=phase1.sh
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
P0=$E15_ROOT/e20/phase1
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

run_cell() { # FIXTURE ROOTFS MODE CLASS
  local fx=$1 rootfs=$2 mode=$3 cls=$4 sessions=11 n=1 leafdir cdir out tag corpus window rc=0 spid run
  [ -z "$ONLY" ] || [ "$ONLY" = "$fx/$rootfs/$mode/$cls" ] || return 0
  out=$P0/$fx/$rootfs/$mode/$cls
  if [ -f "$out/readings.json" ]; then
    log "skip $fx/$rootfs/$mode/$cls (done)"
    return 0
  fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-$fx-$(dev_of "$rootfs")
  if [ "$mode" = sbx ]; then cdir=$P0/corpora-sbx/$cls; else cdir=$P0/corpora-lease/$cls; fi
  corpus=$cdir/corpus.jsonl
  tag=e20p1-$fx-$rootfs-$cls
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$cdir/corpus-report.json")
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
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
  local wl=()
  # Each session's own VM(s): lease sessions by the worker's lease start lines, per-Exec sessions by its exec lines.
  if [ "$mode" = sbx ]; then wl=(--exec-log "$out/worker.log"); else wl=(--worker-log "$out/worker.log"); fi
  python3 -I "$E20_DIR/analysis/phase0_readings.py" readings --calls "$out/calls.jsonl" \
    --samples "$out/samples.jsonl" --arm "$fx/$rootfs/$mode" "${wl[@]}" >"$out/readings.json.tmp"
  mv "$out/readings.json.tmp" "$out/readings.json"
  log "cell $fx/$rootfs/$mode/$cls done: $(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d["sessions"]; print("%d sessions, %d ok" % (len(s), sum(1 for x in s if x["ok"])))' "$out/readings.json")"
}

main() {
  preflight
  mkdir -p "$P0"
  m_init
  m_section "E20 Phase 1"
  if [ ! -f "$P0/corpora-lease/py_short/corpus.jsonl" ]; then
    python3 -I "$HERE/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora-lease" \
      --sessions 11 --idle 55 --prefix e20p1 >/dev/null
    python3 -I "$HERE/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora-sbx" \
      --sessions 11 --idle 1 --prefix e20p1 >/dev/null # the driver needs 3 calls a session (D1a)
  fi
  m_note "E20 Phase 1 results under $P0 (runs under $E15_ROOT/runs-e20)"
  local rootfs mode cls
  for rootfs in blk pmem-dax-pin pmem-nodax pmem-dax; do
    for mode in sbx ship-300; do
      for cls in py_short py_import py_grep py_analyze py_test; do
        run_cell baked "$rootfs" "$mode" "$cls"
      done
    done
  done
  for rootfs in blk pmem-dax-pin; do
    for mode in sbx ship-300; do run_cell orig "$rootfs" "$mode" py_import; done
  done
  log "phase 1 done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
