#!/usr/bin/env bash
# rung-k.sh: E15's unseeded rule around rung-grace.sh. A fake rung (E26_RUNG_GRACE) writes record.json with the
# unseeded_sessions it is told for each call. No sleeps.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RK=$HERE/../rung-k.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(cd -P "$(mktemp -d)" && pwd)
trap 'rm -rf "$T"' EXIT
export T RUNS=$T/runs # the fake rung reads both
# the fake rung: N<n>-<E15_TAG> under $RUNS/$3/$1, unseeded from the list in $T/u (one per call), K logged
cat >"$T/rung" <<'EOF'
#!/usr/bin/env bash
d=$RUNS/$3/$1/N$2${E15_TAG:+-$E15_TAG}; mkdir -p "$d"
u=$(head -1 "$T/u"); sed -i.bak 1d "$T/u"
printf '{"unseeded_sessions": %s}\n' "$u" >"$d/record.json"
echo "rung $* tag=${E15_TAG:-} k=${E15_K_MULT:-1}" >>"$T/calls"
EOF
run() { # unseeded-list...
  rm -rf "$T/runs" "$T/calls" && mkdir -p "$T/runs"
  printf '%s\n' "$@" >"$T/u"
  E26_RUNG_GRACE="bash $T/rung" E26_RUNS="$RUNS" E15_TAG=ta-s9 bash "$RK" e24-sbx 192 default 2>"$T/err"
}
R=$T/runs/default/e24-sbx
run 0
check "seeded: one call, no re-run, the dir is the rung's own" \
  "$?/$(wc -l <"$T/calls" | tr -d ' ')/$([ -L "$R/N192-ta-s9" ] && echo link || echo dir)" "0/1/dir"
run 2 0
check "unseeded: re-run once with K doubled into -k2, which counts (a symlink); the first kept as -unseeded" \
  "$?/$(tr '\n' '|' <"$T/calls")/$(readlink "$R/N192-ta-s9")/$([ -f "$R/N192-ta-s9-unseeded/record.json" ] && echo kept)" \
  "0/rung e24-sbx 192 default tag=ta-s9 k=1|rung e24-sbx 192 default tag=ta-s9-k2 k=2|/N192-ta-s9-k2/kept"
check "unseeded: k-rerun.json names both and the K" \
  "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["first_unseeded_sessions"], d["k_mult"], d["rerun_dir"].endswith("N192-ta-s9-k2"))' "$R/N192-ta-s9-k2/k-rerun.json")" "2 2 True"
run 2 1
check "still unseeded with K doubled: a rig error (exit 1), no symlink" \
  "$?/$([ -e "$R/N192-ta-s9" ] && echo exists || echo none)/$(grep -c 'still has 1 unseeded' "$T/err")" "1/none/1"
E15_K_MULT=2 run 3 0 >/dev/null 2>&1
check "K already doubled (a repeat's K x2): the re-run doubles it again" "$(tail -1 "$T/calls")" "rung e24-sbx 192 default tag=ta-s9-k2 k=4"
if [ "$fails" = 0 ]; then echo "rung-k.test.sh: all passed"; else echo "rung-k.test.sh: $fails FAILED"; exit 1; fi
