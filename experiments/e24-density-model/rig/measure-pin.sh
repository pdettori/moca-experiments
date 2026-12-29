#!/usr/bin/env bash
# experiments/e24-density-model/rig/measure-pin.sh ML -- the command library re-measured at A′'s pinned clock (SPEC §6,
# revision 2026-12-22b, user decision): E15's measure_library.sh (ML, its staged copy) run twice on the full host,
#   1. at shipped clocks, a control: its run_ms must reproduce E15's metal library (results/metal/library.json), so the
#      tool is shown to measure the same thing on today's stack;
#   2. with every cpufreq policy pinned at E24_AP_PIN_KHZ (default 2700000, turbo.sh pin), released on every exit.
# Both runs use E15's own stack (no E24/E17B: measure_library.sh's resident-inf worker is E15's build), as the metal
# library was measured, so the control is like for like and the pinned/shipped ratio is the clock alone.
# Raw rows: /srv/e15/e24/library/{shipped,pin2700}/library-raw.jsonl. The pinned library is built from (2) on the laptop
# with E15's build_library.py and committed.
#
# Run by the controller only, detached:
#   cd /srv/e15 && setsid -f bash -c 'exec bash /srv/e15/src/e24/rig/measure-pin.sh /srv/e15/e24/tools/measure_library.sh \
#     >>/srv/e15/e24/measure-pin.out 2>&1' </dev/null
# Refuses (exit 2) with a HALT, a chain or rung running, a clock already pinned or turbo off, or turbo.sh's pin record
# left from an earlier pin. Exit 1 on a failed step. Test hooks: E24_OUT, E24_STATE_DIR (turbo.sh's), E24_TURBO, E24_PS.
set -uo pipefail
ML=${1:?usage: measure-pin.sh MEASURE_LIBRARY_SH}
OUT=${E24_OUT:-/srv/e15/e24}
PIN=${E24_AP_PIN_KHZ:-2700000}
TURBO=${E24_TURBO:-bash /srv/e15/src/e24/rig/turbo.sh}
PS=${E24_PS:-ps -eo cmd}
# turbo.sh's record of the values before its pin (its PSTATE, the same default), written before its first change
PIN_STATE=${E24_STATE_DIR:-$(dirname "${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}")}/e24-pin.prev
# fresh-metal: grpcurl and the toolchain are bootstrap.sh's, in /srv/e15/bin (rung.sh puts it on PATH the same way).
PATH=/srv/e15/bin:$PATH
# rows_ok DIR: every raw row measured (no transport error, no bad row, the expected exit), else a FAILED line.
rows_ok() {
  python3 -c 'import json,sys
rows=[json.loads(l) for l in open(sys.argv[1])]
bad=[r for r in rows if "bad" in r or r.get("transport_error") or r.get("exit")!=r.get("expected_exit")]
print(len(rows), len(bad)); sys.exit(1 if bad or not rows else 0)' "$1/library-raw.jsonl"
}
say() { echo "E24 measure-pin $* $(date -u +%Y-%m-%dT%H:%M:%SZ)"; }
[ ! -e "$OUT/HALT" ] || { say "REFUSED: $OUT/HALT exists"; exit 2; }
# shellcheck disable=SC2009 # pgrep -f would match this script's own caller's bash -c (memory: remote pgrep self-match)
if $PS | grep -E '[c]hain.sh|[r]ung.sh|[i]nfo.sh' | grep -vq 'bash -c'; then
  say "REFUSED: a chain, rung or info run is running"
  exit 2
fi
st=$($TURBO status)
case "$st" in *"no_turbo 1"*) say "REFUSED: turbo is off"; exit 2 ;; esac
[ "$(awk '$1 == "scaling_min_freq" { print $2 }' <<<"$st")" != "$(awk '$1 == "scaling_max_freq" { print $2 }' <<<"$st")" ] ||
  { say "REFUSED: the clock is already pinned"; exit 2; }
[ ! -e "$PIN_STATE" ] ||
  { say "REFUSED: turbo.sh's pin record $PIN_STATE exists (a pin not released): turbo.sh unpin first"; exit 2; }
# PINNED=1 is armed before turbo.sh pin, so a pin that fails part-way, or a signal during it, still releases what it
# changed. Without turbo.sh's record the pin changed nothing (it refused first): nothing to release.
PINNED=0
on_exit() {
  [ "$PINNED" = 1 ] || return 0
  if [ ! -e "$PIN_STATE" ]; then
    say "NOT PINNED: turbo.sh recorded no pin ($PIN_STATE), the clock was not changed; nothing to release"
  elif $TURBO unpin; then
    say "UNPINNED"
  else
    say "UNPIN FAILED: restore by hand"
  fi
}
trap on_exit EXIT
trap 'exit 1' INT TERM
say "START ML sha256 $(sha256sum "$ML" | cut -c1-16)"
mkdir -p "$OUT/library/shipped" "$OUT/library/pin2700"
E15_HOST_PROFILE=fresh-metal OUTDIR=$OUT/library/shipped bash "$ML" || { say "shipped FAILED"; exit 1; }
n=$(rows_ok "$OUT/library/shipped") || { say "shipped FAILED: rows, bad = $n"; exit 1; }
say "shipped OK (rows, bad = $n)"
PINNED=1
$TURBO pin "$PIN" || { say "PIN FAILED"; exit 1; }
say "PIN $PIN"
E15_HOST_PROFILE=fresh-metal OUTDIR=$OUT/library/pin2700 bash "$ML" || { say "pin2700 FAILED"; exit 1; }
n=$(rows_ok "$OUT/library/pin2700") || { say "pin2700 FAILED: rows, bad = $n"; exit 1; }
say "pin2700 OK (rows, bad = $n)"
