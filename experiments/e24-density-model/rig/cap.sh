#!/usr/bin/env bash
# experiments/e24-density-model/rig/cap.sh check|apply|verify|undo|status -- the capped host of SPEC §6: mem=192G at
# boot on the E15 metal host, 2 GiB per vCPU, the shape of a c7i.metal-24xl (PLAN Task 9).
#
# Run by the controller, from the staged copy (bash /srv/e15/src/e24/rig/cap.sh VERB):
#   check   exit 1 unless `numactl -H` shows one NUMA node (with two, mem= would starve a socket: stop for a ruling)
#   apply   check, then write $E24_ETC/default/grub.d/99-e24-mem-cap.cfg and run update-grub. The manifest gets the
#           file with its UNDO (before the write) and a "reboot required" note. It never reboots: the controller does, after the user's OK
#   verify  after the reboot: exit 0 when /proc/cmdline has the token mem=192G and MemTotal is 180-192 GiB. Prints
#           "MemTotal <GiB> GiB" either way and records it in the manifest; no parseable MemTotal fails
#   undo    remove the cfg and run update-grub (a reboot lifts the cap); teardown.sh replays the same UNDO line
#   status  MemTotal and whether the cfg exists
# The manifest is E15's (lib.sh: E15_MANIFEST, default ~/e15-manifest.md), in its line format; E24_MANIFEST overrides.
# E24_PROC and E24_ETC replace /proc and /etc (tests). A write uses sudo -n only when its target is not writable.
set -euo pipefail
USAGE="usage: cap.sh check|apply|verify|undo|status"
VERB=${1:-}
PROC=${E24_PROC:-/proc}
ETC=${E24_ETC:-/etc}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
CFG=$ETC/default/grub.d/99-e24-mem-cap.cfg

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
m_line() {
  [ -f "$MANIFEST" ] || printf '# E15 rig manifest (%s)\n\nEvery change E15 makes on this host, in order, with its undo.\n' \
    "$(hostname 2>/dev/null || echo host)" >"$MANIFEST"
  printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"
}
# sudo_for PATH: "sudo -n " when PATH (or, if it does not exist, its directory) is not writable, else "".
sudo_for() { if [ -w "$1" ] || { [ ! -e "$1" ] && [ -w "$(dirname "$1")" ]; }; then echo ""; else echo "sudo -n "; fi; }
S=$(sudo_for "$CFG")
as_root() { if [ -n "$S" ]; then sudo -n "$@"; else "$@"; fi; }
# memtotal_kb: MemTotal in kB, or nothing when meminfo has no parseable MemTotal line.
memtotal_kb() { awk '$1 == "MemTotal:" && $2 ~ /^[0-9]+$/ { print $2; exit }' "$PROC/meminfo" 2>/dev/null || true; }
memtotal_line() {
  local kb
  kb=$(memtotal_kb)
  if [ -n "$kb" ]; then awk -v kb="$kb" 'BEGIN { printf "MemTotal %.1f GiB\n", kb / 1048576 }'; else echo "MemTotal unknown"; fi
}

check() {
  local nodes
  nodes=$(numactl -H | grep '^available:' || true)
  echo "numactl: ${nodes:-no 'available:' line}"
  case "$nodes" in
  "available: 1 nodes"*) ;;
  *)
    echo "cap.sh: mem=192G needs one NUMA node; a per-node cap or a user ruling instead (SPEC §6)" >&2
    return 1
    ;;
  esac
}

case "$VERB" in
check) check ;;
apply)
  check
  before=$(memtotal_line)
  # Recorded before the change (lib.sh's rule): a failed tee or update-grub still leaves the UNDO, which is idempotent.
  m_line "e24 cap.sh: write $CFG (mem=192G, SPEC §6; $before before) and run update-grub | UNDO: ${S}rm -f $CFG && ${S}update-grub"
  # shellcheck disable=SC2016  # the cfg holds the literal $GRUB_CMDLINE_LINUX_DEFAULT, expanded by grub-mkconfig
  printf '%s\n' 'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT mem=192G"' | as_root tee "$CFG" >/dev/null
  as_root update-grub
  m_line "e24 cap.sh: reboot required for mem=192G (not rebooted: the controller reboots after the user's OK)"
  echo "cap.sh: $CFG written, update-grub run; reboot required"
  ;;
verify)
  line=$(memtotal_line)
  echo "$line"
  kb=$(memtotal_kb)
  ok=PASS
  [ -n "$kb" ] || ok="FAIL (no parseable MemTotal in $PROC/meminfo)"
  case " $(cat "$PROC/cmdline") " in
  *" mem=192G "*) ;;
  *) [ "$ok" != PASS ] || ok="FAIL (no mem=192G on the kernel command line)" ;;
  esac
  if [ "$ok" = PASS ] && { [ "$kb" -lt $((180 * 1048576)) ] || [ "$kb" -gt $((192 * 1048576)) ]; }; then
    ok="FAIL (MemTotal outside 180-192 GiB)"
  fi
  m_line "e24 cap.sh verify: $line, $ok"
  echo "cap.sh verify: $ok"
  [ "$ok" = PASS ]
  ;;
undo)
  as_root rm -f "$CFG"
  as_root update-grub
  m_line "e24 cap.sh undo: removed $CFG and ran update-grub; reboot required to lift the cap"
  echo "cap.sh: $CFG removed, update-grub run; reboot required to lift the cap"
  ;;
status)
  memtotal_line
  if [ -e "$CFG" ]; then echo "cfg $CFG present"; else echo "cfg $CFG absent"; fi
  ;;
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
