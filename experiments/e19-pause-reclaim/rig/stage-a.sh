#!/usr/bin/env bash
# experiments/e19-pause-reclaim/rig/stage-a.sh [--gate|--smoke] [--only ARM/T/CLASS] -- E19 Stage A (SPEC §5.4, PLAN
# rig steps 1, 2 and 4) on the metal rig, under E20=1 with E20_FPR_ORDER=0, after host-setup.sh up.
#
# Every cell is one rung.sh run at N = 1 with SESSIONS sessions of stage_a_corpus.py's five calls (session 00 warms
# the host cache and is excluded), E20's sampler at 1 Hz, and pauser.py beside it for every lease arm:
#
#   arm                    mode      rootfs         T          sessions
#   sbx                    sbx       blk            0 (shape)  11
#   lease, lease-zram      ship-300  blk            0, 5, 35   11
#   lease-dax, -zram-dax   ship-300  pmem-dax-pin   35         11
#   lease-zram-full        ship-300  blk            35         11   (SPEC v0.3.3: full reclaim, reported)
#   lease-pause, -reclaim-noswap  ship-300  blk     35         5
#   x py_short, py_import, py_grep, in a seeded order (order.json, written once)
#
# --gate runs SPEC §8's cells (lease, lease-zram at T = 35 s and sbx, py_import) under $E15_ROOT/e19/gate: they are
# not Stage A samples. It also runs lease-zram-anon (anonymous-only reclaim) as a diagnostic outside the gate verdict. --smoke runs one lease-zram session at T = 35 s under $E15_ROOT/e19/smoke. Results:
# $E15_ROOT/e19/<stage>/<arm>/t<T>/<class>/: samples.jsonl, pauser.jsonl, calls.jsonl, params.json, worker.log,
# rung.log and cycles.json (analysis/stage_a.py). A cell whose cycles.json exists is skipped, so a rerun resumes.
set -euo pipefail
E15_PROG=e19-stage-a.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || { printf '%s: E20=1 is required (E19 runs on the E20 profile)\n' "$E15_PROG" >&2; exit 1; }
export E20_FPR_ORDER=0
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_RIG=$(cd "$(dirname "$_lib")" && pwd)
for _e20 in "$HERE/../../e20-pmem-dax-rootfs" "$HERE/../../e20"; do [ -d "$_e20/rig" ] && break; done
E20_DIR=$(cd "$_e20" && pwd)
E19_DIR=$(cd "$HERE/.." && pwd)
PIN=(sudo -n bash "$E20_DIR/rig/pin-file.sh")
PIN8=${E15_MOCA_PIN:0:8}
STAGE=stage-a
ONLY=""
SEED=${E19_SEED:-19}
while [ $# -gt 0 ]; do
  case "$1" in
  --gate) STAGE=gate ;;
  --smoke) STAGE=smoke ;;
  --only) ONLY=${2:?--only needs ARM/T/CLASS}; shift ;;
  *) die "unknown argument $1" ;;
  esac
  shift
done
OUT=$E15_ROOT/e19/$STAGE
CORPORA=$E15_ROOT/e19/corpora

rootfs_of() { case "$1" in lease-dax | lease-zram-dax) echo pmem-dax-pin ;; *) echo blk ;; esac; }
dev_of() { case "$1" in pmem-dax-pin) echo dax ;; *) echo blk ;; esac; }
mode_of() { if [ "$1" = sbx ]; then echo sbx; else echo ship-300; fi; }
sessions_of() {
  if [ "$STAGE" = smoke ]; then echo 2; return; fi
  case "$1" in lease-pause | lease-reclaim-noswap) echo 5 ;; *) echo 11 ;; esac
}

preflight() {
  e20_require_pin
  local s
  [ "$(swapon --show --noheadings | awk '{print $1}' | tr '\n' ' ')" = "/dev/zram0 " ] ||
    die "zram0 must be the only swap (host-setup.sh up); swapon --show: $(swapon --show --noheadings | tr '\n' ';')"
  for s in /sys/fs/cgroup/e15.slice /sys/fs/cgroup/e15.slice/e15-vms.slice; do
    [ "$(cat $s/memory.swap.max)" = max ] || die "$s memory.swap.max is not max (host-setup.sh up)"
  done
  systemctl is-active --quiet e19-swapguard || die "e19-swapguard is not running (host-setup.sh up)"
  ! "${PIN[@]}" status >/dev/null 2>&1 || die "a pin is running: pin-file.sh stop first"
  for s in baked-blk-o0 baked-dax-o0; do
    sudo -n test -f "$E15_SNAPDIR/e20-$PIN8-$s/manifest.json" || die "no leaf e20-$PIN8-$s (snapshot-e20.sh --fpr-order 0)"
  done
  [ -f "$E15_CORPORA/pycache/corpus.jsonl" ] || die "no pycache corpus at $E15_CORPORA/pycache"
}

corpus() { # T CLASS SESSIONS -> the corpus dir
  local t=$1 cls=$2 n=$3 d=$CORPORA/s$3
  [ -f "$d/t$t/$cls/corpus.jsonl" ] ||
    python3 -I "$HERE/stage_a_corpus.py" "$E15_CORPORA/pycache/corpus.jsonl" "$d" --t "$t" --classes "$cls" \
      --sessions "$n" >/dev/null
  echo "$d/t$t/$cls"
}

run_cell() { # ARM T CLASS
  local arm=$1 t=$2 cls=$3 out rootfs mode n cdir leafdir tag window run rc=0 spid ppid="" foff
  [ -z "$ONLY" ] || [ "$ONLY" = "$arm/$t/$cls" ] || return 0
  out=$OUT/$arm/t$t/$cls
  if [ -f "$out/cycles.json" ]; then log "skip $arm/t$t/$cls (done)"; return 0; fi
  rootfs=$(rootfs_of "$arm"); mode=$(mode_of "$arm"); n=$(sessions_of "$arm")
  cdir=$(corpus "$t" "$cls" "$n")
  leafdir=$E15_SNAPDIR/e20-$PIN8-baked-$(dev_of "$rootfs")-o0
  tag=e19-$STAGE-$arm-t$t-$cls
  rm -rf -- "${out:?}"
  mkdir -p "$out"
  window=$(python3 -c 'import json,math,sys; print(2 * int(math.ceil(json.load(open(sys.argv[1]))["span_ms"] / 1000.0)) + 120)' "$cdir/corpus-report.json")
  foff=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["e19"]["f_offset_ms"])' "$cdir/corpus-report.json")
  [ "$rootfs" = pmem-dax-pin ] || "${PIN[@]}" drop "$leafdir/rootfs" >"$out/drop.json"
  run=$E15_ROOT/runs-e20/$rootfs-o0/pycache-baked/$mode/N1-$tag
  sudo -n python3 -I "$E20_DIR/rig/vm_sampler.py" --vmcg "$E15_VMCG" --out "$out/samples.jsonl" \
    --file "rootfs=$leafdir/rootfs" --zram /sys/block/zram0 --stop "$out/.stop" &
  spid=$!
  if [ "$mode" = ship-300 ]; then
    sudo -n python3 -I "$HERE/pauser.py" --worker-log "$run/worker.log" --arm "$arm" --t "$t" --f-offset-ms "$foff" \
      --jail-base "$E15_JAIL" --vmcg "$E15_VMCG" --out "$out/pauser.jsonl" --stop "$out/.stop" &
    ppid=$!
  fi
  log "cell $STAGE $arm/t$t/$cls: rung.sh $mode 1 pycache-baked ($n sessions, window $window s, log $out/rung.log)"
  env E20=1 E20_ROOTFS="$rootfs" E20_FPR_ORDER=0 E15_CORPUS_OVERRIDE="$cdir/corpus.jsonl" E15_START_ZERO=1 \
    E15_MAX_SESSIONS="$n" E15_TAG="$tag" E15_WARMUP_S=0 E15_WINDOW_S="$window" E15_SPREAD_S=0 \
    bash "$E15_RIG/rung.sh" "$mode" 1 pycache-baked >"$out/rung.log" 2>&1 || rc=$?
  touch "$out/.stop"
  wait "$spid" || true
  [ -z "$ppid" ] || wait "$ppid" || true
  [ "$rc" = 0 ] || die "rung.sh failed (rc $rc) for $arm/t$t/$cls; see $out/rung.log"
  [ -f "$run/calls.jsonl" ] || die "no $run/calls.jsonl after the rung"
  cp "$run/calls.jsonl" "$run/params.json" "$run/worker.log" "$out/"
  python3 -I - "$out/params.json" "$arm" "$t" "$cls" "$cdir/corpus-report.json" "$SEED" <<'PY'
import json, sys
p, arm, t, cls, rep, seed = sys.argv[1:]
d = json.load(open(p))
d["e19"] = {"arm": arm, "t_s": int(t), "class": cls, "corpus": json.load(open(rep))["e19"], "seed": int(seed),
            "fpr_order": 0}
json.dump(d, open(p, "w"), indent=2)
PY
  python3 -I "$E19_DIR/analysis/stage_a.py" cycles --dir "$out" --arm "$arm" --t "$t" >"$out/cycles.json.tmp"
  mv "$out/cycles.json.tmp" "$out/cycles.json"
  log "cell $STAGE $arm/t$t/$cls done: $(python3 -I "$E19_DIR/analysis/stage_a.py" brief "$out/cycles.json")"
}

cells() { # one "ARM T CLASS" per line, for the stage
  local arm t cls
  case "$STAGE" in
  smoke) printf '%s\n' "lease-zram 35 py_import" "lease-zram-anon 35 py_import" ;;
  gate) printf '%s\n' "lease 35 py_import" "lease-zram 35 py_import" "sbx 0 py_import" "lease-zram-anon 35 py_import" ;;
  stage-a)
    for cls in py_short py_import py_grep; do
      for arm in lease lease-zram; do for t in 0 5 35; do echo "$arm $t $cls"; done; done
      for arm in lease-dax lease-zram-dax lease-zram-full lease-pause lease-reclaim-noswap; do echo "$arm 35 $cls"; done
      echo "sbx 0 $cls"
    done
    ;;
  esac
}

main() {
  preflight
  mkdir -p "$OUT"
  m_init
  m_section "E19 $STAGE"
  if [ ! -f "$OUT/order.json" ]; then
    cells | python3 -I -c 'import json,random,sys; c=[l.split() for l in sys.stdin if l.strip()]; random.Random(int(sys.argv[1])).shuffle(c); json.dump({"seed": int(sys.argv[1]), "cells": c}, sys.stdout, indent=1)' "$SEED" >"$OUT/order.json"
  fi
  bash "$HERE/host-setup.sh" status >"$OUT/host-status-$(date -u +%Y%m%dT%H%M%SZ).txt" 2>&1 || true
  m_note "E19 $STAGE results under $OUT (runs under $E15_ROOT/runs-e20/<rootfs>-o0)"
  local arm t cls
  while read -r arm t cls; do
    run_cell "$arm" "$t" "$cls"
  done < <(python3 -I -c 'import json,sys; [print(*c) for c in json.load(open(sys.argv[1]))["cells"]]' "$OUT/order.json")
  log "$STAGE done"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
