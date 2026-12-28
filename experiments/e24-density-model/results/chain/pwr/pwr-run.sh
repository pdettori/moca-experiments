#!/usr/bin/env bash
# E24 power test (information only, user OK 2026-12-27): why cell C's busy clock falls to cell A's failing level at half
# the load. Two rungs on the capped host, each with turbostat's summary (busy MHz, package and RAM watts, C-states,
# IRQs, throttling) sampled every 5 s beside the stock sampler:
#   1. C-like: e24-sbx N=1024 at lowduty (warm-up 3600 s, K x2, as cell C; sbx failed it on seeds 1 and 2)
#   2. A-like: e24-resident N=256 at default (warm-up 1200 s, as cell B; resident failed it on seed 1)
# Tag pwr: its own rung directories (N1024-pwr, N256-pwr), no chain row, no verdict counted.
set -u
SRC=/srv/e15/src
OUT=/srv/e15/e24/pwr
mkdir -p "$OUT"
export E24=1 E15_HOST_PROFILE=fresh-metal
COLS=Time_Of_Day_Seconds,Busy%,Bzy_MHz,Avg_MHz,PkgWatt,RAMWatt,IRQ,C1,C6,CPU%c1,CPU%c6,Pkg%pc2,Pkg%pc6,PKG_%,CoreThr,UncMHz,PkgTmp
run() { # run NAME ARM N POINT WARMUP [KMULT]
  local name=$1 arm=$2 n=$3 point=$4 wu=$5 km=${6:-}
  echo "$(date -u +%FT%TZ) $name START ($arm N=$n $point warm-up $wu)" >>"$OUT/pwr.log"
  sudo -n turbostat --quiet --Summary --interval 5 --show "$COLS" --out "$OUT/$name.turbostat.tsv" &
  local ts=$!
  local envs=(E15_TAG=pwr E15_SEED=1 E15_WARMUP_S="$wu" E15_WS_DELTA_MB=2)
  [ -z "$km" ] || envs+=(E15_K_MULT="$km")
  env "${envs[@]}" bash "$SRC/e15/rig/rung.sh" "$arm" "$n" "$point" >"$OUT/$name.rung.log" 2>&1
  local rc=$?
  sudo -n kill -INT "$ts" 2>/dev/null; wait "$ts" 2>/dev/null
  echo "$(date -u +%FT%TZ) $name END rc=$rc" >>"$OUT/pwr.log"
}
echo "- $(date -u +%FT%TZ) e24: power test (information, user OK 2026-12-27): rungs e24-sbx N=1024 lowduty and e24-resident N=256 default, tag pwr, turbostat summary every 5 s to $OUT | UNDO: n/a (rung dirs N1024-pwr, N256-pwr and $OUT kept as data)" >>~/e24-manifest.md
run C-sbx-1024 e24-sbx 1024 lowduty 3600 2
run A-resident-256 e24-resident 256 default 1200
echo "$(date -u +%FT%TZ) ALL DONE" >>"$OUT/pwr.log"
