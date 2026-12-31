#!/usr/bin/env bash
# experiments/e26-clock-cells/extract/test_midduty.sh -- tests for midduty.sh (D's corpus, SPEC §6.6) on small
# fixture corpora: the (3%, 5%] band, its widening to (2.5%, 6%] below 300 sessions, band.json and the sha256 file,
# the rig layout (/srv/e15/src/{e15,e16,e26}), and the refusals. Run: bash test_midduty.sh
set -uo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
EXP=$(cd "$HERE/../.." && pwd)
MD=$HERE/midduty.sh
TMP=$(mktemp -d "${TMPDIR:-/tmp}/e26-midduty-test.XXXXXX")
TMP=$(cd "$TMP" && pwd -P)
trap 'rm -rf "$TMP"' EXIT
fails=0
check() { # NAME GOT WANT
  if [ "$2" = "$3" ]; then
    echo "ok   $1"
  else
    echo "FAIL $1"
    echo "     got:  $2"
    echo "     want: $3"
    fails=$((fails + 1))
  fi
}

# fixture DIR SPEC...: DIR/corpus.jsonl from "COUNTxBUSY_PER_100000" items (each session: one call of BUSY ms at 0 and
# one of 0 ms at 100000, so its duty is BUSY/100000), and DIR/corpus-report.json (H_s, exclude) beside it.
fixture() {
  local d=$1
  shift
  mkdir -p "$d"
  python3 - "$d" "$@" <<'PY'
import json, sys
d, specs = sys.argv[1], sys.argv[2:]
n = 0
with open(d + "/corpus.jsonl", "w") as f:
    for spec in specs:
        count, busy = (int(x) for x in spec.split("x"))
        for _ in range(count):
            calls = [{"i": 0, "class": "shell_read", "offset_ms": 0, "dur_ms": busy, "work_ms": busy, "gap_ms": 0},
                     {"i": 1, "class": "shell_read", "offset_ms": 100000, "dur_ms": 0, "work_ms": 0, "gap_ms": 0}]
            f.write(json.dumps({"session": "s%d" % n, "user": "u%d" % (n % 7), "provider": "claude", "calls": calls},
                               separators=(",", ":")) + "\n")
            n += 1
with open(d + "/corpus-report.json", "w") as f:
    json.dump({"H_s": 1800, "exclude": None}, f)
PY
}
bj() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2" 2>&1; }
sha() { python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }

# 1. 300 sessions in (3%, 5%]: the band as specified, not widened. 5% is in, 3% is not (duty_band.py's (min, max]).
fixture "$TMP/a/src" 299x4000 1x5000 5x3000 7x2800 4x5500 9x1000
bash "$MD" --in "$TMP/a/src/corpus.jsonl" --out "$TMP/a/out" >"$TMP/a.out" 2>&1
check "midduty: 300 sessions in (3%, 5%]: exit 0, not widened, band.json's band, sessions, min_sessions" \
  "$?/$(bj "$TMP/a/out/band.json" '[d["band"], d["widened"], d["sessions"], d["min_sessions"]]')" \
  "0/[[0.03, 0.05], False, 300, 300]"
check "midduty: band.json's duty is the replayed duty of the kept sessions (percent)" \
  "$(bj "$TMP/a/out/band.json" 'round(d["duty_pct"], 6)')" "$(python3 -c 'print(round(100 * (299 * 4000 + 5000) / (300 * 100000), 6))')"
check "midduty: the corpus holds only the band's sessions; corpus-report.json is duty_band.py's" \
  "$(grep -c . "$TMP/a/out/corpus.jsonl")/$(bj "$TMP/a/out/corpus-report.json" '[d["duty_min"], d["duty_max"], d["sessions"], d["H_s"]]')" \
  "300/[0.03, 0.05, 300, 1800]"
check "midduty: corpus.jsonl.sha256 is the corpus's sha256, as in corpus-report.json and band.json" \
  "$(sha "$TMP/a/out/corpus.jsonl")  corpus.jsonl/$(bj "$TMP/a/out/corpus-report.json" 'd["corpus_sha256"]')  corpus.jsonl/$(bj "$TMP/a/out/band.json" 'd["corpus_sha256"]')  corpus.jsonl" \
  "$(cat "$TMP/a/out/corpus.jsonl.sha256")/$(cat "$TMP/a/out/corpus.jsonl.sha256")/$(cat "$TMP/a/out/corpus.jsonl.sha256")"
check "midduty: band.json records the source's sha256 and the first band's count" \
  "$(bj "$TMP/a/out/band.json" '[d["source_sha256"] == "'"$(sha "$TMP/a/src/corpus.jsonl")"'", d["first_band"]]')" \
  "[True, {'band': [0.03, 0.05], 'sessions': 300}]"
check "midduty: it says the band and that it was not widened" \
  "$(grep -c '^midduty.sh: 300 sessions in (3%, 5%\], duty 4.003%, not widened$' "$TMP/a.out")" "1"
check "midduty: no temporary directory left beside the output" "$(find "$TMP/a" -maxdepth 1 -name 'out.tmp*' | wc -l | tr -d ' ')" "0"

# 2. fewer than 300 in (3%, 5%]: widens below 300 sessions to (2.5%, 6%] and says so.
fixture "$TMP/b/src" 10x4000 5x5500 3x2800 2x2500 4x1000 2x6500
bash "$MD" --in "$TMP/b/src/corpus.jsonl" --out "$TMP/b/out" >"$TMP/b.out" 2>&1
check "midduty: widens below 300 sessions (fixture corpus): exit 0, band (2.5%, 6%], 18 sessions, first band's 10" \
  "$?/$(bj "$TMP/b/out/band.json" '[d["band"], d["widened"], d["sessions"], d["first_band"]]')" \
  "0/[[0.025, 0.06], True, 18, {'band': [0.03, 0.05], 'sessions': 10}]"
check "midduty: the widened corpus and report are the (2.5%, 6%] band's" \
  "$(grep -c . "$TMP/b/out/corpus.jsonl")/$(bj "$TMP/b/out/corpus-report.json" '[d["duty_min"], d["duty_max"], d["sessions"]]')/$(sha "$TMP/b/out/corpus.jsonl")  corpus.jsonl" \
  "18/[0.025, 0.06, 18]/$(cat "$TMP/b/out/corpus.jsonl.sha256")"
check "midduty: it says it widened, and that the widened band is still below 300 sessions" \
  "$(grep -c 'widened from (3%, 5%\] (10 sessions < 300)' "$TMP/b.out")/$(grep -c 'still below 300 sessions' "$TMP/b.out")/$(bj "$TMP/b/out/band.json" 'd["below_min"]')" \
  "1/1/True"

# 3. the rig layout: src/e15 (E15's extract), src/e16 (duty_band.py), src/e26 (midduty.sh); defaults from E15_ROOT.
R=$TMP/srv
mkdir -p "$R/src/e15" "$R/src/e16" "$R/src/e26"
cp -R "$EXP/e15-session-density/extract" "$R/src/e15/extract"
cp -R "$EXP/e16-low-duty/extract" "$R/src/e16/extract"
mkdir -p "$R/src/e26/extract"
cp "$MD" "$R/src/e26/extract/midduty.sh"
fixture "$R/corpora/default" 300x4500
E15_ROOT=$R bash "$R/src/e26/extract/midduty.sh" >"$TMP/c.out" 2>&1
check "midduty: rig layout, defaults: reads corpora/default, writes corpora/midduty (what points.sh's midduty replays)" \
  "$?/$(bj "$R/corpora/midduty/band.json" '[d["sessions"], d["widened"], d["source"]]')" "0/[300, False, '$R/corpora/default/corpus.jsonl']"

# 4. refusals: an existing output corpus is never overwritten; a missing input; no corpus-report.json beside it.
before=$(sha "$R/corpora/midduty/corpus.jsonl")
E15_ROOT=$R bash "$R/src/e26/extract/midduty.sh" >"$TMP/d.out" 2>&1
check "midduty: refuses (exit 2) an output that already holds a corpus, and leaves it as it was" \
  "$?/$(grep -c "already holds corpus.jsonl" "$TMP/d.out")/$([ "$(sha "$R/corpora/midduty/corpus.jsonl")" = "$before" ] && echo same)" "2/1/same"
bash "$MD" --in "$TMP/nowhere/corpus.jsonl" --out "$TMP/e/out" >"$TMP/e.out" 2>&1
check "midduty: refuses a missing input (exit 2), no output" "$?/$([ -e "$TMP/e/out" ] && echo out)" "2/"
fixture "$TMP/f/src" 300x4000
rm "$TMP/f/src/corpus-report.json"
bash "$MD" --in "$TMP/f/src/corpus.jsonl" --out "$TMP/f/out" >"$TMP/f.out" 2>&1
check "midduty: no corpus-report.json beside the input: duty_band.py's refusal (exit 2), no output, no temp dir" \
  "$?/$([ -e "$TMP/f/out" ] && echo out)/$(find "$TMP/f" -maxdepth 1 -name 'out.tmp*' | wc -l | tr -d ' ')" "2//0"
bash "$MD" --bogus >"$TMP/g.out" 2>&1
check "midduty: an unknown option is a usage error (exit 2)" "$?/$(grep -c '^usage: midduty.sh' "$TMP/g.out")" "2/1"

echo
if [ "$fails" -eq 0 ]; then echo "test_midduty.sh: all checks passed"; else echo "test_midduty.sh: $fails check(s) FAILED"; fi
[ "$fails" -eq 0 ]
