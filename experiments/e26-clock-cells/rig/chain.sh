#!/usr/bin/env bash
# shellcheck disable=SC2086 # RUNG, BASELINE, CLASSPROBE, JUDGE, VERDICT and the other hooks are command lines, split on purpose
# experiments/e26-clock-cells/rig/chain.sh STAGE [ARM...] -- E26's run chain on the E15 metal host (SPEC §6, §8; PLAN
# Task 8). E24's chain (experiments/e24-density-model/rig/chain.sh) is its model; its chainlib.py is used as it is.
#
# Run by the controller only, detached, from the staged copy, as its own process group's leader (setsid):
#   cd /srv/e15 && setsid nohup bash /srv/e15/src/e26/rig/chain.sh TA >>/srv/e15/e26/TA.out 2>&1 &
#
# Stages, in SPEC §8's order (the cap and the uncap between them are manual steps: this chain never reboots and never
# runs cap.sh apply or undo):
#   bringup   full    the checks of SPEC §8 step 1, each a step: E24's binaries against E24's bring-up record
#                     ($E24_OUT/binaries.sha256, chainlib.py sha-check); the kernel hold (GRUB's default entry in
#                     /boot/grub/grub.cfg names the running kernel, E24's 98-e24-kernel-hold.cfg); the volume (df -P of /srv/e15); the midduty extraction (extract/midduty.sh,
#                     once, before setup.sh, whose step 8d records the corpus); setup.sh (E26=1: the netns, the host
#                     arm's pieces); the overlay module's index parameter (recorded); the host wrapper's live tests
#                     (tests/host.test.sh as root, its live kill check run, not skipped); the per-Exec `unshare -m`
#                     cost with 500 overlays mounted (nscost.sh, recorded: each Exec copies the host's mounts, the
#                     rung's key overlays among them); the X1 dry run (SMT off, pin,
#                     every online policy pinned, then unpin, SMT on and every cpufreq policy back at its snapshot, as
#                     X1's restore); c1e.sh status; the cpuidle disable effect on the idle host (cstates.sh deep and
#                     shallow, each a 60 s cstate.sh window and the manipulation check, then base); which burner the
#                     anchor will use (stress-ng or the taskset loops, ruling R5). Last, $OUT/binaries.sha256 (E24's three
#                     -e24 binaries and e26-worker): every later stage refuses without it or when a binary changed.
#   TA        full    T's A rungs (SPEC §6.5): one N = 1 check rung per arm, then per arm T's ladder 160 192 256 320 at
#                     point default, seeds 7 8 9, warm-up 1200 s (verdict.py: 320 only when 256 does not read fail)
#   H         full    part H (§6.2): the e26-host calibration (baseline.sh default e26-host); h_sealed (exit 6 here: H's
#                     hand-written cell is written from that calibration, ruling R28); then H's ladder 128 160 192 224
#                     256 288 320 384 448 512, warm-up 1200 s, from two rungs below cells.H.e26-host.range
#   X1        full    part X1 (§6.3), e24-resident: SMT off, then the pin (turbo.sh pin 2700000); the SMT-off N = 1
#                     calibration at point pin2700-smtoff (points.sh: pin2700 under its own name, so cell A′'s pin2700
#                     calibration is never rewritten); its rungs 384 448 512 (seeds 1-3 at 448, seed 1 elsewhere); then
#                     unpin, SMT on and the policy check; the pin again, one N = 1 check rung at point pin2700 (gated
#                     by n1_thresholds.pin2700, as TA's), and the SMT-on baselines at point pin2700 (judged on cell
#                     A′'s live pinned calibration) 448 512 (seeds 1-3 at 448). Warm-up 1200 s. Trap:
#                     unpin, then SMT on, then every cpufreq policy compared with the stage start's snapshot
#   anchor    full    the all-core anchor (information): an N = 1 e24-resident calibration at point anchor (points.sh:
#                     default under its own name) while burners hold every CPU busy but cpu0's core (both hyper-threads,
#                     cpu0's thread_siblings_list), each at SCHED_IDLE (`chrt -i 0`), so the calibration's own processes
#                     preempt them wherever they run and the reading is the all-core clock, not CPU contention:
#                     `chrt -i 0 stress-ng --cpu K --taskset LIST` when stress-ng is on PATH, else one `chrt -i 0 taskset
#                     -c C bash -c 'while :; do :; done'` per burned CPU C (ruling R5). The calibration's processes are
#                     not pinned to cpu0's core: its worker, VMs, driver and null responder are systemd-run units
#                     (E15's lib.sh), which do not inherit the chain's CPU affinity, and pinning them would change
#                     E15's rig code for an information reading; SCHED_IDLE is what keeps them off the burners' way.
#                     $OUT/anchor-burner.txt records the burner, the burned CPUs, the policy and the free core. Trap:
#                     the burners killed
#   TC        capped  T's C rungs: one N = 1 check rung per arm, then per arm 512 768 1024 1280 at point lowduty, seeds
#                     7 8 9, warm-up 3600 s, K x2 (E24's cell C, ruling R10)
#   X2        capped  part X2 (§6.4), e24-sbx and e24-resident at point lowduty, settings base, deep, shallow in turn
#                     (cstates.sh; base is the host as shipped): c1e.sh status into $OUT/X2-SETTING-c1e.log before every
#                     rung; per setting one N = 1 check rung per arm (gated in base, reported in deep and shallow), then
#                     1024 x seeds 1 2 per arm, warm-up 3600 s, K x2, with the manipulation check after each rung of deep
#                     and shallow (chain26.py manip). Trap: cstates.sh base
#   D         capped  part D (§6.6): per arm the midduty calibration; d_sealed (exit 6 here: D's hand-written cells
#                     are written from those calibrations, ruling R28); then D's ladder 256 320 384 448 512 640 768
#                     1024, warm-up 7200 s for e24-resident and 3600 s for the others, K x2, from two rungs below
#                     cells.D.ARM.range
#   Cp-smoke  capped  C′'s smoke (§6.1), pinned: the lowduty-pin2700 calibrations of e24-resident and e24-sbx (shared
#                     with Cp through their live markers), then N = 3072 per arm, tag cpsmoke, seed 1, warm-up 7200 s,
#                     K x2, unmeasured (judged for the record; its clock is reported, not gated). Trap: unpin and the
#                     policy check
#   Cp        capped  part C′ (§6.1), pinned: the lowduty-pin2700 calibrations of the three arms; cprime_sealed (exit 6
#                     here, the pin released); then C′'s ladder 768 1024 1280 1536 1792 2048 2560 3072, warm-up 7200 s
#                     for e24-resident and 3600 s for the others, K x2, from two rungs below cells.Cp.ARM.range. Trap:
#                     unpin and the policy check
# ARMs: a subset of the stage's (default all).
#
# Guards, before anything runs: a HALT left (exit 2); hostcheck.sh shipped, every stage's first step (exit 2: a host
# left pinned, with SMT off, a cpuidle state disabled or a switch record); host shape: the full stages need MemTotal >
# 300 GiB, the capped ones `cap.sh verify` (exit 2); $OUT/binaries.sha256, every stage after bringup (exit 2); the
# cpufreq policies against bring-up's snapshot ($OUT/bringup-policies.shipped), every stage after bringup, after the
# other guards and before any switch (exit 2: a lowered max or a raised min hostcheck.sh cannot see); seals
# (exit 6, nothing run): TA, H and X1 need predictions.json's m_sealed and full_sealed, TC, X2 and D m_sealed and
# capped_sealed, Cp, anchor and Cp-smoke m_sealed; H, D and Cp check h_sealed, d_sealed and cprime_sealed after their
# calibrations, before their first measured rung (ruling R28: their hand-written predictions are written from those
# calibrations); a flag false or missing refuses. Every stage but bringup also needs check_predictions.py PRED to
# exit 0 (exit 6 otherwise), so a flag set over a changed M file, or over a value missing, is refused. TA, TC, X2 and X1's SMT-on rungs reuse E24's calibrations: E24's live marker
# ($E24_OUT/baseline-POINT-ARM.live) must be full (default), capped (lowduty) or pinned (pin2700), else exit 2.
#
# Rungs. Every rung is one rung.sh ARM N POINT call (E26=1) with E15_SEED, E15_WARMUP_S, E15_TAG, E15_K_MULT and E24's
# workspace delta (E15_WS_DELTA_MB, measured_delta.py after each rung, E24's finding F1). Its directory is
# N<n>[-TAG][-w2|-repeat][-s<seed>], seed 1 bare (verdict.py's layout): E15_TAG is everything after N<n>-. The chain
# never runs ladder.sh, so it never makes E15's -k2 or -repeat-k2 directories (which verdict.py does not read). After
# each rung: judge26.py DIR ARM (E24's judge, e26-host added); at the pin, infolib.py clock DIR (E24's clock check);
# in X2 deep and shallow, the manipulation check; then the label. e26-host rungs stop e15-host.slice at their start and
# end. The next rung is verdict.py next PART ARM RUNDIR's action: rung or seed (a seed at a rung), rerun (verdict.py's
# age check re-run -w2 or its footprint-drift repeat -repeat: the warm-up x warmup_x, K x k_x), stop, or halt. X1 and X2
# run fixed rung lists (SPEC §6.3, §6.4): verdict.py's rerun and halt actions come first, then the next listed run.
# The chain asks again after every rung; an action naming a directory that already has its record is a rig error.
#
# Halts: $OUT/HALT gets one line ("STAGE ARM UTC WHY"), "E26 STAGE ARM HALT WHY" is printed and nothing runs after it.
# The signatures: a rig error (exit 1: a rung.sh failure, its exit 4 among them, the banner check's; a judge, verdict.py
# or check that cannot read its inputs; a switch that fails); a busy clock below 98% of the pin (exit 4); a failed
# manipulation check (exit 4); verdict.py's halts, a resident age check failed twice among them (exit 4); the N = 1 check
# rung beyond its threshold (chain26.py n1check, exit 4); a rung labelled none (exit 4), unless the controller wrote
# $OUT/none-ack-STAGE-ARM (first line: the reason; E24's convention): then one "none ACKED (reason)" line, and the chain
# goes on. A restore that fails (an unpin, SMT on, cstates.sh base, the policy compare or the final hostcheck.sh) adds a
# HALT line and makes the exit 1 (4 stays 4). Investigate, report, then rm $OUT/HALT.
#
# Signals: INT or TERM end the chain through the EXIT trap's restore, which ignores further signals until it is done.
# Bash runs the trap only once the foreground command (a rung.sh, a baseline.sh) has returned, so stop the chain as a
# process group, which ends the rung too. The chain leads its own process group only when started with setsid (as
# above; nohup alone leaves it in the launching shell's group): find the group with `ps -o pgid= -p CHAIN_PID`, then
# `kill -TERM -<pgid>`.
#
# Output: "E26 <stage> <arm> ..." lines (arm "-" for the stage); a .done file per (stage, step) in $OUT, so a rerun
# skips finished steps; per part x arm $OUT/STAGE-ARM-range.json (verdict.py range). Exit 0 done, 1 a rig error or a
# failed bring-up check, 2 refused or usage, 4 halted, 6 refused: an unsealed part.
# Test hooks: E26_RUNG E26_BASELINE E26_CLASSPROBE E26_SETUP E26_JUDGE E26_VERDICT E26_HOSTCHECK E26_SMT E26_CSTATES
# E26_CSTATE E26_C1E E26_TURBO E26_CAP E26_CLOCK E26_MEASURED_DELTA E26_SLICE_STOP E26_STRESS_NG E26_TASKSET E26_MIDDUTY
# E26_GRUB_DEFAULT E26_DF E26_HOST_LIVE_TEST E26_NSCOST E26_CHRT E26_CHECK_PREDICTIONS replace the commands (command lines); E26_OUT E26_E24_OUT E26_BIN E26_RUNS
# E26_PREDICTIONS E26_ROOT E24_PROC E24_SYS E24_MANIFEST E24_STATE_DIR the paths.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGE=${1:-}
[ $# -eq 0 ] || shift
# E24's rig code: the repo's experiments/e24-density-model/rig beside this, or the rig's staged src/e24/rig
E24R=$HERE/../../e24-density-model/rig
[ -d "$E24R" ] || E24R=$HERE/../../e24/rig
SRC=${E26_SRC:-/srv/e15/src}
ROOT=${E26_ROOT:-/srv/e15}
OUT=${E26_OUT:-$ROOT/e26}
E24OUT=${E26_E24_OUT:-$ROOT/e24}
BIN=${E26_BIN:-$ROOT/bin}
RUNS=${E26_RUNS:-$ROOT/runs}
PROC=${E24_PROC:-/proc}
SYS=${E24_SYS:-/sys}
PRED=${E26_PREDICTIONS:-$HERE/../predictions.json}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
SDIR=${E24_STATE_DIR:-$(dirname "$MANIFEST")}
# Every rung goes through E24's rung-grace.sh: rung.sh, then E15's grace-end re-run (E15 metal ruling 2026-11-06, E24
# SPEC §4.1, kept by E26 SPEC §4.1): a record that failed only on grace-end cuts is re-run once at E15_GRACE_S=900, and
# the re-run counts (N<n>-<tag> becomes a symlink to N<n>-<tag>-g900; the first is kept as -g300). TA's N=192 seed 9
# (2027-01-01) failed only on such cuts and halted because the chain had called rung.sh directly.
# rung-k.sh wraps rung-grace.sh with E15 ladder.sh's unseeded rule (a record with unseeded sessions is re-run once
# with K doubled; TA's e24-sbx N=192 seed 9, 2027-01-01).
RUNG=${E26_RUNG:-bash $HERE/rung-k.sh}
BASELINE=${E26_BASELINE:-bash $SRC/e15/rig/baseline.sh}
CLASSPROBE=${E26_CLASSPROBE:-bash $SRC/e15/rig/classprobe.sh}
SETUP=${E26_SETUP:-bash $SRC/e15/rig/setup.sh}
JUDGE=${E26_JUDGE:-python3 $HERE/../analysis/judge26.py}
VERDICT=${E26_VERDICT:-python3 $HERE/../analysis/verdict.py}
HOSTCHECK=${E26_HOSTCHECK:-bash $HERE/hostcheck.sh}
SMT=${E26_SMT:-bash $HERE/smt.sh}
CSTATES=${E26_CSTATES:-bash $HERE/cstates.sh}
CSTATE=${E26_CSTATE:-bash $HERE/cstate.sh}
C1E=${E26_C1E:-bash $HERE/c1e.sh}
TURBO=${E26_TURBO:-bash $E24R/turbo.sh}
CAP=${E26_CAP:-bash $E24R/cap.sh}
CLOCK=${E26_CLOCK:-python3 $E24R/infolib.py clock}
MDELTA=${E26_MEASURED_DELTA:-python3 $SRC/e16/rig/measured_delta.py}
SLICE_STOP=${E26_SLICE_STOP:-sudo -n systemctl stop e15-host.slice}
STRESS_NG=${E26_STRESS_NG-stress-ng}
TASKSET=${E26_TASKSET:-taskset}
CHRT=${E26_CHRT:-chrt}
CHECKP=${E26_CHECK_PREDICTIONS:-python3 $HERE/../analysis/check_predictions.py}
MIDDUTY=${E26_MIDDUTY:-bash $HERE/../extract/midduty.sh}
GRUB_DEFAULT=${E26_GRUB_DEFAULT:-}
KERNEL=${E26_KERNEL:-$(uname -r)}
DF=${E26_DF:-df -P}
PINCHECK=${E26_PINCHECK:-} # rung.sh's own pin check (lib.sh e15_pin_bad) for the X1 dry run (ruling R24); see pincheck
# the host arm's per-Exec unshare -m cost with 500 overlays mounted (nscost.sh, as root; review 5106278067's follow-up)
NSCOST=${E26_NSCOST:-sudo -n env E24_MANIFEST=$MANIFEST E26_NSCOST_DIR=$ROOT/e26/nscost bash $HERE/nscost.sh 500}
HOST_LIVE_TEST=${E26_HOST_LIVE_TEST:-sudo -n env E26_LIVE_ROOTFS=$ROOT/e26/rootfs bash $HERE/tests/host.test.sh}
CL="python3 $E24R/chainlib.py"
C26="python3 $HERE/chain26.py"
PIN_KHZ=2700000 # SPEC §6.1, §6.3: turbo.sh pin 2700000 (points.sh's E15_P_PIN_KHZ at the pinned points)
PIN_STATE=$SDIR/e24-pin.prev
SMT_STATE=$SDIR/e26-smt.prev
CST_STATE=$SDIR/e26-cstates.prev
ARMS3=(e24-resident e24-sbx e24-lease)
LADDER_TA=(160 192 256 320)
LADDER_TC=(512 768 1024 1280)
LADDER_H=(128 160 192 224 256 288 320 384 448 512)
LADDER_D=(256 320 384 448 512 640 768 1024)
LADDER_CP=(768 1024 1280 1536 1792 2048 2560 3072)
X1_OFF=(384:1 448:1 448:2 448:3 512:1) # SPEC §6.3: seeds 1-3 at 448, seed 1 elsewhere
X1_ON=(448:1 448:2 448:3 512:1)
X2_RUNS=(1024:1 1024:2) # SPEC §6.4
X2_SETTINGS=(base deep shallow)
SMOKE_N=3072
BINS=("$BIN/microvm-worker-e24" "$BIN/null-responder-e24" "$BIN/e15-driver-e24" "$BIN/e26-worker")
export E26=1 E24=1 E15_HOST_PROFILE=fresh-metal E24_MANIFEST="$MANIFEST" E24_STATE_DIR="$SDIR"
unset E15_TAG E15_SEED E15_WARMUP_S E15_WINDOW_S E15_SPREAD_S E15_GRACE_S E15_K_MULT E15_LADDER_RUNGS E15_LADDER_TAG \
  E15_RUNG E15_MAX_SESSIONS E15_START_ZERO E15_WS_DELTA_MB E15_PROBE_TAG

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "E26 $STAGE $*"; }
refuse() {
  say "$1 REFUSED: ${*:2}"
  exit 2
}
usage() {
  echo "usage: chain.sh bringup|TA|H|X1|anchor|TC|X2|D|Cp-smoke|Cp [ARM...]" >&2
  exit 2
}

case "$STAGE" in
bringup) HOST=full STAGE_ARMS=() ;;
TA) HOST=full STAGE_ARMS=("${ARMS3[@]}") ;;
H) HOST=full STAGE_ARMS=(e26-host) ;;
X1 | anchor) HOST=full STAGE_ARMS=(e24-resident) ;;
TC | D | Cp) HOST=capped STAGE_ARMS=("${ARMS3[@]}") ;;
X2) HOST=capped STAGE_ARMS=(e24-sbx e24-resident) ;;
Cp-smoke) HOST=capped STAGE_ARMS=(e24-resident e24-sbx) ;;
*) usage ;;
esac
ARMS=("$@")
[ $# -gt 0 ] || ARMS=("${STAGE_ARMS[@]}")
for a in "${ARMS[@]}"; do
  case " ${STAGE_ARMS[*]} " in *" $a "*) ;; *)
    echo "chain.sh: stage $STAGE runs ${STAGE_ARMS[*]:-no arm}, not '$a'" >&2
    usage
    ;;
  esac
done
mkdir -p "$OUT"

# --- guards (exit 2 or 6, before anything runs) ------------------------------------------------------------------
[ ! -e "$OUT/HALT" ] || refuse - "HALT present ($(tr '\n' ';' <"$OUT/HALT")): investigate, report, then rm $OUT/HALT"
hc=$($HOSTCHECK shipped 2>&1) || refuse - "the host is not as shipped (hostcheck.sh: $(echo "$hc" | tr '\n' ' ')):" \
  "a stage that failed half-way left it changed; restore it by hand from the manifest first"
say "- $hc"
mem_kb() { awk -v k="$1:" '$1 == k && $2 ~ /^[0-9]+$/ { print $2; exit }' "$PROC/meminfo" 2>/dev/null; }
total=$(mem_kb MemTotal)
[ -n "$total" ] || refuse - "no parseable MemTotal in $PROC/meminfo"
if [ "$HOST" = full ]; then
  [ "$total" -gt $((300 * 1048576)) ] || refuse - "the full host needs MemTotal > 300 GiB, this one has $((total / 1048576)) GiB"
else
  capout=$($CAP verify 2>&1) || refuse - "cap.sh verify failed: the capped host is not booted: $(echo "$capout" | tr '\n' ' ')"
fi
if [ "$STAGE" != bringup ]; then
  [ -f "$OUT/binaries.sha256" ] || refuse - "no $OUT/binaries.sha256 (chain.sh bringup writes it last)"
  bad=$($CL sha-check "$OUT/binaries.sha256") || refuse - "binaries changed since bring-up: $(echo "$bad" | tr '\n' ' ')"
fi
# sealed KEY: predictions.json's KEY is true (chainlib.py sealed: false or missing is not sealed).
sealed() { $CL sealed "$PRED" "$1"; }
unsealed() {
  say "- REFUSED: predictions.json ($PRED) is not \"$1\": true: the part's measured rungs wait for its seal (SPEC §10)"
  exit 6
}
case "$STAGE" in
TA | H | X1) for k in m_sealed full_sealed; do sealed "$k" || unsealed "$k"; done ;; # H's h_sealed: below
TC | X2 | D) for k in m_sealed capped_sealed; do sealed "$k" || unsealed "$k"; done ;; # D's d_sealed: below
Cp | anchor | Cp-smoke) sealed m_sealed || unsealed m_sealed ;; # Cp's cprime_sealed: after the calibrations, below
esac
# the whole file, as check_predictions.py checks it before a seal: a sealed M whose file changed since, or a sealed
# flag over a missing value, refuses every stage that reads the file
if [ "$STAGE" != bringup ]; then
  cpo=$($CHECKP "$PRED" 2>&1) || {
    say "- REFUSED: check_predictions.py $PRED does not pass: $(grep -v -e ': valid$' -e ': [0-9]* error(s)$' <<<"$cpo" | head -4 | tr '\n' ';')" \
      "(a sealed file must stay valid: SPEC §10)"
    exit 6
  }
fi
# e24_live POINT ARM WANT: E24's chain marks the calibration it last wrote; a reused one must be the host's.
e24_live() {
  local got
  got=$(cat "$E24OUT/baseline-$1-$2.live" 2>/dev/null || echo none)
  [ "$got" = "$3" ] && [ -f "$RUNS/$1/$2/N1/baseline.json" ] ||
    refuse "$2" "E24's live $1 N = 1 calibration is '$got' (want '$3', $E24OUT/baseline-$1-$2.live) or" \
      "$RUNS/$1/$2/N1/baseline.json is missing: this stage reuses it (SPEC §6.5); a ruling is needed"
}
case "$STAGE" in
TA) for a in "${ARMS[@]}"; do e24_live default "$a" full; done ;;
TC | X2) for a in "${ARMS[@]}"; do e24_live lowduty "$a" capped; done ;;
X1) e24_live pin2700 e24-resident pinned ;;
esac

# --- halts ---------------------------------------------------------------------------------------------------------
# halt WHO RC WHY...: $OUT/HALT, the HALT line, exit RC (1 a rig error, 4 any other signature).
halt() {
  local who=$1 rc=$2
  shift 2
  echo "$STAGE $who $(utc) $*" >>"$OUT/HALT"
  say "$who HALT $* (investigate, report, then rm $OUT/HALT)"
  exit "$rc"
}
rig_error() {
  local who=$1
  shift
  halt "$who" 1 "RIG_ERROR $*"
}

# --- switches, each restored by the EXIT trap -----------------------------------------------------------------------
PINNED=0 SMT_OFF=0 CST_SET=0 SWITCHED=0
BURN=()
SNAP=$OUT/$STAGE-policies.shipped
SNAP_TAKEN=0
SWLOG=$OUT/$STAGE-switches.log
# BRINGUP_SNAP: the shipped policies as bring-up found them, the reference every stage starts from (a drift
# hostcheck.sh cannot see, such as a lowered max, or a raised min with min != max, must not pass into a stage; review
# 5106278065). Every stage after bringup takes its snapshot once, after the guards and before any switch.
BRINGUP_SNAP=$OUT/bringup-policies.shipped
# snapshot: this stage's snapshot of every cpufreq policy's scaling_min_freq/scaling_max_freq (the restore's
# reference), checked against bring-up's: a difference, or no bring-up snapshot, refuses the stage (exit 2) before
# any switch. Bring-up writes BRINGUP_SNAP the first time; a rerun of bring-up checks against it like any stage.
snapshot() {
  $C26 policies "$SYS" >"$SNAP.new" && [ -s "$SNAP.new" ] || rig_error - "no cpufreq policy snapshot ($SNAP)"
  if [ "$STAGE" = bringup ] && [ ! -f "$BRINGUP_SNAP" ]; then
    mv "$SNAP.new" "$BRINGUP_SNAP"
  else
    local d
    [ -f "$BRINGUP_SNAP" ] || refuse - "no $BRINGUP_SNAP (chain.sh bringup writes the shipped cpufreq policies)"
    d=$(diff "$BRINGUP_SNAP" "$SNAP.new" 2>&1) || refuse - "the cpufreq policies differ from bring-up's" \
      "($BRINGUP_SNAP): $(grep '^[<>]' <<<"$d" | head -8 | tr '\n' ' ')- the host drifted; restore it by hand first"
    mv "$SNAP.new" "$SNAP"
  fi
  SNAP_TAKEN=1
  say "- policies: $(wc -l <"$SNAP" | tr -d ' ') cpufreq policies' scaling_min_freq/scaling_max_freq snapshot ($SNAP)," \
    "as bring-up's"
}
# policy_check WHAT: every cpufreq policy back at the snapshot's values (all of them, not only min = max).
policy_check() {
  [ "$SNAP_TAKEN" = 1 ] || return 0
  local diff
  if diff=$(diff "$SNAP" <($C26 policies "$SYS") 2>&1); then
    say "- POLICIES $1: all $(wc -l <"$SNAP" | tr -d ' ') back at the snapshot"
    return 0
  fi
  say "- POLICIES $1 MISMATCH against $SNAP: $(grep '^[<>]' <<<"$diff" | head -8 | tr '\n' ' ')"
  return 1
}
# need_pin WHO: every online cpufreq policy (offline ones skipped, as turbo.sh pin skips them) pinned, else a rig error.
need_pin() {
  local p
  p=$($C26 pinned "$SYS" "$PIN_KHZ" 2>&1) || rig_error "$1" "not pinned ($p): nothing run"
}
pin_on() {
  PINNED=1 SWITCHED=1
  $TURBO pin "$PIN_KHZ" >>"$SWLOG" 2>&1 || rig_error - "turbo.sh pin $PIN_KHZ failed ($SWLOG)"
  need_pin -
  say "- PIN $PIN_KHZ kHz"
}
# The restores (unpin, smt_on, cst_base) clear their flag only once their helper has succeeded (review 5106278061): a
# helper cut short (the process group's TERM while it runs) leaves the flag set, so on_exit runs it again. Each helper
# is idempotent from its record file.
unpin() {
  [ "$PINNED" = 1 ] || return 0
  [ -f "$PIN_STATE" ] || { # a pin that failed before its record changed nothing
    PINNED=0
    return 0
  }
  $TURBO unpin >>"$SWLOG" 2>&1 || {
    say "- PIN turbo.sh unpin FAILED ($SWLOG): restore by hand"
    return 1
  }
  PINNED=0
  say "- UNPIN"
}
smt_off() {
  SMT_OFF=1 SWITCHED=1
  $SMT off >>"$SWLOG" 2>&1 || rig_error - "smt.sh off failed ($SWLOG)"
  say "- SMT off"
}
smt_on() {
  [ "$SMT_OFF" = 1 ] || return 0
  [ -f "$SMT_STATE" ] || {
    SMT_OFF=0
    return 0
  }
  $SMT on >>"$SWLOG" 2>&1 || {
    say "- SMT smt.sh on FAILED ($SWLOG): restore by hand"
    return 1
  }
  SMT_OFF=0
  say "- SMT on"
}
cst_set() {
  CST_SET=1 SWITCHED=1
  $CSTATES "$1" >>"$SWLOG" 2>&1 || rig_error - "cstates.sh $1 failed ($SWLOG)"
  say "- CSTATES $1"
}
cst_base() {
  [ "$CST_SET" = 1 ] || return 0
  [ -f "$CST_STATE" ] || {
    CST_SET=0
    return 0
  }
  $CSTATES base >>"$SWLOG" 2>&1 || {
    say "- CSTATES cstates.sh base FAILED ($SWLOG): restore by hand"
    return 1
  }
  CST_SET=0
  say "- CSTATES base"
}
burn_stop() {
  [ ${#BURN[@]} -gt 0 ] || return 0
  kill "${BURN[@]}" 2>/dev/null
  wait "${BURN[@]}" 2>/dev/null
  say "- BURNERS stopped (${#BURN[@]})"
  BURN=()
}
# shellcheck disable=SC2329 # the EXIT trap
on_exit() {
  local st=$? ok=1
  trap - EXIT
  trap '' INT TERM # a second signal must not cut the restore short
  burn_stop
  cst_base || ok=0
  unpin || ok=0 # SPEC §6.3: unpin, then SMT on
  smt_on || ok=0
  policy_check restore || ok=0
  if [ "$SWITCHED" = 1 ]; then
    local h
    h=$($HOSTCHECK shipped 2>&1) || {
      say "- RESTORE hostcheck.sh: $(echo "$h" | tr '\n' ' ')"
      ok=0
    }
  fi
  if [ "$ok" = 0 ]; then
    echo "$STAGE - $(utc) RESTORE FAILED: the host is left changed; restore it by hand from the manifest" >>"$OUT/HALT"
    say "- HALT RESTORE FAILED (the host is left changed; see the manifest, then rm $OUT/HALT)"
    [ "$st" = 4 ] || st=1
  fi
  exit "$st"
}
trap on_exit EXIT
trap 'exit 1' INT TERM

# --- steps -----------------------------------------------------------------------------------------------------------
is_done() { [ -f "$OUT/$STAGE-$1.done" ]; }
mark_done() { utc >"$OUT/$STAGE-$1.done"; }
# step LABEL KEY CMD...: CMD once, its output in $OUT/STAGE-KEY.log; skipped when done. 0 or CMD's exit.
step() {
  local label=$1 key=$2 st=0 log=$OUT/$STAGE-$2.log
  shift 2
  if is_done "$key"; then
    say "$label SKIP (done $(cat "$OUT/$STAGE-$key.done"))"
    return 0
  fi
  say "$label START $(utc) log $log"
  "$@" >"$log" 2>&1 || st=$?
  if [ "$st" = 0 ]; then
    mark_done "$key"
    say "$label OK $(utc)"
  else
    say "$label FAILED exit $st (log $log: $(tail -1 "$log"))"
  fi
  return "$st"
}
delta() {
  local f=$OUT/delta-$STAGE-$1
  if [ -s "$f" ]; then cat "$f"; else echo "${E26_WS_DELTA0_MB:-4}"; fi
}
note_delta() {
  local d
  if d=$($MDELTA "$2" 2>/dev/null) && [[ "$d" =~ ^[0-9]+$ ]] && [ "$d" -gt 0 ]; then
    echo "$d" >"$OUT/delta-$STAGE-$1"
  fi
  return 0
}
slice_stop() { $SLICE_STOP >>"$OUT/$STAGE-slice.log" 2>&1 || rig_error "$1" "e15-host.slice stop failed ($OUT/$STAGE-slice.log)"; }

# rung settings, set by each stage before its rungs
CLOCK_ON=0    # infolib.py clock after each rung, halting below 98% of the pin
MEASURED=1    # 0: the Cp smoke (a none label or a low clock is reported, not a halt)
MANIP=base    # X2's setting: deep and shallow get the manipulation check
BASE_KHZ=""

# dtag TAG KIND SEED: the E15_TAG of a rung directory N<n>[-TAG][-KIND][-s<seed>] (verdict.py's layout, seed 1 bare).
dtag() {
  local t=$1
  [ -z "$2" ] || t=${t:+$t-}$2
  [ "$3" = 1 ] || t=${t:+$t-}s$3
  echo "$t"
}
# clock_read DIR: E24's clock check (infolib.py clock) on DIR into CLK ("MHZ ok|low"); 1 with CLK the reason when DIR
# has no busy clock.
CLK=""
clock_read() {
  CLK=$($CLOCK "$1" "$BASE_KHZ" "$PIN_KHZ" "$1.clock.json" 2>&1) && [[ "$CLK" =~ ^[0-9.]+\ (ok|low)$ ]] && return 0
  CLK=$(tail -1 <<<"$CLK")
  return 1
}
# dname N ETAG: the rung directory's name.
dname() { echo "N$1${2:+-$2}"; }
# run_rung POINT ARM N SEED WARMUP KMULT ETAG: one rung, judged and checked; returns only when every check passed.
run_rung() {
  local point=$1 arm=$2 n=$3 seed=$4 wu=$5 km=$6 etag=$7 rc=0 dl res holds label
  local dir=$RUNS/$point/$arm/N$n${etag:+-$etag} who="$2 N=$3 seed=$4${7:+ tag=$7}"
  local log=$OUT/$STAGE-$arm-N$n${etag:+-$etag}.log
  [ ! -f "$dir/record.json" ] || rig_error "$who" "$dir already has its record.json: asked to run it again"
  [ "$PINNED" != 1 ] || need_pin "$who"
  [ "$arm" != e26-host ] || slice_stop "$who"
  [ "$STAGE" != X2 ] || {
    echo "$(utc) $who" >>"$OUT/X2-$MANIP-c1e.log"
    $C1E status >>"$OUT/X2-$MANIP-c1e.log" 2>&1 || rig_error "$who" "c1e.sh status failed ($OUT/X2-$MANIP-c1e.log)"
  }
  dl=$(delta "$arm")
  local envs=(E15_SEED="$seed" E15_WARMUP_S="$wu" E15_WS_DELTA_MB="$dl")
  [ -z "$etag" ] || envs+=(E15_TAG="$etag")
  [ "$km" = 1 ] || envs+=(E15_K_MULT="$km")
  say "$who START $(utc) warm-up ${wu}s K x$km delta=${dl}MiB log $log"
  env "${envs[@]}" $RUNG "$arm" "$n" "$point" >"$log" 2>&1 || rc=$?
  [ "$arm" != e26-host ] || slice_stop "$who"
  case "$rc" in
  0) ;;
  4) rig_error "$who" "rung.sh exit 4 (e26-host's banner check refused the rung; $log)" ;;
  *) rig_error "$who" "rung.sh exit $rc ($log: $(tail -1 "$log"))" ;;
  esac
  $JUDGE "$dir" "$arm" >>"$log" 2>&1 || rig_error "$who" "judge26.py exit on $dir ($log: $(tail -1 "$log"))"
  note_delta "$arm" "$dir"
  if [ "$CLOCK_ON" = 1 ]; then
    clock_read "$dir" || rig_error "$who" "no busy clock for $dir ($CLK)"
    say "$who clock ${CLK% *} MHz ${CLK#* }"
    [ "${CLK#* }" = ok ] || [ "$MEASURED" = 0 ] ||
      halt "$arm" 4 "clock N=$n seed=$seed ${CLK% *} MHz, below 98% of the pin $((PIN_KHZ / 1000)) MHz ($dir.clock.json)"
  fi
  if [ "$MANIP" != base ]; then
    local mrc=0 m
    m=$($C26 manip "$MANIP" "$dir" "$dir.manip.json" 2>&1) || mrc=$?
    case "$mrc" in
    0) say "$who manipulation $MANIP $m" ;;
    1) halt "$arm" 4 "manipulation check $MANIP N=$n seed=$seed: $m ($dir.manip.json)" ;;
    *) rig_error "$who" "manipulation check: $(tail -1 <<<"$m")" ;;
    esac
  fi
  res=$($C26 verdict "$dir" 2>&1) || rig_error "$who" "$(tail -1 <<<"$res")"
  holds=${res% *} label=${res#* }
  say "$who DONE $(utc) holds=$holds label=$label"
  # A record that does not count (its footprint-drift repeat is due: verdict.py's R13) is not judged on its label: the
  # repeat's record is (TA's N=192 seed 9, 2027-01-01, halted here on a record that did not count).
  local counts
  counts=$($C26 counts "$dir" 2>&1) || rig_error "$who" "$(tail -1 <<<"$counts")"
  if [ "$counts" != yes ]; then
    say "$who not counted ($counts): verdict.py asks for its repeat"
    return 0
  fi
  if [ "$holds" = false ] && [ "$label" = none ] && [ "$MEASURED" = 1 ]; then
    local ack=$OUT/none-ack-$STAGE-$arm
    [ -e "$ack" ] || halt "$arm" 4 "none N=$n seed=$seed: no host resource ran out (to go on past later ones, write the reason to $ack)"
    say "$who none ACKED ($(head -1 "$ack"))"
  fi
}

# action PART ARM RUNDIR TAG START LADDER...: verdict.py next's action into A_DO A_N A_SEED A_TAG A_WX A_KX A_WHY (in
# this shell, so a rig error here halts the chain).
A_DO="" A_N="" A_SEED="" A_TAG="" A_WX="" A_KX="" A_WHY=""
action() {
  local part=$1 arm=$2 rd=$3 tag=$4 start=$5 json vrc=0 line
  shift 5
  mkdir -p "$rd"
  json=$($VERDICT next "$part" "$arm" "$rd" --start "$start" ${tag:+--tag "$tag"} "$@" 2>"$OUT/$STAGE-$arm-verdict.err") ||
    vrc=$?
  [ "$vrc" = 0 ] || rig_error "$arm" "verdict.py next exit $vrc: $(tail -1 "$OUT/$STAGE-$arm-verdict.err")"
  line=$($C26 act "$json" 2>&1) || rig_error "$arm" "verdict.py next printed no action: $json"
  read -r A_DO A_N A_SEED A_TAG A_WX A_KX A_WHY <<<"$line"
}
# do_rerun POINT ARM WU KM TAG N SEED KIND WX KX: verdict.py's rerun (its age check -w2, its drift repeat -repeat).
do_rerun() {
  local wx=$9 kx=${10}
  [[ "$wx" =~ ^[0-9]+$ ]] || rig_error "$2" "verdict.py rerun without warmup_x"
  [ "$kx" != - ] || kx=1
  say "$2 N=$6 seed=$7 RERUN $8 (verdict.py: warm-up x$wx, K x$kx)"
  run_rung "$1" "$2" "$6" "$7" $(($3 * wx)) $(($4 * kx)) "$(dtag "$5" "$8" "$7")"
}
# climb PART POINT ARM WARMUP KMULT TAG START LADDER...: one part x arm, as verdict.py next decides, into
# $OUT/STAGE-ARM-range.json.
climb() {
  local part=$1 point=$2 arm=$3 wu=$4 km=$5 tag=$6 start=$7
  shift 7
  local rd=$RUNS/$point/$arm
  if is_done "$arm"; then
    say "$arm SKIP (done $(cat "$OUT/$STAGE-$arm.done"))"
    return 0
  fi
  say "$arm START $(utc) part $part point $point start N=$start warm-up ${wu}s"
  while :; do
    action "$part" "$arm" "$rd" "$tag" "$start" "$@"
    case "$A_DO" in
    stop) break ;;
    halt) halt "$arm" 4 "verdict.py: $A_WHY (N=$A_N seed=$A_SEED)" ;;
    rung | seed) run_rung "$point" "$arm" "$A_N" "$A_SEED" "$wu" "$km" "$(dtag "$tag" "" "$A_SEED")" ;;
    rerun) do_rerun "$point" "$arm" "$wu" "$km" "$tag" "$A_N" "$A_SEED" "$A_TAG" "$A_WX" "$A_KX" ;;
    *) rig_error "$arm" "verdict.py next: unknown action '$A_DO'" ;;
    esac
  done
  $VERDICT range "$part" "$arm" "$rd" --start "$start" ${tag:+--tag "$tag"} "$@" >"$OUT/$STAGE-$arm-range.json" \
    2>"$OUT/$STAGE-$arm-verdict.err" || rig_error "$arm" "verdict.py range: $(tail -1 "$OUT/$STAGE-$arm-verdict.err")"
  mark_done "$arm"
  say "$arm DONE $(utc) range $(cat "$OUT/$STAGE-$arm-range.json") (stop: $A_WHY)"
}
# fixed PART POINT ARM WARMUP KMULT TAG N:SEED...: SPEC's fixed runs (X1, X2), verdict.py's reruns and halts first.
fixed() {
  local part=$1 point=$2 arm=$3 wu=$4 km=$5 tag=$6 r left ns
  shift 6
  local rd=$RUNS/$point/$arm key=$arm-$tag
  if is_done "$key"; then
    say "$arm $tag SKIP (done $(cat "$OUT/$STAGE-$key.done"))"
    return 0
  fi
  ns=$(printf '%s\n' "$@" | cut -d: -f1 | sort -nu | tr '\n' ' ')
  say "$arm $tag START $(utc) part $part point $point runs $* warm-up ${wu}s"
  while :; do
    action "$part" "$arm" "$rd" "$tag" "${ns%% *}" $ns
    case "$A_DO" in
    halt) halt "$arm" 4 "verdict.py: $A_WHY (N=$A_N seed=$A_SEED)" ;;
    rerun)
      do_rerun "$point" "$arm" "$wu" "$km" "$tag" "$A_N" "$A_SEED" "$A_TAG" "$A_WX" "$A_KX"
      continue
      ;;
    esac
    left=""
    for r in "$@"; do
      [ -f "$rd/$(dname "${r%:*}" "$(dtag "$tag" "" "${r#*:}")")/record.json" ] || {
        left=$r
        break
      }
    done
    [ -n "$left" ] || break
    run_rung "$point" "$arm" "${left%:*}" "${left#*:}" "$wu" "$km" "$(dtag "$tag" "" "${left#*:}")"
  done
  $VERDICT range "$part" "$arm" "$rd" ${tag:+--tag "$tag"} $ns >"$OUT/$STAGE-$arm-$tag-range.json" \
    2>"$OUT/$STAGE-$arm-verdict.err" || rig_error "$arm" "verdict.py range: $(tail -1 "$OUT/$STAGE-$arm-verdict.err")"
  mark_done "$key"
  say "$arm $tag DONE $(utc) range $(cat "$OUT/$STAGE-$arm-$tag-range.json")"
}
# start_rung PART ARM LADDER...: START, two rungs below predictions.json's cells[PART][ARM].range (chainlib.py
# start), in this shell (a refusal here stops the chain).
START=""
start_rung() {
  START=$($CL start "$PRED" "$@" 2>>"$OUT/$STAGE-start.err") ||
    refuse "$2" "no start rung from $PRED (cells.$1.$2.range on the ladder: $(tail -1 "$OUT/$STAGE-start.err"))"
}
# shellcheck disable=SC2329 # calibrate runs through step "$@"
# cal POINT ARM LIVE: baseline.sh POINT ARM, every seed and probe guard-checked, a copy in $OUT, then marked live.
cal() {
  local d dirs
  rm -f "$OUT/baseline-$1-$2.live"
  $BASELINE "$1" "$2" || return
  dirs=$($CL cal-dirs "$RUNS/$1/$2/N1/baseline.json" "$RUNS/$1/$2") || return 1
  for d in $dirs; do $JUDGE "$d" "$2" --guard-only || return 1; done
  # At the pin (X1's pin2700-smtoff, C′'s lowduty-pin2700): every calibration run's busy clock (E24's check). A run
  # with no perf row inside its window (a probe shorter than perfsample.sh's first 60 s sample) is noted, not a rig
  # error; none at all is. Below 98% of the pin: exit 4 (calibrate halts), nothing marked live.
  if [ "$PINNED" = 1 ]; then
    local nclk=0
    for d in $dirs; do
      if clock_read "$d"; then
        nclk=$((nclk + 1))
        echo "clock $d ${CLK% *} MHz ${CLK#* }"
        [ "${CLK#* }" = ok ] || {
          echo "chain.sh: CLOCK_LOW $d ${CLK% *} MHz, below 98% of the pin $((PIN_KHZ / 1000)) MHz"
          return 4
        }
      else
        echo "clock $d none ($CLK)"
      fi
    done
    [ "$nclk" -gt 0 ] || {
      echo "chain.sh: no calibration run of $1 $2 has a busy clock"
      return 1
    }
  fi
  cp -p "$RUNS/$1/$2/N1/baseline.json" "$OUT/$STAGE-$1-$2-baseline.json" && echo "$3" >"$OUT/baseline-$1-$2.live"
}
# calibrate POINT ARM LIVE: cal unless the live marker already says LIVE (Cp-smoke's and Cp's are shared).
calibrate() {
  local got
  got=$(cat "$OUT/baseline-$1-$2.live" 2>/dev/null || true)
  if [ "$got" = "$3" ] && [ -f "$RUNS/$1/$2/N1/baseline.json" ]; then
    say "$2 $1 calibration SKIP (live $3)"
    return 0
  fi
  [ "$PINNED" != 1 ] || need_pin "$2 $1 calibration"
  # e15-host.slice: stopped around the whole calibration, not each of its N = 1 rungs: baseline.sh runs rung.sh, whose
  # stop_rung_units (lib.sh, E26=1) stops the slice at every rung's end, so no Exec outlives one calibration rung.
  [ "$2" != e26-host ] || slice_stop "$2 calibration"
  local st=0
  step "$2 $1 calibration ($3)" "cal-$1-$2" cal "$1" "$2" "$3" || st=$?
  [ "$2" != e26-host ] || slice_stop "$2 calibration"
  [ "$st" != 4 ] || halt "$2" 4 "clock in the $1 calibration: $(grep -m1 '^chain.sh: CLOCK_LOW' "$OUT/$STAGE-cal-$1-$2.log" | cut -c21-)"
  [ "$st" = 0 ] || rig_error "$2" "the $1 calibration failed ($OUT/$STAGE-cal-$1-$2.log)"
}
# check_rung POINT ARM TAG GATE: SPEC §6.5's N = 1 check rung (classprobe.sh under E15_PROBE_TAG=TAG-check: runs
# N1-TAG-check-<class>), each probe guard-checked, then chain26.py n1check against the live calibration. GATE 1: beyond
# the threshold halts; 0: reported (X2's deep and shallow).
check_rung() {
  local point=$1 arm=$2 tag=$3 gate=$4 key=check-$2-$3 probes d crc=0 c
  local log=$OUT/$STAGE-$key.log out=$OUT/$STAGE-$arm-$tag-n1check.json
  if is_done "$key"; then
    say "$arm $tag N=1 check SKIP (done $(cat "$OUT/$STAGE-$key.done"))"
    return 0
  fi
  [ "$PINNED" != 1 ] || need_pin "$arm $tag N=1 check"
  say "$arm $tag N=1 check START $(utc) log $log"
  probes=$(env E15_PROBE_TAG="$tag-check" $CLASSPROBE "$point" "$arm" 2>"$log") ||
    rig_error "$arm" "classprobe.sh $point $arm (check rung) failed ($log)"
  [ -n "$probes" ] || rig_error "$arm" "classprobe.sh printed no probe run ($log)"
  for d in $probes; do $JUDGE "$d" "$arm" --guard-only >>"$log" 2>&1 || rig_error "$arm" "judge26.py --guard-only on $d ($log)"; done
  # shellcheck disable=SC2046 # one probe dir per word
  c=$($C26 n1check --baseline "$RUNS/$point/$arm/N1/baseline.json" --pred "$PRED" --point "$point" --arm "$arm" \
    --out "$out" $([ "$gate" = 1 ] || echo --info) $probes 2>&1) || crc=$?
  case "$crc" in
  0) say "$arm $tag N=1 check $(tail -1 <<<"$c")" ;;
  1) halt "$arm" 4 "N=1 check beyond its threshold: $(tr '\n' ';' <<<"$c") ($out)" ;;
  *) rig_error "$arm" "N=1 check: $(tail -1 <<<"$c")" ;;
  esac
  mark_done "$key"
}
base_khz() {
  BASE_KHZ=$(cat "$SYS/devices/system/cpu/cpu0/cpufreq/base_frequency" 2>/dev/null)
  [[ "$BASE_KHZ" =~ ^[1-9][0-9]*$ ]] || rig_error - "no base_frequency in $SYS/devices/system/cpu/cpu0/cpufreq ('$BASE_KHZ'): the clock check needs it"
}
resident_wu() { if [ "$1" = e24-resident ]; then echo 7200; else echo 3600; fi; } # SPEC §6.1, §6.6

# --- bring-up checks ----------------------------------------------------------------------------------------------
# shellcheck disable=SC2329 # the bring-up checks run through step "$@"
# kernel_hold: E24 holds the kernel through GRUB's default (/etc/default/grub.d/98-e24-kernel-hold.cfg, E24's manifest
# 2026-12-24), not an apt hold: unattended-upgrades installs newer kernels, which are never booted. So the check is that
# the default entry grub.cfg boots names the running kernel, so the cap reboot comes back on it (SPEC §12).
# shellcheck disable=SC2329
grub_default() {
  if [ -n "$GRUB_DEFAULT" ]; then $GRUB_DEFAULT; else sudo -n grep -m1 -E '^[[:space:]]*set default="[^$]' /boot/grub/grub.cfg; fi
}
# shellcheck disable=SC2329
kernel_hold() {
  local d
  d=$(grub_default) || return 1
  echo "$d"
  grep -qF "gnulinux-$KERNEL-" <<<"$d" || {
    echo "chain.sh: GRUB's default entry does not name the running kernel $KERNEL: the kernel hold is off"
    return 1
  }
}
# shellcheck disable=SC2329
host_live() {
  local o rc=0
  o=$($HOST_LIVE_TEST 2>&1) || rc=$?
  echo "$o"
  [ "$rc" = 0 ] || return 1
  ! grep -q '^  skip: host wrapper' <<<"$o" || {
    echo "chain.sh: the live host-wrapper checks were skipped (root, E26_LIVE_ROOTFS and the netns needed)"
    return 1
  }
}
# shellcheck disable=SC2329 # called from x1_dry, which runs through step "$@"
# pincheck KHZ: lib.sh's e15_pin_bad (rung.sh's pin check) on this host, E26=1: prints the policies it refuses.
pincheck() {
  if [ -n "$PINCHECK" ]; then
    E15_SYS=$SYS E26=1 $PINCHECK "$1"
  else
    # shellcheck disable=SC2016 # the inner script's own arguments
    E15_SYS=$SYS E26=1 bash -c '. "$1/lib.sh" && e15_pin_bad "$2"' _ "$SRC/e15/rig" "$1"
  fi
}
# shellcheck disable=SC2329
x1_dry() {
  smt_off
  pin_on
  echo "online: $(awk '{ n += ($2 != "-") } END { print n " of " NR }' <($C26 policies "$SYS")) cpufreq policies readable"
  # rung.sh's own pin check against the SMT-off, pinned host (ruling R24). infolib's occupancy with unpaired
  # thread_siblings_list is covered by Task 5's unit tests (sample.sh), not run here.
  local bad
  bad=$(pincheck "$PIN_KHZ" 2>&1) || {
    echo "chain.sh: rung.sh's pin check could not run: $bad"
    return 1
  }
  [ -z "$bad" ] || {
    echo "chain.sh: rung.sh's pin check refuses the SMT-off pinned host:$bad"
    return 1
  }
  echo "rung.sh's pin check: pinned (SMT off)"
  $TURBO status || return 1
  unpin || return 1
  smt_on || return 1
  policy_check "X1 dry run" || return 1
}
# shellcheck disable=SC2329
cpuidle_dry() {
  local s d
  for s in deep shallow; do
    d=$OUT/bringup-cpuidle-$s
    rm -rf "$d"
    cst_set "$s"
    $CSTATE start "$d" 60 || return 1 # timing: a 60 s idle window, the residency counters' bring-up check (SPEC §8)
    $C26 manip "$s" "$d" "$d.manip.json" || return 1
    cst_base || return 1
  done
}
# shellcheck disable=SC2329
# overlay_index: the overlay module's index parameter, recorded (review 5106278067). The host arm mounts one overlay
# per key host-wide, so no two mounts share an upper whatever it is; the record says which the rig ran with.
overlay_index() {
  local f=$SYS/module/overlay/parameters/index
  if [ -r "$f" ]; then
    echo "overlay index=$(cat "$f") ($f)"
  else
    echo "overlay index: no $f (the overlay module not loaded)"
  fi
}
# shellcheck disable=SC2329
midduty() {
  if [ -f "$ROOT/corpora/midduty/band.json" ]; then
    echo "midduty: already extracted"
  else
    $MIDDUTY || return 1
  fi
  cat "$ROOT/corpora/midduty/band.json"
}
# cpu_expand LIST: a sysfs CPU list (0,48 or 0-1) one CPU per line; cpu_ranges: sorted CPUs on stdin as such a list.
cpu_expand() {
  local p
  for p in ${1//,/ }; do
    if [[ "$p" == *-* ]]; then seq "${p%-*}" "${p#*-}"; else echo "$p"; fi
  done
}
cpu_ranges() { awk 'NR == 1 { s = p = $1; next } $1 == p + 1 { p = $1; next } { printf "%s%s,", s, (s == p ? "" : "-" p); s = p = $1 } END { printf "%s%s\n", s, (s == p ? "" : "-" p) }'; }
burner_kind() {
  if [ -n "$STRESS_NG" ] && command -v "${STRESS_NG%% *}" >/dev/null 2>&1; then echo stress-ng; else echo taskset; fi
}
# shellcheck disable=SC2329
burner_record() { burner_kind | tee "$OUT/anchor-burner.txt"; }

# --- the stages ----------------------------------------------------------------------------------------------------
# Every stage after bringup compares the cpufreq policies with bring-up's snapshot first, after the guards and before
# any switch (review 5106278065): read-only, it refuses (exit 2) a host that drifted. Bring-up takes its own snapshot
# after setup.sh and the live tests, below.
[ "$STAGE" = bringup ] || snapshot
rc=0
case "$STAGE" in
bringup)
  # bringup_failed: a failed check halts (HALT, exit 1), as a rig error does: the user rules before any stage.
  bringup_failed() { halt - 1 "bring-up check $1 failed ($OUT/bringup-$1.log: $(tail -1 "$OUT/bringup-$1.log" 2>/dev/null))"; }
  step "E24's binaries (E24's bring-up record)" e24-sha $CL sha-check "$E24OUT/binaries.sha256" || bringup_failed e24-sha
  step "kernel hold" khold kernel_hold || bringup_failed khold
  step volume volume $DF "$ROOT" || bringup_failed volume
  # before setup.sh, so its step 8d records the corpus D runs on (state/artifacts corpus-midduty; review 5106278087)
  step "midduty extraction" midduty midduty || bringup_failed midduty
  step "setup.sh (E26=1)" setup $SETUP || bringup_failed setup
  step "overlay index" ovlindex overlay_index || bringup_failed ovlindex
  step "host wrapper live tests" host-live host_live || bringup_failed host-live
  step "unshare -m cost with 500 overlays mounted" nscost $NSCOST || bringup_failed nscost
  snapshot
  step "X1 dry run" x1dry x1_dry || bringup_failed x1dry
  step "c1e.sh status" c1e $C1E status || bringup_failed c1e
  step "cpuidle disable on the idle host" cpuidle cpuidle_dry || bringup_failed cpuidle
  step "anchor burner" burner burner_record || bringup_failed burner
  step binaries.sha256 sha256 $CL sha-write "$OUT/binaries.sha256" "${BINS[@]}" || bringup_failed sha256
  ;;
TA | TC)
  if [ "$STAGE" = TA ]; then set -- default 1200 1 ta "${LADDER_TA[@]}"; else set -- lowduty 3600 2 tc "${LADDER_TC[@]}"; fi
  for arm in "${ARMS[@]}"; do check_rung "$1" "$arm" "$4" 1; done
  for arm in "${ARMS[@]}"; do climb T "$1" "$arm" "$2" "$3" "$4" "$5" "${@:5}"; done
  ;;
H)
  calibrate default e26-host full
  sealed h_sealed || unsealed h_sealed # ruling R28: cells.H is written from that calibration, then sealed
  start_rung H e26-host "${LADDER_H[@]}"
  climb H default e26-host 1200 1 h "$START" "${LADDER_H[@]}"
  ;;
X1)
  base_khz
  CLOCK_ON=1
  if ! is_done e24-resident-x1off; then
    smt_off # SPEC §6.3: SMT off, then pin
    pin_on
    calibrate pin2700-smtoff e24-resident smtoff
    fixed X1 pin2700-smtoff e24-resident 1200 1 x1off "${X1_OFF[@]}"
    unpin || rig_error - "turbo.sh unpin failed between the settings"
    smt_on || rig_error - "smt.sh on failed between the settings"
    policy_check "SMT on, unpinned" || halt - 4 "cpufreq policies not back at the snapshot after unpin and SMT on ($SNAP)"
  fi
  pin_on
  check_rung pin2700 e24-resident x1on 1 # E24's pin2700 calibration reused: its N = 1 check (n1_thresholds.pin2700)
  fixed X1 pin2700 e24-resident 1200 1 x1on "${X1_ON[@]}"
  ;;
anchor)
  # cpu0's core (both hyper-threads) stays free; every other CPU gets a SCHED_IDLE burner (see the stage table)
  free=$(cat "$SYS/devices/system/cpu/cpu0/topology/thread_siblings_list" 2>/dev/null)
  [[ "$free" =~ ^[0-9]+([,-][0-9]+)*$ ]] || rig_error - "no cpu0 thread_siblings_list ('$free'): cpu0's core is the anchor's free one"
  read -ra burn <<<"$(comm -23 <(find "$SYS/devices/system/cpu" -maxdepth 1 -name 'cpu[0-9]*' | sed 's|.*/cpu||' | sort) \
    <(cpu_expand "$free" | sort) | sort -n | tr '\n' ' ')"
  [ ${#burn[@]} -gt 0 ] || rig_error - "no CPU to burn outside cpu0's core ($free) under $SYS/devices/system/cpu"
  list=$(printf '%s\n' "${burn[@]}" | cpu_ranges)
  kind=$(burner_kind)
  if [ "$kind" = stress-ng ]; then
    $CHRT -i 0 $STRESS_NG --cpu ${#burn[@]} --taskset "$list" >"$OUT/anchor-burner.log" 2>&1 &
    BURN+=($!)
  else
    for k in "${burn[@]}"; do
      # shellcheck disable=SC2016 # the loop is the burner's own code
      $CHRT -i 0 $TASKSET -c "$k" bash -c 'while :; do :; done' >>"$OUT/anchor-burner.log" 2>&1 &
      BURN+=($!)
    done
  fi
  echo "$kind ${#burn[@]} CPUs ($list) at SCHED_IDLE (chrt -i 0); cpu0's core ($free) unburned; the calibration" \
    "not pinned to it (systemd-run units do not inherit the chain's affinity)" >"$OUT/anchor-burner.txt"
  say "- BURNERS $kind SCHED_IDLE on CPUs $list (${#BURN[@]} processes); cpu0's core ($free) free"
  calibrate anchor e24-resident anchor
  burn_stop
  ;;
X2)
  # ruling R23 (SPEC §6.4): C1E auto-promotion must be off, as the manipulation check cannot account for it
  c1e=$($C1E status 2>&1) || rig_error - "c1e.sh status failed: $(tail -1 <<<"$c1e")"
  echo "$c1e" >"$OUT/X2-start-c1e.log"
  if grep -q 'c1e_promotion=on' <<<"$c1e"; then
    echo "$STAGE - $(utc) C1E auto-promotion on ($(grep 'c1e_promotion=on' <<<"$c1e" | tr '\n' ';'))" >>"$OUT/HALT"
    refuse - "C1E auto-promotion is on (MSR 0x1FC bit 1: $(grep -c 'c1e_promotion=on' <<<"$c1e") package(s);" \
      "$OUT/X2-start-c1e.log): SPEC §6.4 needs it off for the manipulation check (ruling R23)"
  fi
  for MANIP in "${X2_SETTINGS[@]}"; do
    left=0
    for arm in "${ARMS[@]}"; do is_done "$arm-x2$MANIP" || left=1; done
    if [ "$left" = 0 ]; then
      say "- $MANIP SKIP (done)"
      continue
    fi
    [ "$MANIP" = base ] || cst_set "$MANIP"
    for arm in "${ARMS[@]}"; do check_rung lowduty "$arm" "x2$MANIP" "$([ "$MANIP" = base ] && echo 1 || echo 0)"; done
    for arm in "${ARMS[@]}"; do fixed X2 lowduty "$arm" 3600 2 "x2$MANIP" "${X2_RUNS[@]}"; done
    cst_base || rig_error - "cstates.sh base failed after $MANIP"
  done
  MANIP=base
  ;;
D)
  for arm in "${ARMS[@]}"; do calibrate midduty "$arm" capped; done
  sealed d_sealed || unsealed d_sealed # ruling R28: cells.D is written from those calibrations, then sealed
  for arm in "${ARMS[@]}"; do start_rung D "$arm" "${LADDER_D[@]}"; done # refused before any rung
  for arm in "${ARMS[@]}"; do
    start_rung D "$arm" "${LADDER_D[@]}"
    climb D midduty "$arm" "$(resident_wu "$arm")" 2 d "$START" "${LADDER_D[@]}"
  done
  ;;
Cp-smoke | Cp)
  base_khz
  CLOCK_ON=1
  pin_on
  for arm in "${ARMS[@]}"; do calibrate lowduty-pin2700 "$arm" pinned; done
  if [ "$STAGE" = Cp-smoke ]; then
    MEASURED=0
    for arm in "${ARMS[@]}"; do
      if is_done "$arm"; then
        say "$arm SKIP (done $(cat "$OUT/$STAGE-$arm.done"))"
        continue
      fi
      run_rung lowduty-pin2700 "$arm" "$SMOKE_N" 1 7200 2 cpsmoke
      mark_done "$arm"
    done
  else
    sealed cprime_sealed || unsealed cprime_sealed
    for arm in "${ARMS[@]}"; do start_rung Cp "$arm" "${LADDER_CP[@]}"; done
    for arm in "${ARMS[@]}"; do
      start_rung Cp "$arm" "${LADDER_CP[@]}"
      climb Cp lowduty-pin2700 "$arm" "$(resident_wu "$arm")" 2 cp "$START" "${LADDER_CP[@]}"
    done
  fi
  ;;
esac
exit "$rc"
