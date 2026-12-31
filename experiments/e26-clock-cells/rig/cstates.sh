#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/cstates.sh status|base|deep|shallow -- X2's cpuidle settings (SPEC §6.4; PLAN Task 6),
# through each online CPU's cpuidle/stateK/disable, at runtime, with no reboot. (cstate.sh, without the s, is Task 5's
# read-only capture; this is the switch.)
#
# Run by the controller, from the staged copy (bash /srv/e15/src/e26/rig/cstates.sh VERB):
#   status   the cpuidle driver, the online CPU count, and per state name how many CPUs have it disabled
#   deep     POLL, C1 and C1E disabled, so idle cores can only enter C6 (POLL too: with it on, the governor sends idles
#            shorter than C6's target residency to POLL, which counts as busy)
#   shallow  C6 disabled, so idle cores stay in C1/C1E
#   base     writes back exactly the recorded values and drops the record; with none recorded, exit 1, nothing changed
# deep and shallow record, the first time, every state's disable value of every online CPU in
# $E24_STATE_DIR/e26-cstates.prev ("DISABLE_FILE VALUE" lines; kept if already there, so a second setting cannot lose
# the shipped values) and in the manifest with its UNDO (which also drops the record), before the change. A setting
# writes every recorded file: 1 for the setting's states, the recorded value for the others, so deep then shallow
# leaves only C6 disabled. Each later setting gets a manifest line too (its undo is the first line's).
# The layout must be the one the builder mapped at bring-up (intel_idle, every online CPU with exactly the states
# POLL, C1, C1E and C6, matched by each stateK/name, every disable 0 or 1), else exit 5 and nothing changed. A
# recorded CPU that is offline now (SMT off after the record) refuses a setting or base: exit 3, nothing changed, as
# is any setting while smt.sh's record is there (the record would name CPUs that come back after it).
# The manifest is E15's (lib.sh: E15_MANIFEST, default ~/e15-manifest.md), in its line format; E24_MANIFEST overrides.
# E24_STATE_DIR defaults to the manifest's directory. E24_SYS replaces /sys (tests). A write uses sudo -n only when its
# target is not writable. Never reboots, never calls systemctl.
set -euo pipefail
USAGE="usage: cstates.sh status|base|deep|shallow"
VERB=${1:-}
SYS=${E24_SYS:-/sys}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
SDIR=${E24_STATE_DIR:-$(dirname "$MANIFEST")}
PREV=$SDIR/e26-cstates.prev
SPREV=$SDIR/e26-smt.prev
CPU=$SYS/devices/system/cpu
DRVF=$CPU/cpuidle/current_driver
KNOWN="C1 C1E C6 POLL" # sorted

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
m_line() {
  [ -f "$MANIFEST" ] || printf '# E15 rig manifest (%s)\n\nEvery change E15 makes on this host, in order, with its undo.\n' \
    "$(hostname 2>/dev/null || echo host)" >"$MANIFEST"
  printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"
}
# rd VAR FILE DEFAULT: FILE's first line into VAR (the read builtin, no fork per sysfs file), DEFAULT when unreadable.
rd() {
  local _v=""
  { IFS= read -r _v <"$2" || [ -n "$_v" ]; } 2>/dev/null || _v=$3
  printf -v "$1" '%s' "$_v"
}
driver() {
  local v
  rd v "$DRVF" none
  echo "$v"
}
# online_cpus: every online cpuN directory, one per line (no online file, as cpu0: online).
online_cpus() {
  local d o
  for d in "$CPU"/cpu[0-9]*; do
    [ -d "$d" ] || continue
    rd o "$d/online" 1
    [ "$o" = 0 ] || echo "$d"
  done
}
unknown() {
  echo "cstates.sh: unknown cpuidle layout: $1: nothing changed (map the states again, SPEC §6.4)" >&2
  exit 5
}
# layout: checks the layout (see the header), or exit 5 naming what differs.
layout() {
  local d s names v nm
  [ "$(driver)" = intel_idle ] || unknown "driver $(driver), not intel_idle"
  for d in $(online_cpus); do
    names=""
    for s in "$d"/cpuidle/state[0-9]*; do
      [ -d "$s" ] || continue
      rd nm "$s/name" '?'
      names+="$nm "
      rd v "$s/disable" '?'
      [ "$v" = 0 ] || [ "$v" = 1 ] || unknown "${s#"$CPU"/} disable '$v'"
    done
    names=$(tr ' ' '\n' <<<"$names" | sed '/^$/d' | sort | tr '\n' ' ')
    [ "$names" = "$KNOWN " ] || unknown "$(basename "$d") states '${names% }', not POLL C1 C1E C6"
  done
}
S=""
[ -w "$CPU/cpu0/cpuidle/state0/disable" ] || S="sudo -n "
put() { if [ -n "$S" ]; then echo "$2" | sudo -n tee "$1" >/dev/null; else echo "$2" >"$1"; fi; }
# recorded_online: exit 3 unless every recorded file's CPU is online and the file is there.
recorded_online() {
  local f
  while read -r f _; do
    [ -e "$f" ] || {
      echo "cstates.sh: $1: ${f#"$CPU"/} was recorded but is gone (its CPU offline?): bring the CPUs online first; nothing changed" >&2
      exit 3
    }
  done <"$PREV"
}

case "$VERB" in
status)
  echo "driver $(driver)"
  echo "online $(online_cpus | wc -l | tr -d ' ')"
  dis=" "
  for d in $(online_cpus); do
    for s in "$d"/cpuidle/state[0-9]*; do
      [ -d "$s" ] || continue
      rd nm "$s/name" '?'
      rd v "$s/disable" 0
      [ "$v" != 1 ] || dis+="$nm "
    done
  done
  for name in POLL C1 C1E C6; do
    n=$(tr ' ' '\n' <<<"$dis" | grep -cx "$name" || true)
    echo "$name disabled $n"
  done
  ;;
deep | shallow)
  case "$VERB" in
  deep) off_names=" POLL C1 C1E " ;;
  shallow) off_names=" C6 " ;;
  esac
  if [ -f "$SPREV" ]; then
    echo "cstates.sh: $VERB: SMT is changed (recorded in $SPREV): smt.sh on first; nothing changed" >&2
    exit 3
  fi
  layout
  if [ -f "$PREV" ]; then
    recorded_online "$VERB"
    echo "cstates.sh: a setting is already applied, keeping the recorded shipped values in $PREV"
    m_line "e26 cstates.sh $VERB: disable$off_names(others at the values in $PREV; undo: the UNDO of the first e26 cstates.sh line holding $PREV)"
  else
    for d in $(online_cpus); do
      for s in "$d"/cpuidle/state[0-9]*; do
        [ -d "$s" ] || continue
        rd v "$s/disable" '?'
        echo "$s/disable $v"
      done
    done >"$PREV"
    undo=""
    while read -r f v; do undo+="echo $v | ${S}tee $f >/dev/null && "; done <"$PREV"
    # Before the change (lib.sh's rule), joined with &&: a failed restore keeps the record and exits non-zero, so
    # teardown.sh retries it.
    m_line "e26 cstates.sh $VERB: disable$off_names(SPEC §6.4) on $(online_cpus | wc -l | tr -d ' ') CPUs ($(wc -l <"$PREV" | tr -d ' ') state files, old values in $PREV) | UNDO: ${undo}rm -f $PREV"
  fi
  while read -r f v; do
    rd name "${f%/disable}/name" '?'
    case "$off_names" in
    *" $name "*) put "$f" 1 ;;
    *) put "$f" "$v" ;;
    esac
  done <"$PREV"
  echo "cstates.sh: $VERB:$off_names disabled (recorded shipped values in $PREV)"
  ;;
base)
  if [ ! -f "$PREV" ]; then
    echo "cstates.sh: no recorded values in $PREV (cstates.sh deep or shallow was not run): nothing changed" >&2
    exit 1
  fi
  recorded_online base
  while read -r f v; do put "$f" "$v"; done <"$PREV"
  n=$(wc -l <"$PREV" | tr -d ' ')
  rm -f "$PREV"
  m_line "e26 cstates.sh base: $n state files restored"
  echo "cstates.sh: $n state files restored (base)"
  ;;
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
