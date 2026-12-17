#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/chain.test.sh: chain.sh's stage dispatch, profiles, binary checks and
# idempotence, with stub commands and a stub sha256sum. Run: bash experiments/e24-density-model/rig/tests/chain.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHAIN=$HERE/../chain.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/out" "$T/path"
cat >"$T/path/sha256sum" <<'S'
#!/usr/bin/env bash
case "$(basename "$1")" in
microvm-worker) echo "904f7322a6e1b96d0000  $1" ;;
microvm-worker-resident) echo "47a3a7f07e231e1c0000  $1" ;;
e15-driver) echo "4971f732ec0376860000  $1" ;;
microvm-worker-e17b) echo "${BAD_WORKER:-83b00169c41d060b}0000  $1" ;;
e15-driver-e17b) echo "af058bb0f47107690000  $1" ;;
esac
S
cat >"$T/stub" <<'S'
#!/usr/bin/env bash
echo "$(basename "$0") $* E17B=${E17B:-unset} E24=$E24 TAG=${E15_TAG:-}" >>"$STUB_CALLS"
S
chmod +x "$T/path/sha256sum" "$T/stub"
cp "$T/stub" "$T/rung"
cp "$T/stub" "$T/baseline"
for b in microvm-worker microvm-worker-resident e15-driver microvm-worker-e17b e15-driver-e17b; do : >"$T/bin/$b"; done
: >"$T/calls"
run() { env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" E24_BIN="$T/bin" E24_OUT="$T/out" E24_RUNG="$T/rung" E24_BASELINE="$T/baseline" bash "$CHAIN" "$@"; }

out=$(run smoke)
check "smoke: four arms, each under its profile" "$(tr '\n' ';' <"$T/calls")" \
  "rung sbx 8 default E17B=unset E24=1 TAG=e24smoke;rung resident-inf 8 default E17B=unset E24=1 TAG=e24smoke;rung resident-300 8 default E17B=unset E24=1 TAG=e24smoke;rung ship-300 8 default E17B=1 E24=1 TAG=e24smoke;"
check "smoke: one OK line per arm" "$(grep -c '^E24 smoke .* OK ' <<<"$out")" "4"
: >"$T/calls"
out=$(run smoke)
check "smoke again: every arm skipped, nothing run" "$(grep -c SKIP <<<"$out")/$(wc -l <"$T/calls" | tr -d ' ')" "4/0"
out=$(run cal sbx ship-300)
check "cal: baseline.sh long ARM under each arm's profile" "$(tr '\n' ';' <"$T/calls")" \
  "baseline long sbx E17B=unset E24=1 TAG=;baseline long ship-300 E17B=1 E24=1 TAG=;"
: >"$T/calls"
rm -f "$T/out"/cal-*.done
out=$(BAD_WORKER=94fab348526fa4d4 run cal ship-300)
check "cal: a wrong lease worker is refused and nothing runs" "$?/$(grep -c 'REFUSED microvm-worker-e17b' <<<"$out")/$(wc -l <"$T/calls" | tr -d ' ')" "1/1/0"
out=$(run ladder)
check "ladder before the seal: refused" "$?/$(grep -c REFUSED <<<"$out")" "2/1"
out=$(run cal bogus)
check "unknown arm: refused" "$?/$(grep -c 'REFUSED unknown arm' <<<"$out")" "1/1"
if [ "$fails" = 0 ]; then
  echo "chain.test.sh: all checks passed"
else
  echo "chain.test.sh: $fails check(s) FAILED"
  exit 1
fi
