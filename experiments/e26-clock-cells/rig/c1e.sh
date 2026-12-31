#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/c1e.sh status -- C1E auto-promotion per package (SPEC §3, §6.4). Read-only.
#
# MSR 0x1FC (MSR_POWER_CTL) bit 1 is C1E enable: with it set, firmware may promote C1 to C1E whatever cpuidle's
# `disable` says, so X2's manipulation check records it at bring-up and before each X2 rung. One rdmsr per package,
# as root, on the package's first online CPU (E24_SYS's devices/system/cpu/cpuN/topology/physical_package_id; an
# offline CPU has no topology). One line per package:
#   package P cpu N msr_0x1fc=0x<hex> c1e_promotion=on|off
#   package P cpu N error: <rdmsr's message>
# rdmsr needs the msr module loaded (bring-up); this script loads nothing and writes nothing.
#
# Exit: 0 every package read; 1 a package could not be read, or no package found; 2 usage.
# Test hook: E24_SYS (default /sys).
set -uo pipefail
SYS=${E24_SYS:-/sys}

[ $# -eq 1 ] && [ "$1" = status ] || {
  echo "usage: c1e.sh status" >&2
  exit 2
}

declare -A first=()
for f in "$SYS"/devices/system/cpu/cpu[0-9]*/topology/physical_package_id; do
  [ -r "$f" ] || continue
  read -r pkg <"$f" || continue
  c=${f%/topology/*}
  c=${c##*/cpu}
  if [ -z "${first[$pkg]:-}" ] || [ "$c" -lt "${first[$pkg]}" ]; then first[$pkg]=$c; fi
done
[ "${#first[@]}" -gt 0 ] || {
  echo "no package found under $SYS/devices/system/cpu" >&2
  exit 1
}

rc=0
for pkg in $(printf '%s\n' "${!first[@]}" | sort -n); do
  c=${first[$pkg]}
  if v=$(sudo -n rdmsr -p "$c" 0x1fc 2>&1) && [[ "$v" =~ ^(0x)?([0-9a-fA-F]+)$ ]]; then
    hex=${BASH_REMATCH[2]}
    printf 'package %s cpu %s msr_0x1fc=0x%s c1e_promotion=%s\n' "$pkg" "$c" "$hex" \
      "$([ $(((16#$hex >> 1) & 1)) = 1 ] && echo on || echo off)"
  else
    printf 'package %s cpu %s error: %s\n' "$pkg" "$c" "$(echo "$v" | head -1)"
    rc=1
  fi
done
exit "$rc"
