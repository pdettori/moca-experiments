#!/usr/bin/env bash
# experiments/e24-density-model/rig/turbo.sh status|off|on -- CPU turbo for the frequency check of SPEC §9 (PLAN Task 9).
#
# Run by the controller, from the staged copy (bash /srv/e15/src/e24/rig/turbo.sh VERB):
#   status  the cpu0 scaling_driver, intel_pstate/no_turbo and MemTotal
#   off     needs scaling_driver intel_pstate, else exit 5 ("pin the frequency with cpupower (SPEC §9)"). Records the
#           old no_turbo in $E24_STATE_DIR/e24-no_turbo.prev (kept if already there, so a second off cannot lose it)
#           and in the manifest with its UNDO (which also drops the state file), then writes 1
#   on      writes back exactly the recorded value and drops the record; with none recorded, exit 1 and change nothing
# The manifest is E15's (lib.sh: E15_MANIFEST, default ~/e15-manifest.md), in its line format; E24_MANIFEST overrides.
# E24_STATE_DIR defaults to the manifest's directory. E24_SYS and E24_PROC replace /sys and /proc (tests). A write uses
# sudo -n only when its target is not writable. Never reboots, never calls systemctl.
set -euo pipefail
USAGE="usage: turbo.sh status|off|on"
VERB=${1:-}
SYS=${E24_SYS:-/sys}
PROC=${E24_PROC:-/proc}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
STATE=${E24_STATE_DIR:-$(dirname "$MANIFEST")}/e24-no_turbo.prev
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

case "$VERB" in
status)
  echo "scaling_driver $(driver)"
  echo "no_turbo $(cat "$NT" 2>/dev/null || echo absent)"
  awk '$1 == "MemTotal:" { printf "MemTotal %.1f GiB\n", $2 / 1048576 }' "$PROC/meminfo"
  ;;
off)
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
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
