#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/measure-pin.test.sh: measure-pin.sh's pin and release with a turbo.sh stub
# (E24_TURBO: its calls in $T/tcalls; TURBO_PIN says how its pin ends), a measure_library.sh stub that writes one good
# raw row, and a ps stub (E24_PS). Nothing waits on a clock.
# Run: bash experiments/e24-density-model/rig/tests/measure-pin.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MP=$HERE/../measure-pin.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/state" "$T/out"
# the turbo.sh stub: status shows turbo on, unpinned; pin as TURBO_PIN says: refuse (exit 1 before recording, as
# turbo.sh does for a kHz out of range), partial (records the old values, then a write fails: exit 1) or ok (records,
# pins); unpin drops the record (exit 0), or exits 1 with none, as turbo.sh does.
cat >"$T/bin/turbo" <<'S'
#!/usr/bin/env bash
echo "$*" >>"$T/tcalls"
rec=$E24_STATE_DIR/e24-pin.prev
case "$1" in
status) printf 'scaling_driver intel_pstate\nno_turbo 0\nscaling_min_freq 800000\nscaling_max_freq 3800000\n' ;;
pin)
  case "$TURBO_PIN" in
  refuse) echo "turbo.sh: $2 kHz outside policy0's range: nothing changed" >&2; exit 1 ;;
  partial) echo "policy0 800000 3800000" >"$rec"; exit 1 ;;
  ok) echo "policy0 800000 3800000" >"$rec" ;;
  esac
  ;;
unpin) [ -f "$rec" ] || { echo "turbo.sh: no recorded pin: nothing changed" >&2; exit 1; }; rm -f "$rec" ;;
esac
S
cat >"$T/ml" <<'S'
#!/usr/bin/env bash
echo '{"exit": 0, "expected_exit": 0}' >"$OUTDIR/library-raw.jsonl"
S
chmod +x "$T/bin/turbo"
export T
run() { env E24_OUT="$T/out" E24_STATE_DIR="$T/state" E24_TURBO="$T/bin/turbo" E24_PS="echo" bash "$MP" "$T/ml"; }
reset() { rm -rf "$T/tcalls" "$T/state/e24-pin.prev" "$T/out/library"; : >"$T/tcalls"; }

reset
out=$(TURBO_PIN=refuse run 2>&1)
check "a pin turbo.sh refuses before recording: exit 1, PIN FAILED, no unpin, no UNPIN FAILED, says nothing was pinned" \
  "$?/$(grep -c '^E24 measure-pin PIN FAILED' <<<"$out")/$(grep -c 'UNPIN FAILED' <<<"$out")/$(grep -c 'NOT PINNED: turbo.sh recorded no pin' <<<"$out")/$(tr '\n' ';' <"$T/tcalls")" \
  "1/1/0/1/status;pin 2700000;"
reset
out=$(TURBO_PIN=partial run 2>&1)
check "a pin that records, then fails part-way: exit 1, unpin runs, UNPINNED, the record dropped" \
  "$?/$(grep -c '^E24 measure-pin PIN FAILED' <<<"$out")/$(grep -c 'UNPINNED' <<<"$out")/$(grep -c 'NOT PINNED' <<<"$out")/$(tr '\n' ';' <"$T/tcalls")/$([ -e "$T/state/e24-pin.prev" ] && echo rec)" \
  "1/1/1/0/status;pin 2700000;unpin;/"
reset
out=$(TURBO_PIN=ok run 2>&1)
check "both libraries measured, pinned then released: exit 0, UNPINNED" \
  "$?/$(grep -c 'pin2700 OK' <<<"$out")/$(grep -c 'UNPINNED' <<<"$out")/$(tr '\n' ';' <"$T/tcalls")" "0/1/1/status;pin 2700000;unpin;"
reset
echo "policy0 800000 3800000" >"$T/state/e24-pin.prev"
out=$(TURBO_PIN=ok run 2>&1)
check "turbo.sh's pin record left from an earlier pin: refused (exit 2) before anything runs, the record kept" \
  "$?/$(grep -c "REFUSED: turbo.sh's pin record .*e24-pin.prev exists" <<<"$out")/$(tr '\n' ';' <"$T/tcalls")/$([ -e "$T/state/e24-pin.prev" ] && echo rec)/$([ -e "$T/out/library" ] && echo ran)" \
  "2/1/status;/rec/"

# the real turbo.sh on a fake /sys (one policy, cpuinfo 800000-3800000 kHz): a pin outside the range is refused before
# its record, so nothing is released and no UNPIN FAILED; one inside it pins, and the way out restores the range
POL=$T/sys/devices/system/cpu/cpufreq/policy0
mkdir -p "$POL" "$T/sys/devices/system/cpu/cpu0/cpufreq" "$T/sys/devices/system/cpu/intel_pstate" "$T/proc"
echo intel_pstate >"$T/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver"
echo 0 >"$T/sys/devices/system/cpu/intel_pstate/no_turbo"
printf 'MemTotal:       395316224 kB\n' >"$T/proc/meminfo"
for f in cpuinfo_min_freq:800000 cpuinfo_max_freq:3800000 scaling_min_freq:800000 scaling_max_freq:3800000; do
  echo "${f#*:}" >"$POL/${f%%:*}"
done
real() {
  env E24_SYS="$T/sys" E24_PROC="$T/proc" E24_MANIFEST="$T/state/manifest.md" E24_OUT="$T/out" E24_STATE_DIR="$T/state" \
    E24_TURBO="bash $HERE/../turbo.sh" E24_PS="echo" "$@" bash "$MP" "$T/ml"
}
reset
out=$(real E24_AP_PIN_KHZ=9000000 2>&1)
check "real turbo.sh, a pin outside the cpuinfo range: exit 1, no UNPIN FAILED, nothing pinned, the range as it was" \
  "$?/$(grep -c 'UNPIN FAILED' <<<"$out")/$(grep -c 'NOT PINNED' <<<"$out")/$(cat "$POL/scaling_min_freq") $(cat "$POL/scaling_max_freq")" \
  "1/0/1/800000 3800000"
reset
out=$(real E24_AP_PIN_KHZ=2700000 2>&1)
check "real turbo.sh, the pin: exit 0, UNPINNED, the range restored, the record dropped" \
  "$?/$(grep -c 'UNPINNED' <<<"$out")/$(cat "$POL/scaling_min_freq") $(cat "$POL/scaling_max_freq")/$([ -e "$T/state/e24-pin.prev" ] && echo rec)" \
  "0/1/800000 3800000/"

if [ "$fails" = 0 ]; then
  echo "measure-pin.test.sh: all checks passed"
else
  echo "measure-pin.test.sh: $fails check(s) FAILED"
  exit 1
fi
