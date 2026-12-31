#!/usr/bin/env bash
# experiments/e24-density-model/rig/turbo.sh status|off|on|pin KHZ|unpin -- CPU turbo for the frequency check of SPEC §9
# (PLAN Task 9), and a pinned clock (cell A′ may run pinned at the measured all-core turbo frequency instead of turbo
# off; which one is decided separately).
#
# Run by the controller, from the staged copy (bash /srv/e15/src/e24/rig/turbo.sh VERB):
#   status  the cpu0 scaling_driver, intel_pstate/no_turbo, policy0's scaling_min_freq and scaling_max_freq, MemTotal
#   off     needs scaling_driver intel_pstate, else exit 5 ("pin the frequency with cpupower (SPEC §9)"). Records the
#           old no_turbo in $E24_STATE_DIR/e24-no_turbo.prev (kept if already there, so a second off cannot lose it)
#           and in the manifest with its UNDO (which also drops the state file), then writes 1
#   on      writes back exactly the recorded value and drops the record; with none recorded, exit 1 and change nothing
#   pin KHZ sets scaling_min_freq and scaling_max_freq of every online cpufreq policy to KHZ (an offline CPU's policy is
#           skipped, see offline() below). Records each policy's old values in
#           $E24_STATE_DIR/e24-pin.prev ("POLICY_DIR MIN MAX" lines; kept if already there, so a second pin cannot
#           lose them) and in the manifest with its UNDO (which also drops the state file), before the change. Refused:
#           KHZ not a whole number (exit 2), KHZ outside any policy's [cpuinfo_min_freq, cpuinfo_max_freq] (exit 1), no
#           policy (exit 5)
#   unpin   writes back exactly the recorded values and drops the record; with none recorded, exit 1 and change nothing;
#           with a recorded policy now offline, exit 3 and change nothing
# One clock mode at a time: pin while turbo is off (the off record, or no_turbo 1), and off while pinned, are refused
# (exit 3, nothing changed). Each policy write widens scaling_max_freq to cpuinfo_max_freq first, then writes the min,
# then the max, so no write is ever refused for crossing the other bound, whatever the old and new ranges.
# The manifest is E15's (lib.sh: E15_MANIFEST, default ~/e15-manifest.md), in its line format; E24_MANIFEST overrides.
# E24_STATE_DIR defaults to the manifest's directory. E24_SYS and E24_PROC replace /sys and /proc (tests). A write uses
# sudo -n only when its target is not writable. Never reboots, never calls systemctl.
# offline() and the offline-policy skips in pin and unpin are an E26-sanctioned E24 edit (experiments/e26-clock-cells
# PLAN Task 6, for X1's SMT-off pin). With every CPU online, as in all of E24's runs, offline() is false for
# every policy, so pin, unpin and status do exactly what they did before (E24's rig tests pass unchanged).
set -euo pipefail
USAGE="usage: turbo.sh status|off|on|pin KHZ|unpin"
VERB=${1:-}
SYS=${E24_SYS:-/sys}
PROC=${E24_PROC:-/proc}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
STATE=${E24_STATE_DIR:-$(dirname "$MANIFEST")}/e24-no_turbo.prev
PSTATE=${E24_STATE_DIR:-$(dirname "$MANIFEST")}/e24-pin.prev
POLICIES=$SYS/devices/system/cpu/cpufreq
DRV=$SYS/devices/system/cpu/cpu0/cpufreq/scaling_driver
NT=$SYS/devices/system/cpu/intel_pstate/no_turbo

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
m_line() {
  [ -f "$MANIFEST" ] || printf '# E15 rig manifest (%s)\n\nEvery change E15 makes on this host, in order, with its undo.\n' \
    "$(hostname 2>/dev/null || echo host)" >"$MANIFEST"
  printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"
}
# S: "sudo -n " when no_turbo is not writable by this user (the real sysfs), else "" (a fake root).
S=""
[ -w "$NT" ] || S="sudo -n "
set_no_turbo() { if [ -n "$S" ]; then echo "$1" | sudo -n tee "$NT" >/dev/null; else echo "$1" >"$NT"; fi; }
driver() { cat "$DRV" 2>/dev/null || echo none; }
# offline POLICY: true when the policy belongs to offline CPUs only (SMT off: E26 SPEC §6.3). Its affected_cpus lists
# the policy's online CPUs; the kernel answers EBUSY for every attribute of an inactive policy, so an affected_cpus
# that exists but cannot be read, is empty, or names only CPUs whose cpuN/online is 0 is offline. A policy with no
# affected_cpus file at all is online (E24's two-policy fake trees), so with every CPU online nothing is skipped.
offline() {
  local a c
  [ -e "$1/affected_cpus" ] || return 1
  a=$(cat "$1/affected_cpus" 2>/dev/null) || return 0
  for c in $a; do [ "$(cat "$SYS/devices/system/cpu/cpu$c/online" 2>/dev/null || echo 1)" = 0 ] || return 1; done
  return 0
}
# policies: every cpufreq policy directory of an online CPU, one per line (none: nothing). An offline CPU's policy
# cannot be read or written, so pin and unpin skip it and record only what they write.
policies() { for p in "$POLICIES"/policy*; do [ ! -d "$p" ] || offline "$p" || echo "$p"; done; }
# PS: "sudo -n " when policy0's scaling_max_freq is not writable by this user (the real sysfs), else "" (a fake root).
PS=""
[ -w "$POLICIES/policy0/scaling_max_freq" ] || PS="sudo -n "
put() { if [ -n "$PS" ]; then echo "$2" | sudo -n tee "$1" >/dev/null; else echo "$2" >"$1"; fi; }
# set_range POLICY MIN MAX: max widened to cpuinfo_max_freq, then the min, then the max.
set_range() {
  put "$1/scaling_max_freq" "$(cat "$1/cpuinfo_max_freq")"
  put "$1/scaling_min_freq" "$2"
  put "$1/scaling_max_freq" "$3"
}
# undo_range POLICY MIN MAX: set_range as one shell command, for the manifest's UNDO line.
undo_range() {
  local w=""
  w="echo $(cat "$1/cpuinfo_max_freq") | ${PS}tee $1/scaling_max_freq >/dev/null"
  w+=" && echo $2 | ${PS}tee $1/scaling_min_freq >/dev/null && echo $3 | ${PS}tee $1/scaling_max_freq >/dev/null"
  echo "$w"
}
one_mode() {
  echo "turbo.sh: $1: one clock mode at a time (turbo.sh $2 first)" >&2
  exit 3
}

case "$VERB" in
status)
  echo "scaling_driver $(driver)"
  echo "no_turbo $(cat "$NT" 2>/dev/null || echo absent)"
  echo "scaling_min_freq $(cat "$POLICIES/policy0/scaling_min_freq" 2>/dev/null || echo absent)"
  echo "scaling_max_freq $(cat "$POLICIES/policy0/scaling_max_freq" 2>/dev/null || echo absent)"
  awk '$1 == "MemTotal:" { printf "MemTotal %.1f GiB\n", $2 / 1048576 }' "$PROC/meminfo"
  ;;
off)
  [ ! -f "$PSTATE" ] || one_mode "the clock is pinned (recorded in $PSTATE)" unpin
  if [ "$(driver)" != intel_pstate ] || [ ! -e "$NT" ]; then
    echo "turbo.sh: scaling_driver $(driver), $NT $([ -e "$NT" ] || echo absent)" >&2
    echo "turbo.sh: no intel_pstate no_turbo switch: pin the frequency with cpupower (SPEC §9)" >&2
    exit 5
  fi
  if [ -f "$STATE" ]; then
    old=$(cat "$STATE")
    echo "turbo.sh: already off, keeping the recorded no_turbo $old in $STATE"
  else
    old=$(cat "$NT")
    echo "$old" >"$STATE"
    # The UNDO drops the state file too, so after a teardown the next off records (and undoes) afresh. Joined with
    # &&: a failed restore keeps the state file and exits non-zero, so teardown.sh retries it.
    m_line "e24 turbo.sh off: no_turbo $old -> 1 (SPEC §9; old value also in $STATE) | UNDO: echo $old | ${S}tee $NT >/dev/null && rm -f $STATE"
  fi
  set_no_turbo 1
  echo "turbo.sh: no_turbo 1 (recorded prior value $old)"
  ;;
on)
  if [ ! -f "$STATE" ]; then
    echo "turbo.sh: no recorded no_turbo in $STATE (turbo.sh off was not run): nothing changed" >&2
    exit 1
  fi
  prev=$(cat "$STATE")
  set_no_turbo "$prev"
  rm -f "$STATE"
  m_line "e24 turbo.sh on: no_turbo restored to $prev"
  echo "turbo.sh: no_turbo $prev (restored)"
  ;;
pin)
  khz=${2:-}
  [[ "$khz" =~ ^[1-9][0-9]*$ ]] || {
    echo "$USAGE" >&2
    exit 2
  }
  [ ! -f "$STATE" ] || one_mode "turbo is off (recorded in $STATE)" on
  [ "$(cat "$NT" 2>/dev/null)" != 1 ] || one_mode "turbo is off ($NT is 1)" on
  pols=$(policies)
  [ -n "$pols" ] || {
    echo "turbo.sh: no cpufreq policy in $POLICIES: nothing to pin" >&2
    exit 5
  }
  for p in $pols; do
    lo=$(cat "$p/cpuinfo_min_freq") hi=$(cat "$p/cpuinfo_max_freq")
    if [ "$khz" -lt "$lo" ] || [ "$khz" -gt "$hi" ]; then
      echo "turbo.sh: $khz kHz is outside $(basename "$p")'s cpuinfo range [$lo, $hi]: nothing changed" >&2
      exit 1
    fi
  done
  if [ -f "$PSTATE" ]; then
    echo "turbo.sh: already pinned, keeping the recorded values in $PSTATE"
  else
    for p in $pols; do echo "$p $(cat "$p/scaling_min_freq") $(cat "$p/scaling_max_freq")"; done >"$PSTATE"
    undo=""
    while read -r p mn mx; do undo+="$(undo_range "$p" "$mn" "$mx") && "; done <"$PSTATE"
    # Before the change (lib.sh's rule), joined with &&: a failed restore keeps the state file and exits non-zero, so
    # teardown.sh retries it.
    m_line "e24 turbo.sh pin: scaling_min_freq and scaling_max_freq of $(wc -l <"$PSTATE" | tr -d ' ') policies -> $khz kHz (old values in $PSTATE) | UNDO: ${undo}rm -f $PSTATE"
  fi
  for p in $pols; do set_range "$p" "$khz" "$khz"; done
  echo "turbo.sh: every policy pinned at $khz kHz (recorded prior values in $PSTATE)"
  ;;
unpin)
  if [ ! -f "$PSTATE" ]; then
    echo "turbo.sh: no recorded policy values in $PSTATE (turbo.sh pin was not run): nothing changed" >&2
    exit 1
  fi
  # A recorded policy whose CPUs went offline after the pin (SMT off by hand) cannot be written: refused before any
  # write, the record kept, so unpin restores every policy once its CPUs are back online (SPEC §6.3's order).
  while read -r p _; do
    if offline "$p"; then
      echo "turbo.sh: $(basename "$p") was pinned but its CPUs are offline now: bring them online (smt.sh on) first; nothing changed" >&2
      exit 3
    fi
  done <"$PSTATE"
  while read -r p mn mx; do set_range "$p" "$mn" "$mx"; done <"$PSTATE"
  n=$(wc -l <"$PSTATE" | tr -d ' ')
  rm -f "$PSTATE"
  m_line "e24 turbo.sh unpin: scaling_min_freq and scaling_max_freq of $n policies restored"
  echo "turbo.sh: $n policies restored (unpinned)"
  ;;
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
