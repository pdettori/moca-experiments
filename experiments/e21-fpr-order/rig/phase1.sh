#!/usr/bin/env bash
# experiments/e21-fpr-order/rig/phase1.sh [--only ORDER/MODE/CLASS] -- E21 Phase 1 (SPEC §6, PLAN rig step 4) on the
# metal rig, after Phase 0 and the seal. E20's Phase 1 shape (eleven sessions per cell in one N = 1 rung; session 00
# warms the host cache and is excluded) on E20's harness profile with the E21 switch:
#
#   lease (ship-300): the five classes x {o-def, o4, o0}; idle 55 s after each session's second call
#   per-Exec (sbx):   py_short, py_import, py_grep x {o-def, o0}; a closing py_short 1 s after (E20 D1a)
#
# Results: $E15_ROOT/e21/phase1/baked/o-<order>/<mode>/<class>/ (E20's fixture/rootfs/mode/class layout, so
# E20's analysis/phase1_summary.py reads it). Readings follow each session's own VM(s): --worker-log for lease cells,
# --exec-log for per-Exec cells.
#
# o-def runs E20's leaf e20-<pin8>-baked-blk with E20_FPR_ORDER unset; o4 and o0 set E20_FPR_ORDER. Each cell's rootfs
# file cache is dropped first, and E20's vm_sampler.py samples at 1 Hz. A cell whose readings.json exists is skipped.
set -euo pipefail
E15_PROG=e21-phase1.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || { printf '%s: E20=1 is required (E21 runs on the E20 profile)\n' "$E15_PROG" >&2; exit 1; }
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
for _e20 in "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20"; do [ -d "$_e20/rig" ] && break; done
E20_DIR=$(cd "$_e20" && pwd)
P0=$E15_ROOT/e21/phase1
PIN=(sudo -n bash "$E20_DIR/rig/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs ORDER/MODE/CLASS}

run_cell() { # ORDER(def|0..10) MODE(ship-300|sbx) CLASS
  local order=$1 mode=$2 cls=$3 out leafdir tag window rc=0 spid run fpr="" cdir wl=()
  [ "$order" = def ] || fpr=$order
  [ -z "$ONLY" ] || [ "$ONLY" = "$order/$mode/$cls" ] || return 0
  out=$P0/baked/o-$order/$mode/$cls
  if [ -f "$out/readings.json" ]; then log "skip o-$order/$mode/$cls (done)"; return 0; fi
  if [ "$mode" = sbx ]; then cdir=$P0/corpora-sbx/$cls; else cdir=$P0/corpora-lease/$cls; fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-baked-blk${fpr:+-o$fpr}
  sudo -n test -f "$leafdir/manifest.json" || die "no leaf $leafdir (snapshot-e20.sh --fixture baked --dev blk${fpr:+ --fpr-order $fpr})"
  tag=e21p1-o$order-$cls
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$cdir/corpus-report.json")
  "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$E20_DIR/rig/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leafdir/rootfs" --file "memfile=$leafdir/memfile" --stop "$out/.stop" &
  spid=$!
  log "cell o-$order/$mode/$cls: rung.sh $mode 1 pycache-baked (window $window s, log $out/rung.log)"
  env E20=1 E20_ROOTFS=blk E20_FPR_ORDER="$fpr" E15_CORPUS_OVERRIDE="$cdir/corpus.jsonl" E15_START_ZERO=1 \
    E15_MAX_SESSIONS=11 E15_TAG="$tag" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" "$mode" 1 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  run=$E15_ROOT/runs-e20/blk${fpr:+-o$fpr}/pycache-baked/$mode/N1-$tag
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for o-$order/$mode/$cls; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
  if [ "$mode" = sbx ]; then wl=(--exec-log "$out/worker.log"); else wl=(--worker-log "$out/worker.log"); fi
  python3 -I "$E20_DIR/analysis/phase0_readings.py" readings --calls "$out/calls.jsonl" --samples "$out/samples.jsonl" \
    --arm "baked/o-$order/$mode" "${wl[@]}" >"$out/readings.json.tmp"
  mv "$out/readings.json.tmp" "$out/readings.json"
  log "cell o-$order/$mode/$cls done: $(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d["sessions"]; print("%d sessions, %d ok" % (len(s), sum(1 for x in s if x["ok"])))' "$out/readings.json")"
}

main() {
  e20_require_pin
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  mkdir -p "$P0"
  m_init
  m_section "E21 Phase 1"
  if [ ! -f "$P0/corpora-lease/py_short/corpus.jsonl" ]; then
    python3 -I "$E20_DIR/rig/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora-lease" \
      --sessions 11 --idle 55 --prefix e21p1 >/dev/null
    python3 -I "$E20_DIR/rig/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora-sbx" \
      --classes py_short,py_import,py_grep --sessions 11 --idle 1 --prefix e21p1 >/dev/null
  fi
  m_note "E21 Phase 1 results under $P0 (runs under $E15_ROOT/runs-e20/blk[-o<N>])"
  local order cls
  for order in def 0 4; do
    for cls in py_short py_import py_grep py_analyze py_test; do run_cell "$order" ship-300 "$cls"; done
  done
  for order in def 0; do
    for cls in py_short py_import py_grep; do run_cell "$order" sbx "$cls"; done
  done
  log "phase 1 done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
