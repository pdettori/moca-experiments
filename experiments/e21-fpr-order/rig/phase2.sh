#!/usr/bin/env bash
# experiments/e21-fpr-order/rig/phase2.sh [--only RUNG] -- E21 Phase 2 (SPEC §6, PLAN rig step 5) on the metal rig,
# under E20=1, after Phase 1. Five rungs at N = 128 on point pycache-baked (E17's pycache corpus, baked fixture, blk),
# rung.sh's defaults for the warm-up, window and grace, no N=1 baseline (E20 D2), E15_WS_DELTA_MB=8 (as E20):
#
#   1 ship-300 o-def   2 ship-300 o4   3 ship-300 o0   4 sbx o-def   5 sbx o0
#
# In a seeded order (E21_PHASE2_SEED, default 21). Before each rung the rootfs file's clean page cache is dropped.
# E20's vm_sampler.py samples every VM and the host every 5 s. Results: $E15_ROOT/e21/phase2/<rung>/ (samples.jsonl,
# calls.jsonl, params.json, record.json, worker.log, rung.log, and host-samples.jsonl: the rung's own E15 sampler,
# which carries host_cpu_busy_pct). A rung whose calls.jsonl is copied is skipped, so a rerun resumes.
set -euo pipefail
E15_PROG=e21-phase2.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || {
  printf '%s: E20=1 is required\n' "$E15_PROG" >&2
  exit 1
}
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do
  [ -f "$_lib" ] && break
done
for _e20 in "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20"; do [ -d "$_e20/rig" ] && break; done
E20_RIG=$(cd "$_e20/rig" && pwd)
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
P2=$E15_ROOT/e21/phase2
PIN=(sudo -n bash "$E20_RIG/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs a rung number}

RUNGS=("1 ship-300 def" "2 ship-300 4" "3 ship-300 0" "4 sbx def" "5 sbx 0")

run_rung() { # NUMBER ARM ORDER(def|N)
  local k=$1 arm=$2 order=$3 out leafdir spid rc=0 run fpr=""
  [ "$order" = def ] || fpr=$order
  [ -z "$ONLY" ] || [ "$ONLY" = "$k" ] || return 0
  out=$P2/$k-$arm-o$order
  if [ -f "$out/calls.jsonl" ]; then
    log "skip rung $k ($arm o-$order): done"
    return 0
  fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-baked-blk${fpr:+-o$fpr}
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$E20_RIG/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" --interval 5 \
    --file "rootfs=$leafdir/rootfs" --file "memfile=$leafdir/memfile" --stop "$out/.stop" &
  spid=$!
  log "rung $k: rung.sh $arm 128 pycache-baked, o-$order (log $out/rung.log)"
  env E20=1 E20_ROOTFS=blk E20_FPR_ORDER="$fpr" E15_TAG="e21p2" E15_WS_DELTA_MB="${E15_WS_DELTA_MB:-8}" bash "$E15_RIG/rung.sh" "$arm" 128 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  run=$E15_ROOT/runs-e20/blk${fpr:+-o$fpr}/pycache-baked/$arm/N128-e21p2
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for rung $k; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after rung $k"
  cp "$run/params.json" "$run/worker.log" "$out/"
  cp "$run/samples.jsonl" "$out/host-samples.jsonl"
  [ ! -f "$run/record.json" ] || cp "$run/record.json" "$out/"
  cp "$run/calls.jsonl" "$out/calls.jsonl.tmp" && mv "$out/calls.jsonl.tmp" "$out/calls.jsonl"
  log "rung $k done: $(python3 -c 'import json,sys
n = ok = 0
for line in open(sys.argv[1]):
    r = json.loads(line)
    if "call" in r and r.get("in_window"):
        n += 1
        ok += r.get("status") == "ok"
print("%d in-window calls, %d ok" % (n, ok))' "$out/calls.jsonl")"
}

main() {
  e20_require_pin
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on; E20 runs with swap off"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  local l
  for l in baked-blk baked-blk-o4 baked-blk-o0; do
    sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$l/manifest.json" || die "no snapshot e20-$PIN8-$l"
  done
  mkdir -p "$P2"
  m_init
  m_section "E21 Phase 2"
  m_note "E21 Phase 2 results under $P2 (runs under $E15_ROOT/runs-e20/blk[-o<N>]/pycache-baked/<arm>/N128-e21p2)"
  local order
  mapfile -t order < <(python3 -c 'import random,sys; r=random.Random(int(sys.argv[1])); x=list(range(5)); r.shuffle(x); print("\n".join(map(str,x)))' "${E21_PHASE2_SEED:-21}")
  printf '%s\n' "${order[@]}" | tr '\n' ' ' | sed 's/^/order (0-based): /' >"$P2/order.txt"
  local i
  for i in "${order[@]}"; do
    # shellcheck disable=SC2086 # the rung's three fields
    run_rung ${RUNGS[$i]}
  done
  log "phase 2 done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
