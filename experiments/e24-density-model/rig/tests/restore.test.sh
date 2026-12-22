#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/restore.test.sh: ap-restore-default.sh on a fake tree in the rig's layout as
# the stopped A′ run of 2026-12-22 left it (runs/default/ARM/ and the chain's $OUT), with turbo.sh on a fake /sys and
# /proc and a ps stub (E24_PS). Nothing waits on a clock; directory mtimes are set with touch -t (UTC).
# Run: bash experiments/e24-density-model/rig/tests/restore.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG=$HERE/..
RESTORE=$RIG/ap-restore-default.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/sys/devices/system/cpu/cpu0/cpufreq" "$T/proc" "$T/state" "$T/bin"
echo intel_pstate >"$T/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver"
POL=$T/sys/devices/system/cpu/cpufreq
mkdir -p "$POL/policy0"
clock() { # MIN MAX: policy0's scaling range
  echo "$1" >"$POL/policy0/scaling_min_freq"
  echo "$2" >"$POL/policy0/scaling_max_freq"
}
clock 800000 3800000
printf 'MemTotal:       395316224 kB\n' >"$T/proc/meminfo"
# the ps stub: prints $PS_OUT (one process per line)
cat >"$T/bin/ps" <<'S'
#!/usr/bin/env bash
echo "bash /srv/e15/src/e24/rig/ap-restore-default.sh"
printf '%s\n' "${PS_OUT:-}"
S
chmod +x "$T/bin/ps"
R=$T/rig # the rig root: R/runs (RUNS), R/e24 (OUT)

# js FILE KEY=VALUE...: a tiny JSON object
js() {
  local f=$1
  shift
  python3 - "$f" "$@" <<'P'
import json, sys
json.dump(dict(a.split("=", 1) for a in sys.argv[2:]), open(sys.argv[1], "w"))
P
}
# rdir DIR WHO STAMP: a rung directory whose record.json says WHO, its mtime STAMP (touch -t, UTC)
rdir() {
  mkdir -p "$1"
  js "$1/record.json" who="$2"
  TZ=UTC touch -t "$3" "$1"
}
# base FILE ARM WHO SEEDS...: a baseline.json as baseline.py writes it (rig paths; seed tags s<k>, probes build, read;
# the skipped seed s3, when given, by tag)
base() {
  python3 - "$@" <<'P'
import json, sys
f, arm, who = sys.argv[1:4]
seeds = sys.argv[4:]
r = "/srv/e15/runs/default/%s" % arm
json.dump({"who": who, "runs": [{"dir": "%s/N1-%s" % (r, s)} for s in seeds if s != "s3"],
           "skipped": [{"seed": 3, "tag": "s3"}] if "s3" in seeds else [],
           "probe_runs": [{"dir": "%s/N1-probe-%s" % (r, c)} for c in ("build", "read")]}, open(f, "w"))
P
}
CELLA=(N1-s1 N1-s2 N1-s3 N1-s4 N1-probe-build N1-probe-read) # cell A's calibration dirs (s3 skipped by tag)
# mkrig: the rig as the stopped run left it (2026-12-22, task PT brief).
mkrig() {
  rm -rf "$R"
  local a d i o=$R/e24
  mkdir -p "$o"
  for a in e24-resident e24-sbx e24-lease; do
    mkdir -p "$R/runs/default/$a/N1"
    base "$o/cal-full-default-$a-baseline.json" "$a" "cellA" s1 s2 s3 s4
    echo 2026-12-20T00:00:00Z >"$o/cal-full-default-$a.done"
    # an earlier calibration's leftovers (2026-12-20): never cell A's
    rdir "$R/runs/default/$a/N1-s1.prev-20261220T101010Z" old-1220 202612201010
    rdir "$R/runs/default/$a/N1-probe-build.prev-20261220T101500Z" old-1220 202612201015
    rdir "$R/runs/default/$a/N1-s6" old-1220 202612201020 # a seed no later calibration reached
    rdir "$R/runs/default/$a/N256" cellA-ladder 202612210300
  done
  rdir "$R/runs/default/e24-resident/N1-e24banner" banner 202612180900
  # e24-lease: untouched (cell A's dirs, its baseline live full)
  for d in "${CELLA[@]}"; do rdir "$R/runs/default/e24-lease/$d" cellA 202612201200; done
  cp -p "$o/cal-full-default-e24-lease-baseline.json" "$R/runs/default/e24-lease/N1/baseline.json"
  echo full >"$o/baseline-default-e24-lease.live"
  # e24-resident: the pinned calibration done (seeds s1..s5, s3 skipped), cell A's dirs renamed .prev-20261222T...
  i=10
  for d in "${CELLA[@]}"; do
    rdir "$R/runs/default/e24-resident/$d.prev-20261222T16${i}00Z" cellA 202612201200
    rdir "$R/runs/default/e24-resident/$d" pinned 202612221700
    i=$((i + 1))
  done
  rdir "$R/runs/default/e24-resident/N1-s5" pinned 202612221800
  base "$R/runs/default/e24-resident/N1/baseline.json" e24-resident pinned s1 s2 s3 s4 s5
  cp -p "$R/runs/default/e24-resident/N1/baseline.json" "$o/Ap-default-e24-resident-baseline.json"
  echo pinned >"$o/baseline-default-e24-resident.live"
  echo 2026-12-22T19:19:00Z >"$o/Ap-default-e24-resident.done"
  echo "log" >"$o/Ap-default-e24-resident.log"
  # e24-sbx: started (baseline.json removed, marker removed); s1 s2 done, s3 running when it stopped (no record yet)
  i=10
  for d in N1-s1 N1-s2 N1-s3; do
    rdir "$R/runs/default/e24-sbx/$d.prev-20261222T19${i}00Z" cellA 202612201200
    i=$((i + 1))
  done
  for d in N1-s4 N1-probe-build N1-probe-read; do rdir "$R/runs/default/e24-sbx/$d" cellA 202612201200; done
  rdir "$R/runs/default/e24-sbx/N1-s1" pinned 202612221930
  rdir "$R/runs/default/e24-sbx/N1-s2" pinned 202612221950
  mkdir -p "$R/runs/default/e24-sbx/N1-s3" && TZ=UTC touch -t 202612222010 "$R/runs/default/e24-sbx/N1-s3"
  echo "log" >"$o/Ap-default-e24-sbx.log"
  echo "turbo" >"$o/Ap-turbo.log"
  echo '{"n_max": 448}' >"$o/A-e24-resident-seeds.json"
  printf '# E24 manifest\n\n- 2026-12-18T00:00:00Z e24 bring-up\n' >"$T/manifest.md"
}
run() {
  env PATH="$T/bin:$PATH" E24_PS="$T/bin/ps" E24_OUT="$R/e24" E24_RUNS="$R/runs" E24_MANIFEST="$T/manifest.md" \
    E24_STATE_DIR="$T/state" E24_TURBO="bash $RIG/turbo.sh" E24_SYS="$T/sys" E24_PROC="$T/proc" bash "$RESTORE" "$@"
}
# sig: every path under the rig root (directories, files with their sha256), sorted; the aside dirs' and the manifest
# excluded when $1 is "noaside"
sig() {
  python3 - "$R" "${1:-}" <<'P'
import hashlib, os, sys
top, mode = sys.argv[1:3]
out = []
for root, dirs, files in os.walk(top):
    for n in dirs:
        p = os.path.relpath(os.path.join(root, n), top)
        if mode != "noaside" or "ap-stopped-" not in p:
            out.append("d " + p)
    for n in files:
        p = os.path.relpath(os.path.join(root, n), top)
        if mode != "noaside" or "ap-stopped-" not in p:
            out.append("f %s %s" % (p, hashlib.sha256(open(os.path.join(root, n), "rb").read()).hexdigest()))
print("\n".join(sorted(out)))
P
}
who() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["who"])' "$1/record.json" 2>/dev/null || echo none; }
bwho() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["who"])' "$1" 2>/dev/null || echo none; }
shaf() { python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }
mlines() { grep -c 'ap-restore-default.sh' "$T/manifest.md"; }

echo "refusals (nothing changed)"
mkrig
sig >"$T/sig0"
out=$(run --bogus 2>&1)
check "usage: an unknown option, exit 2" "$?" "2"
out=$(PS_OUT="bash /srv/e15/src/e24/rig/chain.sh Ap" run 2>&1)
check "a chain running: refused (exit 2), nothing changed" \
  "$?/$(grep -c '^E24 restore REFUSED: a run is running (bash /srv/e15/src/e24/rig/chain.sh Ap;)' <<<"$out")/$(sig | cmp -s - "$T/sig0" && echo same)" "2/1/same"
for p in "bash /srv/e15/src/e15/rig/rung.sh e24-sbx 1 pin2700" "bash /srv/e15/src/e24/rig/info.sh 256" \
  "bash /srv/e15/src/e15/rig/baseline.sh pin2700 e24-sbx" "bash /srv/e15/src/e24/rig/measure-pin.sh ML"; do
  out=$(PS_OUT="$p" run --dry-run 2>&1)
  check "a run running (${p##*/}): refused, also in a dry run" "$?/$(grep -c 'REFUSED: a run is running' <<<"$out")" "2/1"
done
clock 2700000 2700000
out=$(run 2>&1)
check "the clock pinned (policy0 min = max): refused, nothing changed" \
  "$?/$(grep -c 'REFUSED: the clock is pinned (policy0 scaling_min_freq = scaling_max_freq = 2700000)' <<<"$out")/$(sig | cmp -s - "$T/sig0" && echo same)" "2/1/same"
clock 800000 3800000
echo "/x 1 2" >"$T/state/e24-pin.prev"
out=$(run 2>&1)
check "turbo.sh's pin record left: refused" "$?/$(grep -c "REFUSED: turbo.sh's pin record .*e24-pin.prev exists" <<<"$out")" "2/1"
rm -f "$T/state/e24-pin.prev"
check "refusals wrote no manifest line" "$(mlines)" "0"

echo "dry run"
out=$(run --dry-run 2>&1)
check "dry run: exit 0, the plan, nothing changed, no aside dir, no manifest line" \
  "$?/$(grep -c '^E24 restore PLAN ' <<<"$out")/$(sig | cmp -s - "$T/sig0" && echo same)/$(find "$R/e24" -name 'ap-stopped-*' | wc -l | tr -d ' ')/$(mlines)" \
  "0/29/same/0/0"
check "dry run: it says nothing changed" "$(grep -c '^E24 restore dry run: 29 changes planned, nothing changed' <<<"$out")" "1"
check "dry run: never a 2026-12-20 .prev, never a ladder rung, the banner or another day's seed" \
  "$(grep -cE 'prev-20261220|/N256|e24banner|N1-s6' <<<"$out")" "0"

echo "the restore"
out=$(run 2>&1)
rc=$?
check "restore: exit 0, three arms verified, a done line" \
  "$rc/$(grep -c '^E24 restore e24-[a-z]* verified: N1/baseline.json sha256 .* live full, cell A.s N1-probe-build N1-probe-read N1-s1 N1-s2 N1-s3 N1-s4 in place$' <<<"$out")/$(grep -c '^E24 restore done: 29 changes' <<<"$out")" \
  "0/3/1"
RD=$R/runs/default
check "resident: cell A's six calibration dirs are back under their names (the 2026-12-22 .prevs)" \
  "$(for d in "${CELLA[@]}"; do printf '%s ' "$(who "$RD/e24-resident/$d")"; done)" "cellA cellA cellA cellA cellA cellA "
check "resident: the stopped run's pinned dirs, N1-s5 too, moved aside to .ap-stopped-<ts>" \
  "$(find "$RD/e24-resident" -maxdepth 1 -name 'N1-*.ap-stopped-*' | wc -l | tr -d ' ')/$(for d in "$RD"/e24-resident/N1-*.ap-stopped-*; do printf '%s ' "$(who "$d")"; done)" \
  "7/pinned pinned pinned pinned pinned pinned pinned "
check "resident: the 2026-12-20 .prevs, N1-s6, the banner and the ladder rungs untouched" \
  "$(who "$RD/e24-resident/N1-s1.prev-20261220T101010Z")/$(who "$RD/e24-resident/N1-probe-build.prev-20261220T101500Z")/$(who "$RD/e24-resident/N1-s6")/$(who "$RD/e24-resident/N1-e24banner")/$(who "$RD/e24-resident/N256")" \
  "old-1220/old-1220/old-1220/banner/cellA-ladder"
check "sbx: s1 s2 s3 back (cellA), the stopped run's three aside, s4 and the probes untouched" \
  "$(for d in "${CELLA[@]}"; do printf '%s ' "$(who "$RD/e24-sbx/$d")"; done)/$(find "$RD/e24-sbx" -maxdepth 1 -name 'N1-*.ap-stopped-*' | wc -l | tr -d ' ')" \
  "cellA cellA cellA cellA cellA cellA /3"
check "each arm's N1/baseline.json is its cal-full copy (sha256), each marker full" \
  "$(for a in e24-resident e24-sbx e24-lease; do [ "$(shaf "$RD/$a/N1/baseline.json")" = "$(shaf "$R/e24/cal-full-default-$a-baseline.json")" ] && printf 'sha:%s ' "$(cat "$R/e24/baseline-default-$a.live")"; done)" \
  "sha:full sha:full sha:full "
check "resident's pinned baseline kept aside; sbx had none" \
  "$(bwho "$(ls -d "$RD"/e24-resident/N1/baseline.json.ap-stopped-*)")/$(find "$RD/e24-sbx/N1" -name '*.ap-stopped-*' | wc -l | tr -d ' ')" "pinned/0"
check "lease untouched: no move, no copy (its baseline already the cal-full copy, live full)" \
  "$(grep -c 'e24-lease/' <<<"$(grep -v verified <<<"$out")")" "0"
A=$(ls -d "$R"/e24/ap-stopped-*)
check "the stopped run's Ap-* files moved to \$OUT/ap-stopped-<ts>/, the rest of \$OUT stays" \
  "$(find "$A" -mindepth 1 -maxdepth 1 -exec basename {} \; | sort | tr '\n' ' ')/$(find "$R/e24" -maxdepth 1 -name 'Ap-*' | wc -l | tr -d ' ')/$([ -f "$R/e24/A-e24-resident-seeds.json" ] && [ -f "$R/e24/cal-full-default-e24-sbx.done" ] && echo kept)" \
  "Ap-default-e24-resident-baseline.json Ap-default-e24-resident.done Ap-default-e24-resident.log Ap-default-e24-sbx.log Ap-turbo.log undo.sh /0/kept"
check "one manifest line naming the undo script" \
  "$(mlines)/$(grep -c "^- [0-9TZ:-]* e24 ap-restore-default.sh: the default point restored after the stopped A′ run (29 changes; aside $A) | UNDO: bash $A/undo.sh$" "$T/manifest.md")" "1/1"
sig >"$T/sig1"

echo "idempotent"
out=$(run 2>&1)
check "a second run: exit 0, nothing to do, verified, nothing changed, no new aside dir or manifest line" \
  "$?/$(grep -c '^E24 restore nothing to do' <<<"$out")/$(grep -c ' verified: ' <<<"$out")/$(sig | cmp -s - "$T/sig1" && echo same)/$(mlines)" \
  "0/1/3/same/1"
out=$(run --dry-run 2>&1)
check "a dry run after it: nothing to do" "$?/$(grep -c '^E24 restore nothing to do' <<<"$out")" "0/1"
# the new Ap's files are never the stopped run's
echo x >"$R/e24/Ap-pin2700-e24-resident.done"
echo x >"$R/e24/Ap-pin2700-turbo.log"
mkdir -p "$R/e24/Ap-e24-resident" && echo x >"$R/e24/Ap-e24-resident.done"
out=$(run 2>&1)
check "the new Ap's files (Ap-pin2700-*, Ap-e24-*) are left in place" \
  "$?/$(grep -c '^E24 restore nothing to do' <<<"$out")/$(find "$R/e24" -maxdepth 1 -name 'Ap-*' | wc -l | tr -d ' ')" "0/1/4"
rm -rf "$R/e24/Ap-pin2700-e24-resident.done" "$R/e24/Ap-pin2700-turbo.log" "$R/e24/Ap-e24-resident" "$R/e24/Ap-e24-resident.done"

echo "the undo"
bash "$A/undo.sh"
check "undo.sh puts every change back: the tree is the stopped run's again (the aside dir aside)" \
  "$?/$(sig noaside | cmp -s - <(grep -v 'ap-stopped-' "$T/sig0") && echo same)" "0/same"
out=$(run 2>&1)
check "restore again after the undo: exit 0, the same 29 changes, verified" \
  "$?/$(grep -c '^E24 restore done: 29 changes' <<<"$out")/$(grep -c ' verified: ' <<<"$out")" "0/1/3"

echo "refusals on the state"
mkrig
echo noturbo >"$R/e24/baseline-default-e24-resident.live"
sig >"$T/sigr"
out=$(run 2>&1)
check "a marker a later stage wrote (noturbo): refused, nothing changed" \
  "$?/$(grep -c "REFUSED: .*baseline-default-e24-resident.live says 'noturbo': a later stage calibrated e24-resident" <<<"$out")/$(sig | cmp -s - "$T/sigr" && echo same)" "2/1/same"
mkrig
echo '{"who": "other"}' >"$RD/e24-lease/N1/baseline.json"
out=$(run 2>&1)
check "a marker full over a baseline that is not the cal-full copy: refused" \
  "$?/$(grep -c 'REFUSED: .*baseline-default-e24-lease.live says full but .*e24-lease/N1/baseline.json is not the cal-full copy' <<<"$out")" "2/1"
mkrig
rm -rf "$RD/e24-sbx/N1-probe-read"
out=$(run 2>&1)
check "a cell A calibration dir missing with no 2026-12-22 .prev: refused" \
  "$?/$(grep -c "REFUSED: cell A's calibration directory .*e24-sbx/N1-probe-read .* is missing and has no .prev-20261222" <<<"$out")" "2/1"
mkrig
rdir "$RD/e24-sbx/N1-s1.prev-20261222T235959Z" pinned-again 202612222359
out=$(run 2>&1)
check "two 2026-12-22 .prevs for one name: refused, the user rules" \
  "$?/$(grep -c 'REFUSED: .*e24-sbx/N1-s1 has 2 .prev-20261222 directories' <<<"$out")" "2/1"
mkrig
rm -f "$R/e24/cal-full-default-e24-sbx-baseline.json"
out=$(run 2>&1)
check "a cal-full copy missing: refused" "$?/$(grep -c 'REFUSED: no cal-full copy .*cal-full-default-e24-sbx-baseline.json' <<<"$out")" "2/1"
check "the state refusals wrote no manifest line and made no aside dir" \
  "$(mlines)/$(find "$R/e24" -name 'ap-stopped-*' | wc -l | tr -d ' ')" "0/0"

echo "shellcheck"
if command -v shellcheck >/dev/null; then
  shellcheck "$RESTORE" "$HERE/restore.test.sh"
  check "shellcheck: ap-restore-default.sh and this test" "$?" "0"
fi

if [ "$fails" = 0 ]; then
  echo "restore.test.sh: all checks passed"
else
  echo "restore.test.sh: $fails check(s) FAILED"
  exit 1
fi
