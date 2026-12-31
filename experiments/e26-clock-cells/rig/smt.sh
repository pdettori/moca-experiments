#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/smt.sh status|off|on -- SMT at runtime for X1 (SPEC §6.3; PLAN Task 6): writing
# /sys/devices/system/cpu/smt/control takes each core's second thread offline (48 of 96 CPUs), with no reboot.
#
# Run by the controller, from the staged copy (bash /srv/e15/src/e26/rig/smt.sh VERB):
#   status  smt/control, smt/active, and how many CPUs are online
#   off     needs smt/control on or off, else exit 5 (forceoff, notsupported: nothing to switch). Records the old control
#           in $E24_STATE_DIR/e26-smt.prev (kept if already there, so a second off cannot lose it) and in the manifest
#           with its UNDO (which also drops the record), before the change; then writes off
#   on      writes back exactly the recorded value and drops the record; with none recorded, exit 1 and change nothing
# Order (SPEC §6.3): SMT off, then pin; unpin, then SMT on. So off and on are both refused while turbo.sh's pin record
# is there (exit 3, nothing changed): an off under a pin would leave the record naming policies whose CPUs go offline,
# and an on would bring CPUs online at their unpinned clock beside pinned ones. Both are refused while a cstates.sh
# record is there too (exit 3): that record names CPUs by number, and its base must find them as it left them.
# The manifest is E15's (lib.sh: E15_MANIFEST, default ~/e15-manifest.md), in its line format; E24_MANIFEST overrides.
# E24_STATE_DIR defaults to the manifest's directory. E24_SYS replaces /sys (tests). A write uses sudo -n only when its
# target is not writable. Never reboots, never calls systemctl.
set -euo pipefail
USAGE="usage: smt.sh status|off|on"
VERB=${1:-}
SYS=${E24_SYS:-/sys}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
SDIR=${E24_STATE_DIR:-$(dirname "$MANIFEST")}
PREV=$SDIR/e26-smt.prev
PSTATE=$SDIR/e24-pin.prev
CPREV=$SDIR/e26-cstates.prev
CPU=$SYS/devices/system/cpu
CTL=$CPU/smt/control

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
m_line() {
  [ -f "$MANIFEST" ] || printf '# E15 rig manifest (%s)\n\nEvery change E15 makes on this host, in order, with its undo.\n' \
    "$(hostname 2>/dev/null || echo host)" >"$MANIFEST"
  printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"
}
S=""
[ -w "$CTL" ] || S="sudo -n "
put() { if [ -n "$S" ]; then echo "$1" | sudo -n tee "$CTL" >/dev/null; else echo "$1" >"$CTL"; fi; }
# online_count: "N of M", cpuN directories with no online file (cpu0) counted online.
online_count() {
  local n=0 m=0 d
  for d in "$CPU"/cpu[0-9]*; do
    [ -d "$d" ] || continue
    m=$((m + 1))
    [ "$(cat "$d/online" 2>/dev/null || echo 1)" = 0 ] || n=$((n + 1))
  done
  echo "$n of $m"
}
refuse_if_recorded() {
  if [ -f "$PSTATE" ]; then
    if [ "$1" = off ]; then
      echo "smt.sh: off: the clock is pinned (recorded in $PSTATE): SMT goes off before the pin (SPEC §6.3): turbo.sh unpin first" >&2
    else
      echo "smt.sh: on: the clock is pinned (recorded in $PSTATE): unpin first (turbo.sh unpin), then smt.sh on (SPEC §6.3)" >&2
    fi
    exit 3
  fi
  if [ -f "$CPREV" ]; then
    echo "smt.sh: $1: cpuidle states are changed (recorded in $CPREV): cstates.sh base first" >&2
    exit 3
  fi
}

case "$VERB" in
status)
  echo "control $(cat "$CTL" 2>/dev/null || echo absent)"
  echo "active $(cat "$CPU/smt/active" 2>/dev/null || echo absent)"
  echo "online $(online_count)"
  ;;
off)
  refuse_if_recorded off
  cur=$(cat "$CTL" 2>/dev/null || echo absent)
  case "$cur" in
  on | off) ;;
  *)
    echo "smt.sh: $CTL is $cur: no runtime SMT switch on this host: nothing changed" >&2
    exit 5
    ;;
  esac
  if [ -f "$PREV" ]; then
    old=$(cat "$PREV")
    echo "smt.sh: already off, keeping the recorded control $old in $PREV"
  else
    old=$cur
    echo "$old" >"$PREV"
    # Before the change (lib.sh's rule), joined with &&: a failed restore keeps the record and exits non-zero, so
    # teardown.sh retries it.
    m_line "e26 smt.sh off: smt/control $old -> off (SPEC §6.3; old value also in $PREV) | UNDO: echo $old | ${S}tee $CTL >/dev/null && rm -f $PREV"
  fi
  put off
  echo "smt.sh: smt/control off (recorded prior value $old); online $(online_count)"
  ;;
on)
  refuse_if_recorded on
  if [ ! -f "$PREV" ]; then
    echo "smt.sh: no recorded control in $PREV (smt.sh off was not run): nothing changed" >&2
    exit 1
  fi
  prev=$(cat "$PREV")
  put "$prev"
  rm -f "$PREV"
  m_line "e26 smt.sh on: smt/control restored to $prev"
  echo "smt.sh: smt/control $prev (restored); online $(online_count)"
  ;;
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
