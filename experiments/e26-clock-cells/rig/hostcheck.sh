#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/hostcheck.sh shipped -- is the host as shipped? Every E26 stage's first step (PLAN
# Task 6, §8's halts): a stage that failed half-way must not hand the next stage a host it did not ask for.
#
#   shipped  exit 0 only when every check below passes; else exit 1, with one line on stderr per thing left changed:
#            - no switch record left: E24's turbo.sh (e24-pin.prev, e24-no_turbo.prev) and E26's smt.sh
#              (e26-smt.prev) and cstates.sh (e26-cstates.prev), in $E24_STATE_DIR;
#            - unpinned: no online cpufreq policy with scaling_min_freq = scaling_max_freq (a pin with its record lost);
#            - SMT on: smt/control reads on, and no CPU reads online 0;
#            - no cpuidle state disabled on any online CPU;
#            - no mount left (in this namespace, the host's) under the e26-host arm's key overlays, $ROOT/e26/merged
#              (rung.sh's e26_host_seed; review 5110323809), or nscost.sh's scratch overlays, $ROOT/e26/nscost: each
#              `unshare -m` a later stage makes pays for every mount the host holds (nscost.sh). An unreadable mount
#              table is refused too.
# Read-only: it changes nothing. The paths as turbo.sh's: E24_MANIFEST/E15_MANIFEST (default ~/e15-manifest.md),
# E24_STATE_DIR (default the manifest's directory), E24_SYS replaces /sys and E24_PROC /proc (tests); E26_ROOT the rig
# root (default /srv/e15), as chain.sh's.
set -uo pipefail
USAGE="usage: hostcheck.sh shipped"
[ "${1:-}" = shipped ] || {
  echo "$USAGE" >&2
  exit 2
}
SYS=${E24_SYS:-/sys}
PROC=${E24_PROC:-/proc}
ROOT=${E26_ROOT:-/srv/e15}
MANIFEST=${E24_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
SDIR=${E24_STATE_DIR:-$(dirname "$MANIFEST")}
CPU=$SYS/devices/system/cpu
bad=0
# rd VAR FILE DEFAULT: FILE's first line into VAR (the read builtin, no fork per sysfs file), DEFAULT when unreadable.
rd() {
  local _v=""
  { IFS= read -r _v <"$2" || [ -n "$_v" ]; } 2>/dev/null || _v=$3
  printf -v "$1" '%s' "$_v"
}
left() {
  echo "hostcheck.sh: not shipped: $1" >&2
  bad=$((bad + 1))
}

for r in "e24-pin.prev pinned: turbo.sh unpin" "e24-no_turbo.prev turbo off: turbo.sh on" \
  "e26-smt.prev SMT changed: smt.sh on" "e26-cstates.prev cpuidle changed: cstates.sh base"; do
  f=$SDIR/${r%% *}
  [ ! -e "$f" ] || left "record left: $f (${r#* })"
done

pinned=""
offline=0
dis="" # one disabled state name per line
o="" v="" n="" mn="" mx="" ctl="" # set by rd
for d in "$CPU"/cpu[0-9]*; do
  [ -d "$d" ] || continue
  rd o "$d/online" 1
  if [ "$o" = 0 ]; then
    offline=$((offline + 1))
    continue
  fi
  for s in "$d"/cpuidle/state[0-9]*; do
    [ -d "$s" ] || continue
    rd v "$s/disable" 0
    if [ "$v" = 1 ]; then
      rd n "$s/name" "${s##*/}"
      dis+="$n"$'\n'
    fi
  done
done
for p in "$CPU"/cpufreq/policy*; do
  [ -d "$p" ] || continue
  rd mn "$p/scaling_min_freq" "" # an inactive (offline) policy reads EBUSY
  rd mx "$p/scaling_max_freq" ""
  [ -n "$mn" ] && [ -n "$mx" ] || continue
  [ "$mn" != "$mx" ] || pinned+=" ${p##*/}"
done
[ -z "$pinned" ] || left "pinned: scaling_min_freq = scaling_max_freq on$(cut -d' ' -f1-9 <<<"$pinned")$([ "$(wc -w <<<"$pinned")" -le 8 ] || echo ' ...') ($(wc -w <<<"$pinned" | tr -d ' ') policies)"

rd ctl "$CPU/smt/control" absent
[ "$ctl" = on ] || left "SMT control $ctl (smt.sh on)"
[ "$offline" = 0 ] || left "$offline CPUs offline"
while read -r c n; do
  [ -z "$n" ] || left "cpuidle $n disabled on $c CPU(s) (cstates.sh base)"
done < <(printf '%s' "$dis" | sort | uniq -c)

# Mount points are mountinfo's field 5 (octal escapes such as \040 left as they are: the rig's paths have none).
mi=$PROC/self/mountinfo
if mnts=$(awk '{print $5}' "$mi" 2>/dev/null) && [ -n "$mnts" ]; then
  for r in "$ROOT/e26/merged e26-host key overlay(s): rung.sh's EXIT trap or e26_host_unmount; teardown.sh replays the UNDO" \
    "$ROOT/e26/nscost nscost.sh scratch overlay(s): the manifest's e26 nscost UNDO"; do
    d=${r%% *}
    c=$(awk -v d="$d" '$0 == d || index($0, d "/") == 1' <<<"$mnts" | wc -l | tr -d ' ')
    [ "$c" = 0 ] || left "$c mount(s) left under $d (${r#* })"
  done
else
  left "cannot read the mount table $mi (no mount check)"
fi

if [ "$bad" = 0 ]; then
  echo "hostcheck.sh: shipped (unpinned, SMT on, no cpuidle state disabled, no switch record, no e26 overlay left)"
  exit 0
fi
echo "hostcheck.sh: $bad thing(s) left changed: the stage stops before it changes anything" >&2
exit 1
