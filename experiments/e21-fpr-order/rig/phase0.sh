#!/usr/bin/env bash
# experiments/e21-fpr-order/rig/phase0.sh [--only ORDER/CLASS] -- E21 Phase 0 (SPEC §6, PLAN rig step 2) on the metal
# rig, after the bring-up (the e20-<pin8>-baked-blk-o4 and -o0 leaves exist). E20's Phase 0 procedure
# (experiments/e20-pmem-dax-rootfs/rig/phase0.sh) on E20's harness profile with the E21 switch:
#
#   baked x blk x ship-300 x {py_import, py_grep, py_analyze} x {o-def, o4, o0}
#
# o-def runs E20's leaf e20-<pin8>-baked-blk with E20_FPR_ORDER unset; o4 and o0 set E20_FPR_ORDER. Each cell is one
# rung.sh run at N = 1 with phase0_corpus.py's single session for the class (class, class, 75 s idle, py_short), the
# rootfs file's cache dropped first, and E20's vm_sampler.py at 1 Hz. Lease readings follow the session's own VM by the
# worker's lease start lines. Results: $E15_ROOT/e21/phase0/<order>/<class>/. gate.json is SPEC §6's gate: py_import,
# +45 s, own memory, o-def against o0 (at least 32 MiB and 10% less). A cell whose readings.json exists is skipped.
set -euo pipefail
E15_PROG=e21-phase0.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || { printf '%s: E20=1 is required (E21 runs on the E20 profile)\n' "$E15_PROG" >&2; exit 1; }
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
for _e20 in "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20"; do [ -d "$_e20/rig" ] && break; done
E20_DIR=$(cd "$_e20" && pwd)
P0=$E15_ROOT/e21/phase0
PIN=(sudo -n bash "$E20_DIR/rig/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs ORDER/CLASS}

run_cell() { # ORDER(def|0..10) CLASS
  local order=$1 cls=$2 out leafdir tag window rc=0 spid run fpr=""
  [ "$order" = def ] || fpr=$order
  [ -z "$ONLY" ] || [ "$ONLY" = "$order/$cls" ] || return 0
  out=$P0/o-$order/$cls
  if [ -f "$out/readings.json" ]; then log "skip o-$order/$cls (done)"; return 0; fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-baked-blk${fpr:+-o$fpr}
  sudo -n test -f "$leafdir/manifest.json" || die "no leaf $leafdir (snapshot-e20.sh --fixture baked --dev blk${fpr:+ --fpr-order $fpr})"
  tag=e21p0-o$order-$cls
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$P0/corpora/$cls/corpus-report.json")
  "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$E20_DIR/rig/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leafdir/rootfs" --file "memfile=$leafdir/memfile" --stop "$out/.stop" &
  spid=$!
  log "cell o-$order/$cls: rung.sh ship-300 1 pycache-baked (window $window s, log $out/rung.log)"
  env E20=1 E20_ROOTFS=blk E20_FPR_ORDER="$fpr" E15_CORPUS_OVERRIDE="$P0/corpora/$cls/corpus.jsonl" E15_START_ZERO=1 \
    E15_MAX_SESSIONS=1 E15_TAG="$tag" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" ship-300 1 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  run=$E15_ROOT/runs-e20/blk${fpr:+-o$fpr}/pycache-baked/ship-300/N1-$tag
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for o-$order/$cls; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
  python3 -I "$E20_DIR/analysis/phase0_readings.py" readings --calls "$out/calls.jsonl" --samples "$out/samples.jsonl" \
    --arm "o-$order/ship-300" --worker-log "$out/worker.log" >"$out/readings.json.tmp"
  mv "$out/readings.json.tmp" "$out/readings.json"
  log "cell o-$order/$cls done: $(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("; ".join("ok=%s first %.0f ms second %.0f ms" % (s["ok"], s["first_ms"], s["second_ms"]) for s in d["sessions"]))' "$out/readings.json")"
}

main() {
  e20_require_pin
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  mkdir -p "$P0"
  m_init
  m_section "E21 Phase 0"
  if [ ! -f "$P0/corpora/py_import/corpus.jsonl" ]; then
    python3 -I "$E20_DIR/rig/phase0_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$P0/corpora" \
      --classes py_import,py_grep,py_analyze --prefix e21p0 >/dev/null
  fi
  m_note "E21 Phase 0 results under $P0 (runs under $E15_ROOT/runs-e20/blk[-o<N>])"
  local order cls
  # The gate's two cells first.
  run_cell def py_import
  run_cell 0 py_import
  for order in def 4 0; do
    for cls in py_import py_grep py_analyze; do run_cell "$order" "$cls"; done
  done
  if [ -z "$ONLY" ]; then
    python3 -I "$E20_DIR/analysis/phase0_readings.py" gate --blk "$P0/o-def/py_import/readings.json" \
      --dax "$P0/o-0/py_import/readings.json" --reading plus45 >"$P0/gate.json"
    log "gate: $(tr -d '\n ' <"$P0/gate.json")"
  fi
  log "phase 0 done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
