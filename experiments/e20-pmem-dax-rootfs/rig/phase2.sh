#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/phase2.sh [--only RUNG] -- E20 Phase 2 (SPEC §7, PLAN Task 11) on the metal rig,
# under E20=1, after Phase 1. Six rungs at N = 128 on point pycache-baked (E17's pycache corpus, baked fixture), with
# rung.sh's defaults for the warm-up, window and grace (as E17c's N = 128 rungs), no N=1 baseline (sealed deviation D2):
#
#   1 sbx blk          2 sbx pmem-dax-pin          3 ship-300 blk
#   4 ship-300 pmem-dax-pin   5 ship-300-nd pmem-dax-pin (the idle drop off)   6 ship-300 pmem-dax (unpinned)
#
# Run in a seeded order (E20_PHASE2_SEED, default 20) so slow drift spreads over the arms. Before an unpinned rung the
# rootfs file's clean page cache is dropped; a pinned rung's pin drops it itself. vm_sampler.py samples every VM and
# the host every 5 s for the whole rung. Results: $E15_ROOT/e20/phase2/<rung>/ (samples.jsonl, calls.jsonl,
# params.json, record.json, worker.log, rung.log). A rung whose calls.jsonl is copied is skipped, so a rerun resumes.
# E15_WS_DELTA_MB=8, as E17's N = 128 pycache rungs: the measured per-workspace delta is about 2 MiB, and rung.sh's
# static estimate (370 MiB a workspace, 2048 of them) refuses the rung on the rig's disk.
set -euo pipefail
E15_PROG=phase2.sh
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
P2=$E15_ROOT/e20/phase2
PIN=(sudo -n bash "$HERE/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
ONLY=""
[ "${1:-}" != --only ] || ONLY=${2:?--only needs a rung number}

RUNGS=("1 sbx blk" "2 sbx pmem-dax-pin" "3 ship-300 blk" "4 ship-300 pmem-dax-pin" "5 ship-300-nd pmem-dax-pin"
  "6 ship-300 pmem-dax")
dev_of() { case "$1" in blk) echo blk ;; pmem-nodax) echo pmem ;; pmem-dax | pmem-dax-pin) echo dax ;; esac; }

run_rung() { # NUMBER ARM ROOTFS
  local k=$1 arm=$2 rootfs=$3 out leafdir spid rc=0 run
  [ -z "$ONLY" ] || [ "$ONLY" = "$k" ] || return 0
  out=$P2/$k-$arm-$rootfs
  if [ -f "$out/calls.jsonl" ]; then
    log "skip rung $k ($arm $rootfs): done"
    return 0
  fi
  leafdir=$E15_SNAPDIR/e20-$PIN8-baked-$(dev_of "$rootfs")
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  [ "$rootfs" = pmem-dax-pin ] || "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  sudo -n python3 -I "$HERE/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" --interval 5 \
    --file "rootfs=$leafdir/rootfs" --file "memfile=$leafdir/memfile" --stop "$out/.stop" &
  spid=$!
  log "rung $k: rung.sh $arm 128 pycache-baked, E20_ROOTFS=$rootfs (log $out/rung.log)"
  env E20=1 E20_ROOTFS="$rootfs" E15_TAG="e20p2" E15_WS_DELTA_MB="${E15_WS_DELTA_MB:-8}" bash "$E15_RIG/rung.sh" "$arm" 128 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  run=$E15_ROOT/runs-e20/$rootfs/pycache-baked/$arm/N128-e20p2
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for rung $k; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after rung $k"
  cp "$run/params.json" "$run/worker.log" "$out/"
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
  for l in baked-blk baked-dax; do
    sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$l/manifest.json" || die "no snapshot e20-$PIN8-$l"
  done
  mkdir -p "$P2"
  m_init
  m_section "E20 Phase 2"
  m_note "E20 Phase 2 results under $P2 (runs under $E15_ROOT/runs-e20/<rootfs>/pycache-baked/<arm>/N128-e20p2)"
  local order
  mapfile -t order < <(python3 -c 'import random,sys; r=random.Random(int(sys.argv[1])); x=list(range(6)); r.shuffle(x); print("\n".join(map(str,x)))' "${E20_PHASE2_SEED:-20}")
  printf '%s\n' "${order[@]}" | tr '\n' ' ' | sed 's/^/order (0-based): /' >"$P2/order.txt"
  local i
  for i in "${order[@]}"; do
    # shellcheck disable=SC2086 # the rung's three fields
    run_rung ${RUNGS[$i]}
  done
  log "phase 2 done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
