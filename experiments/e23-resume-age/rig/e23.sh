#!/usr/bin/env bash
# experiments/e23-resume-age/rig/e23.sh [--smoke] [--only ARM/CLASS/AGE] -- E23 (SPEC §2, PLAN rig steps 1-3) on the
# metal rig, under E20=1 E22=1 with E20_FPR_ORDER=4, after E19's host-setup.sh up (zram on, the swap guard running).
#
# Cells (SPEC §2.3): shell_read at idle ages 60, 120 and 277 s and py_import at 277 s, each kept and paused, six
# sessions of E22's four-call corpus at N = 1 under ship-300, in a seeded order (order.json, written once). E19's
# pauser runs beside every rung: --arm lease (does nothing) for kept, lease-zram for paused, pausing 35 s after call 1
# and resuming 3 s before F. Results: $E15_ROOT/e23/<stage>/<arm>/<class>/a<age>/ with cycles.json (analysis/resume.py).
# --smoke runs shell_read at 60 s, two sessions, both arms, under $E15_ROOT/e23/smoke (not samples).
set -euo pipefail
E15_PROG=e23.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] && [ "${E22:-}" = 1 ] || { printf '%s: E20=1 E22=1 are required\n' "$E15_PROG" >&2; exit 1; }
export E20_FPR_ORDER=4
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
pick() { local d; for d in "$@"; do [ -d "$d/rig" ] && { (cd "$d" && pwd); return; }; done; die "none of $*"; }
E20_DIR=$(pick "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20")
E19_DIR=$(pick "$HERE/../../e19-pause-reclaim" "$HERE/../../e19")
E22_DIR=$(pick "$HERE/../../e22-restart-cost" "$HERE/../../e22")
E23_DIR=$(cd "$HERE/.." && pwd)
E15_MANIFEST=${E23_MANIFEST:-$HOME/e23-manifest.md}
PIN=(sudo -n bash "$E20_DIR/rig/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
STAGE=cells ONLY="" SEED=${E23_SEED:-23} SESSIONS=6
while [ $# -gt 0 ]; do
  case "$1" in
  --smoke) STAGE=smoke; SESSIONS=2 ;;
  --only) ONLY=${2:?}; shift ;;
  *) die "unknown argument $1" ;;
  esac
  shift
done
OUT=$E15_ROOT/e23/$STAGE
CORP=$E15_ROOT/e23/corpora

point_of() { case "$1" in shell_read | read | write) echo default ;; *) echo pycache-baked ;; esac; }
cap_of() { case "$1" in py_import | py_grep) echo 5 ;; *) echo 2 ;; esac; }
src_corpus() { if [ "$(point_of "$1")" = default ]; then echo "$E15_CORPORA/default/corpus.jsonl"; else echo "$E15_CORPORA/pycache/corpus.jsonl"; fi; }
leaf_of() { if [ "$(point_of "$1")" = default ]; then echo "$E15_SNAPDIR/e20-$PIN8-orig-blk-o4"; else echo "$E15_SNAPDIR/e20-$PIN8-baked-blk-o4"; fi; }

preflight() {
  e20_require_pin
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  local l
  for l in baked-blk-o4 orig-blk-o4; do sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$l/manifest.json" || die "no leaf e20-$PIN8-$l"; done
  [ "$(swapon --show --noheadings | awk '{print $1}' | tr '\n' ' ')" = "/dev/zram0 " ] &&
    [ "$(cat /sys/fs/cgroup/e15.slice/e15-vms.slice/memory.swap.max)" = max ] && systemctl is-active --quiet e19-swapguard ||
    die "E23 needs E19's host-setup.sh up (zram the only swap, the slices open, the swap guard running)"
}

run_cell() { # ARM CLASS AGE
  local arm=$1 cls=$2 age=$3 out cdir point leaf run window rc=0 spid ppid parm
  [ -z "$ONLY" ] || [ "$ONLY" = "$arm/$cls/$age" ] || return 0
  out=$OUT/$arm/$cls/a$age
  if [ -f "$out/cycles.json" ]; then log "skip $arm/$cls/a$age (done)"; return 0; fi
  point=$(point_of "$cls"); leaf=$(leaf_of "$cls")
  cdir=$CORP/s$SESSIONS/a$age/$cls
  # F's offset from call 1's send is cap + idle; idle = AGE - cap puts F at about AGE s after call 1 ends.
  [ -f "$cdir/corpus.jsonl" ] || python3 -I "$E22_DIR/rig/restart_corpus.py" "$(src_corpus "$cls")" "$CORP/s$SESSIONS/a$age" \
    --classes "$cls" --idle "$((age - $(cap_of "$cls")))" --sessions "$SESSIONS" --prefix "e23-a$age" >/dev/null
  if [ "$arm" = paused ]; then parm=lease-zram; else parm=lease; fi
  rm -rf -- "${out:?}"; mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$cdir/corpus-report.json")
  "${PIN[@]}" drop "$leaf/rootfs" >"$out/drop.json"
  run=$E15_ROOT/runs-e20/blk-o4/$point/ship-300/N1-e23-$STAGE-$arm-$cls-a$age
  sudo -n python3 -I "$E20_DIR/rig/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leaf/rootfs" --zram /sys/block/zram0 --stop "$out/.stop" &
  spid=$!
  sudo -n python3 -I "$E19_DIR/rig/pauser.py" --worker-log "$run/worker.log" --arm "$parm" --t 35 \
    --f-offset-ms "$((age * 1000))" --jail-base "$E15_JAIL" --vmcg "$E15_VMCG" --out "$out/pauser.jsonl" --stop "$out/.stop" &
  ppid=$!
  log "cell $STAGE $arm/$cls/a$age: rung.sh ship-300 1 $point ($SESSIONS sessions, window $window s)"
  env E20=1 E22=1 E20_ROOTFS=blk E20_FPR_ORDER=4 E15_CORPUS_OVERRIDE="$cdir/corpus.jsonl" E15_START_ZERO=1 \
    E15_MAX_SESSIONS="$SESSIONS" E15_TAG="e23-$STAGE-$arm-$cls-a$age" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" ship-300 1 "$point" >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  wait "$ppid" || true
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for $arm/$cls/a$age; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
  python3 -I "$E23_DIR/analysis/resume.py" cycles --dir "$out" --arm "$arm" >"$out/cycles.json.tmp"
  mv "$out/cycles.json.tmp" "$out/cycles.json"
  log "cell $STAGE $arm/$cls/a$age done: $(python3 -c 'import json,sys; sys.path.insert(0,sys.argv[2]); import resume; s=resume.cell_summary(json.load(open(sys.argv[1]))); print("%d/%d good, faults %s, F_total median %s ms, idle %s s" % (s["good"], s["cycles"], s["faults"] or "none", s["F_total_ms"]["median"], s["idle_s"]["median"]))' "$out/cycles.json" "$E23_DIR/analysis")"
}

cells() {
  if [ "$STAGE" = smoke ]; then printf '%s\n' "kept shell_read 60" "paused shell_read 60"; return; fi
  local a g
  for a in kept paused; do
    for g in 60 120 277; do echo "$a shell_read $g"; done
    echo "$a py_import 277"
  done
}

main() {
  preflight
  mkdir -p "$OUT"
  m_init
  m_section "E23 $STAGE"
  [ -f "$OUT/order.json" ] || cells | python3 -I -c 'import json,random,sys; c=[l.split() for l in sys.stdin if l.strip()]; random.Random(int(sys.argv[1])).shuffle(c); json.dump({"seed": int(sys.argv[1]), "cells": c}, sys.stdout, indent=1)' "$SEED" >"$OUT/order.json"
  local arm cls age
  while read -r arm cls age; do run_cell "$arm" "$cls" "$age"; done < <(python3 -I -c 'import json,sys; [print(*c) for c in json.load(open(sys.argv[1]))["cells"]]' "$OUT/order.json")
  python3 -I "$E23_DIR/analysis/resume.py" summary "$OUT" >"$OUT/summary.json"
  log "$STAGE done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
