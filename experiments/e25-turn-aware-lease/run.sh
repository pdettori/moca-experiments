#!/usr/bin/env bash
# E25's scored run (SPEC §8): test, extract, check E15's corpus, replay every policy and variant, score, check.
# Usage: PY=<python with duckdb, numpy, pytest> DB=<TraceLab v0.0.2 DuckDB> WORK=<scratch dir> ./run.sh
# Writes the scores, corpus reports, verdicts and a manifest to results/; corpora and replays stay in WORK.
set -euo pipefail

: "${PY:?python with duckdb, numpy and pytest}" "${DB:?the TraceLab v0.0.2 DuckDB}" "${WORK:?a scratch directory}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$HERE/results"
JOBS="${JOBS:-$(getconf _NPROCESSORS_ONLN)}"
E15_CORPUS_SHA256=24050ae8ac96b4cd25e211ebaa961333009bdc6fa083b667909f1ae3ce8a3132
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$WORK" "$OUT"

(cd "$HERE/extract" && "$PY" -m pytest -q -p no:cacheprovider)
(cd "$HERE/analysis" && "$PY" -m pytest -q -p no:cacheprovider)

extract() { # extract NAME H [extra extractor flags...]
  local name=$1 h=$2
  shift 2
  (cd "$HERE/extract" && "$PY" -B -s extract.py --db "$DB" --H "$h" --out "$WORK/$name" "$@")
}
replay() { # replay NAME CORPUS [extra sim flags...]
  local name=$1 corpus=$2
  shift 2
  "$PY" -B -s "$HERE/analysis/sim.py" --corpus "$WORK/$corpus" --out "$WORK/$name.json" --jobs "$JOBS" "$@"
}
score() { # score NAME REPLAY [extra score flags...]
  local name=$1 run=$2
  shift 2
  "$PY" -B -s -W error::RuntimeWarning "$HERE/analysis/score.py" "$WORK/$run.json" --out "$OUT/score-$name.json" "$@" >"$OUT/score-$name.txt"
}

extract h7200 7200
extract h1800 1800
extract h7200-w100 7200 --interrupt-window-ms 100
extract h7200-w5000 7200 --interrupt-window-ms 5000
cp "$WORK/h7200/corpus-report.json" "$OUT/corpus-report-h7200.json"
cp "$WORK/h1800/corpus-report.json" "$OUT/corpus-report-h1800.json"

# E15's corpus, exactly (SPEC §3.1): the H = 1800 s corpus with E25's fields removed.
got=$("$PY" -B -s -c '
import json, sys
for line in open(sys.argv[1]):
    s = json.loads(line)
    for k in ("events", "group", "group_offset_ms", "parent", "background", "loop", "real"):
        s.pop(k)
    for c in s["calls"]:
        c.pop("tool")
    sys.stdout.write(json.dumps(s, separators=(",", ":")) + "\n")
' "$WORK/h1800/corpus.jsonl" | shasum -a 256 | cut -d' ' -f1)
[[ "$got" == "$E15_CORPUS_SHA256" ]] || { echo "E15's corpus does not reproduce: $got" >&2; exit 1; }

"$PY" -B -s "$HERE/analysis/db_checks.py" --db "$DB" --manifest "$OUT/manifest.json" --e15-corpus-sha256 "$got"

# The E15 reproduction (SPEC §7): fixed 300 s at H = 1800 s, no tick, no tail, one lease per session.
replay repro h1800 --grid repro --tick 0 --no-tail --per-session
cp "$WORK/repro.json" "$OUT/repro.json"
"$PY" -B -s -c '
import json, sys
m = json.load(open(sys.argv[1]))["metrics"]
t = {k: sum(v[0]) for k, v in m.items()}
held, wakes = 100 * (t["busy_s"] + t["idle_s"]) / t["span_s"], sum(t[k] for k in m if k.startswith("wakes_")) / (t["span_s"] / 3600)
assert (round(held, 1), round(wakes, 2)) == (56.1, 2.34), (held, wakes)  # E15 §5.4
' "$OUT/repro.json"

replay main h7200
replay rule-a h7200 --rule A
replay h1800 h1800
replay merge h7200 --merge
replay delay1 h7200 --delay 1
replay delay5 h7200 --delay 5
replay delay10 h7200 --delay 10
replay steer h7200 --steer-as-turn-end
replay w100 h7200-w100
replay w5000 h7200-w5000
replay tick0 h7200 --tick 0
replay no-tail h7200 --no-tail
replay draws h7200 --cap-draws 25
replay no-subagents h7200 --drop-subagents
replay bg-hold h7200 --background hold
replay bg-drop h7200 --background drop
replay merge-bg-hold h7200 --merge --background hold
replay merge-bg-drop h7200 --merge --background drop
replay noloop h7200 --drop-loops
replay noloop-rule-a h7200 --drop-loops --rule A
replay noloop-h1800 h1800 --drop-loops
replay exit h7200 --client-exit
replay merge-exit h7200 --merge --client-exit

score main main
score rule-a rule-a
score h1800 h1800
score merge merge
score delay1 delay1
score delay5 delay5
score delay10 delay10
score steer steer
score w100 w100
score w5000 w5000
score tick0 tick0
score no-tail no-tail
score draws draws --no-cap
score no-subagents no-subagents
score no-heavy main --drop-heavy 5
score bg-hold bg-hold
score bg-drop bg-drop
score claude main --provider claude
score codex main --provider codex
score claude-merge merge --provider claude
score claude-merge-bg-hold merge-bg-hold --provider claude
score claude-no-heavy main --provider claude --drop-heavy 5
score claude-rule-a rule-a --provider claude
score claude-merge-bg-drop merge-bg-drop --provider claude
score claude-merge-exit merge-exit --provider claude
score noloop noloop
score noloop-rule-a noloop-rule-a
score noloop-h1800 noloop-h1800
score exit exit

# SPEC §8's rule: scheduled prompts in their own class, and the loop sessions left out.
verdict() { # verdict NAME MAIN RULE-A H1800
  "$PY" -B -s "$HERE/analysis/score.py" --verdict "$OUT/score-$2.json" "$OUT/score-$3.json" "$OUT/score-$4.json" \
    --out "$OUT/$1.json" >/dev/null
}
verdict verdict main rule-a h1800
verdict verdict-noloop noloop noloop-rule-a noloop-h1800

"$PY" -B -s "$HERE/analysis/db_checks.py" --db "$DB" --corpus "$WORK/h7200" >"$OUT/db-checks.txt"
echo "done: $OUT"
