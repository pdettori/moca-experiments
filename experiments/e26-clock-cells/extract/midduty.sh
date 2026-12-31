#!/usr/bin/env bash
# experiments/e26-clock-cells/extract/midduty.sh -- cell D's corpus (SPEC §6.6): the default corpus's sessions with
# duty in (3%, 5%], banded by E16's experiments/e16-low-duty/extract/duty_band.py. Below 300 sessions in that band it
# widens to (2.5%, 6%] and says so. Run at rig bring-up, once.
#
#   midduty.sh [--in CORPUS.jsonl] [--out DIR]
#     --in   the source corpus (default $E15_ROOT/corpora/default/corpus.jsonl, E16's source), with its
#            corpus-report.json beside it (duty_band.py takes H_s and exclude from it)
#     --out  the point's corpus directory (default $E15_ROOT/corpora/midduty: rig/points.sh's midduty replays
#            $E15_CORPORA/midduty). Refused when it already holds a corpus.jsonl; nothing is overwritten.
#   E15_ROOT defaults to /srv/e15.
#
# Writes in DIR: corpus.jsonl and corpus-report.json (duty_band.py's, what rung.sh, classprobe.sh and baseline.sh
# read), corpus.jsonl.sha256 (sha256sum format) and band.json (band, widened, sessions, duty_pct, first_band, ...).
# The band is built in DIR.tmp.* and moved into place only when complete.
# Finds duty_band.py and E15's extract.py (which duty_band.py imports) in this repo's layout
# (experiments/{e16-low-duty,e15-session-density}) or the rig's (/srv/e15/src/{e16,e15}).
set -euo pipefail
PROG=midduty.sh
BAND_MIN=0.03 BAND_MAX=0.05 # SPEC §6.6
WIDE_MIN=0.025 WIDE_MAX=0.06
MIN_SESSIONS=300

usage() { echo "usage: $PROG [--in CORPUS.jsonl] [--out DIR]" >&2; }
die() {
  echo "$PROG: $*" >&2
  exit 2
}

ROOT=${E15_ROOT:-/srv/e15}
IN=$ROOT/corpora/default/corpus.jsonl
OUT=$ROOT/corpora/midduty
while [ $# -gt 0 ]; do
  case "$1" in
  --in) [ $# -ge 2 ] || { usage; exit 2; }; IN=$2; shift 2 ;;
  --out) [ $# -ge 2 ] || { usage; exit 2; }; OUT=$2; shift 2 ;;
  -h | --help) usage; exit 0 ;;
  *) usage; exit 2 ;;
  esac
done

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
first_dir() { # DIR...: the first that exists
  local d
  for d in "$@"; do [ -d "$d" ] && { (cd "$d" && pwd); return 0; }; done
  return 1
}
E16X=$(first_dir "$HERE/../../e16-low-duty/extract" "$HERE/../../e16/extract") ||
  die "no duty_band.py: neither $HERE/../../e16-low-duty/extract nor $HERE/../../e16/extract"
E15X=$(first_dir "$HERE/../../e15-session-density/extract" "$HERE/../../e15/extract") ||
  die "no E15 extract.py: neither $HERE/../../e15-session-density/extract nor $HERE/../../e15/extract"
[ -f "$E16X/duty_band.py" ] || die "no $E16X/duty_band.py"
[ -f "$E15X/extract.py" ] || die "no $E15X/extract.py"

[ -f "$IN" ] || die "no input corpus $IN"
[ ! -e "$OUT/corpus.jsonl" ] || die "$OUT already holds corpus.jsonl; not overwritten (remove it to re-extract)"
OUT=${OUT%/}
[ ! -e "$OUT" ] || rmdir "$OUT" 2>/dev/null || die "$OUT exists and is not an empty directory; not overwritten"
mkdir -p "$(dirname "$OUT")"
TMPD=$(mktemp -d "$OUT.tmp.XXXXXX")
trap 'rm -rf "$TMPD"' EXIT

band() { # LO HI DIR: duty_band.py into DIR; echoes the session count
  PYTHONPATH="$E15X${PYTHONPATH:+:$PYTHONPATH}" python3 "$E16X/duty_band.py" --in "$IN" --out "$3" \
    --duty-min "$1" --duty-max "$2" >/dev/null || die "duty_band.py failed on $IN (exit $?)"
  python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sessions"])' "$3/corpus-report.json"
}

n1=$(band "$BAND_MIN" "$BAND_MAX" "$TMPD/first")
lo=$BAND_MIN hi=$BAND_MAX widened=false src=first
if [ "$n1" -lt "$MIN_SESSIONS" ]; then
  band "$WIDE_MIN" "$WIDE_MAX" "$TMPD/wide" >/dev/null
  lo=$WIDE_MIN hi=$WIDE_MAX widened=true src=wide
fi
mkdir "$TMPD/out"
mv "$TMPD/$src/corpus.jsonl" "$TMPD/$src/corpus-report.json" "$TMPD/out/"

python3 - "$TMPD/out" "$IN" "$lo" "$hi" "$widened" "$BAND_MIN" "$BAND_MAX" "$n1" "$MIN_SESSIONS" <<'PY'
import hashlib, json, os, sys
out, src, lo, hi, widened, blo, bhi, n1, nmin = sys.argv[1:]
rep = json.load(open(os.path.join(out, "corpus-report.json")))
with open(os.path.join(out, "corpus.jsonl"), "rb") as f:
    sha = hashlib.sha256(f.read()).hexdigest()
if sha != rep["corpus_sha256"]:
    sys.exit("midduty.sh: corpus.jsonl sha256 %s is not its report's %s" % (sha, rep["corpus_sha256"]))
with open(os.path.join(out, "corpus.jsonl.sha256"), "w") as f:
    f.write("%s  corpus.jsonl\n" % sha)
band = dict(
    band=[float(lo), float(hi)], widened=widened == "true", min_sessions=int(nmin),
    sessions=rep["sessions"], below_min=rep["sessions"] < int(nmin),
    duty_pct=rep["occupied_pct"], work_pct=rep["work_pct"], mean_span_h=rep["mean_span_h"],
    calls_per_s_per_session=rep["calls_per_s_per_session"], users=rep["users"],
    corpus_sha256=sha, source=os.path.abspath(src), source_sha256=rep["source_sha256"],
    first_band=dict(band=[float(blo), float(bhi)], sessions=int(n1)))
with open(os.path.join(out, "band.json"), "w") as f:
    json.dump(band, f, indent=2)
    f.write("\n")
PY

pct() { python3 -c 'import sys; print("%g%%" % (100 * float(sys.argv[1])))' "$1"; }
read -r n duty < <(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["sessions"], "%.3f" % d["duty_pct"])' "$TMPD/out/band.json")
mv "$TMPD/out" "$OUT"
if [ "$widened" = true ]; then
  echo "$PROG: $n sessions in ($(pct "$lo"), $(pct "$hi")], duty ${duty}%, widened from ($(pct "$BAND_MIN"), $(pct "$BAND_MAX")] ($n1 sessions < $MIN_SESSIONS)"
else
  echo "$PROG: $n sessions in ($(pct "$lo"), $(pct "$hi")], duty ${duty}%, not widened"
fi
[ "$n" -ge "$MIN_SESSIONS" ] || echo "$PROG: warning: the widened band is still below $MIN_SESSIONS sessions; the user rules before D's seal" >&2
echo "$PROG: wrote $OUT (corpus sha256 $(cut -d' ' -f1 "$OUT/corpus.jsonl.sha256"))"
