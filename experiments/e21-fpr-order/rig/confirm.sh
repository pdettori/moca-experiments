#!/usr/bin/env bash
# experiments/e21-fpr-order/rig/confirm.sh [--only RUNG] -- the E21 confirmation run (CONFIRM.md, moca#1314) on the metal
# rig, under E21_CONFIRM=1: Phase 2's lease rungs again, with the order set by the worker (SH_LEASE_FPR_ORDER, through
# E21_WORKER_FPR_ORDER) on the confirmation pin's leaf e20-<pin8>-baked-blk, built with no boot argument:
#
#   1 ship-300 wkernel (the kernel's order, Phase 2 rung 1's control)   2 ship-300 wdef (the worker's default, 4)
#   3 ship-300 w0
#
# N = 128 on point pycache-baked, rung.sh's defaults, E15_WS_DELTA_MB=8, as Phase 2. In a seeded order
# (E21_CONFIRM_SEED, default 1314). Before each rung the leaf's rootfs clean page cache is dropped; E20's vm_sampler.py
# samples every VM and the host every 5 s. Results: $E15_ROOT/e21/confirm/<rung>/, as phase2.sh's, plus banner.txt
# (the worker's start banner, which must print the rung's lease_fpr_order). A rung whose calls.jsonl is copied is
# skipped, so a rerun resumes.
set -euo pipefail
E15_PROG=e21-confirm.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E21_CONFIRM:-}" = 1 ] || {
  printf '%s: E21_CONFIRM=1 is required\n' "$E15_PROG" >&2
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
OUT=$E15_ROOT/e21/confirm
PIN=(sudo -n bash "$E20_RIG/pin-file.sh")
LEAF=e20-${E15_MOCA_PIN:0:8}-baked-blk
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs a rung number}

RUNGS=("1 kernel lease_fpr_order=kernel" "2 def lease_fpr_order=4" "3 0 lease_fpr_order=0")

run_rung() { # NUMBER ORDER(kernel|def|N) BANNER-FIELD
  local k=$1 order=$2 want=$3 out spid rc=0 run fpr=""
  [ "$order" = def ] || fpr=$order
  [ -z "$ONLY" ] || [ "$ONLY" = "$k" ] || return 0
  out=$OUT/$k-ship-300-w$order
  if [ -f "$out/calls.jsonl" ]; then
    log "skip rung $k (w$order): done"
    return 0
  fi
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  "${PIN[@]}" drop "$E15_SNAPDIR/$LEAF/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$E20_RIG/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" --interval 5 \
    --file "rootfs=$E15_SNAPDIR/$LEAF/rootfs" --file "memfile=$E15_SNAPDIR/$LEAF/memfile" --stop "$out/.stop" &
  spid=$!
  log "rung $k: rung.sh ship-300 128 pycache-baked, w$order (log $out/rung.log)"
  env E21_CONFIRM=1 E21_WORKER_FPR_ORDER="$fpr" E20_ROOTFS=blk E15_TAG=e21c E15_WS_DELTA_MB="${E15_WS_DELTA_MB:-8}" \
    bash "$E15_RIG/rung.sh" ship-300 128 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  run=$E15_ROOT/runs-e21c/blk-w$order/pycache-baked/ship-300/N128-e21c
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for rung $k; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after rung $k"
  cp "$run/params.json" "$run/worker.log" "$out/"
  cp "$run/samples.jsonl" "$out/host-samples.jsonl"
  [ ! -f "$run/record.json" ] || cp "$run/record.json" "$out/"
  grep -m1 'microvm-worker: relay=' "$out/worker.log" >"$out/banner.txt" || true
  grep -qw -- "$want" "$out/banner.txt" || die "rung $k: the worker's banner does not print $want (see $out/banner.txt)"
  cp "$run/calls.jsonl" "$out/calls.jsonl.tmp" && mv "$out/calls.jsonl.tmp" "$out/calls.jsonl"
  log "rung $k done: $want; $(python3 -c 'import json,sys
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
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on; E20 and E21 run with swap off"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  sudo -n test -f "$E15_SNAPDIR/$LEAF/manifest.json" || die "no snapshot $LEAF: build it with E20=1 E21_CONFIRM=1 snapshot-e20.sh --fixture baked --dev blk"
  mkdir -p "$OUT"
  m_init
  m_section "E21 confirmation"
  m_note "E21 confirmation results under $OUT (runs under $E15_ROOT/runs-e21c/blk-w<order>/pycache-baked/ship-300/N128-e21c)"
  local order
  mapfile -t order < <(python3 -c 'import random,sys; r=random.Random(int(sys.argv[1])); x=list(range(3)); r.shuffle(x); print("\n".join(map(str,x)))' "${E21_CONFIRM_SEED:-1314}")
  printf '%s\n' "${order[@]}" | tr '\n' ' ' | sed 's/^/order (0-based): /' >"$OUT/order.txt"
  local i
  for i in "${order[@]}"; do
    # shellcheck disable=SC2086 # the rung's three fields
    run_rung ${RUNGS[$i]}
  done
  log "confirmation done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
