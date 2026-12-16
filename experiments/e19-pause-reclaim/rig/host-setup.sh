#!/usr/bin/env bash
# experiments/e19-pause-reclaim/rig/host-setup.sh up|down|status -- E19's host changes (SPEC §5.2, PLAN rig step 1)
# on the metal rig, each recorded in ~/e19-manifest.md with its undo. Run as the login user, with sudo -n.
#
#   up      refuse if any swap is on or zram0 is in use; then, in this order:
#             1. stop the apt timers (E20 deviation D4)
#             2. one swap-guard scan, then the guard as a transient unit (e19-swapguard): every cgroup under
#                e15.slice but e15.slice and e15-vms.slice holds memory.swap.max = 0
#             3. MemorySwapMax=0 on system.slice and user.slice (--runtime): nothing outside e15.slice may swap
#             4. modprobe zram; zram0 = lz4, 8 GiB; mkswap; swapon -p 100
#             5. vm.page-cluster = 0
#             6. MemorySwapMax=infinity on e15.slice and e15-vms.slice (--runtime), last
#   down    the undo, in reverse; then check that no swap is on and both E15 slices read memory.swap.max = 0
#   status  print the state the run depends on
# The prior values are kept in $E15_ROOT/e19/host-state.env, written by up and read by down.
set -euo pipefail
E15_PROG=e19-host-setup.sh  # shellcheck disable=SC2034  # read by lib.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do [ -f "$_lib" ] && break; done
# shellcheck disable=SC1090
. "$_lib"
E15_MANIFEST=${E19_MANIFEST:-$HOME/e19-manifest.md}  # shellcheck disable=SC2034  # read by lib.sh
STATE=$E15_ROOT/e19/host-state.env
CG=/sys/fs/cgroup
GUARD_OUT=$E15_ROOT/e19/swapguard.jsonl
ZDEV=/sys/block/zram0
ZSIZE=${E19_ZRAM_SIZE:-8G}
OPEN_SLICES=(e15.slice e15-vms.slice)
CLOSED_SLICES=(system.slice user.slice)
TIMERS=(apt-daily.timer apt-daily-upgrade.timer)

cgpath() { case "$1" in e15-vms.slice) echo "$CG/e15.slice/e15-vms.slice" ;; *) echo "$CG/$1" ;; esac; }
swapmax() { cat "$(cgpath "$1")/memory.swap.max"; }

status() {
  echo "swapon: $(swapon --show --noheadings 2>/dev/null | tr '\n' ';')"
  for s in "${OPEN_SLICES[@]}" "${CLOSED_SLICES[@]}"; do echo "$s memory.swap.max=$(swapmax "$s")"; done
  echo "vm.page-cluster=$(sysctl -n vm.page-cluster) vm.swappiness=$(sysctl -n vm.swappiness)"
  echo "zswap=$(cat /sys/module/zswap/parameters/enabled 2>/dev/null || echo absent)"
  if [ -d "$ZDEV" ]; then
    echo "zram0 algorithm=$(cat $ZDEV/comp_algorithm) disksize=$(cat $ZDEV/disksize) mm_stat=$(cat $ZDEV/mm_stat)"
  else
    echo "zram0 absent"
  fi
  echo "e19-swapguard: $(systemctl is-active e19-swapguard 2>/dev/null || true)"
  for t in "${TIMERS[@]}"; do echo "$t: $(systemctl is-active "$t" 2>/dev/null || true)"; done
}

up() {
  [ -z "$(swapon --show --noheadings 2>/dev/null)" ] || die "swap is already on: refusing (swapon --show)"
  [ ! -f "$STATE" ] || die "$STATE exists: a previous up was not undone (run down first)"
  [ "$(cat /sys/module/zswap/parameters/enabled 2>/dev/null || echo N)" = N ] || die "zswap is enabled: refusing"
  if [ -d "$ZDEV" ] && [ "$(cat $ZDEV/disksize)" != 0 ]; then die "zram0 is already set up: refusing"; fi
  for s in "${OPEN_SLICES[@]}"; do [ "$(swapmax "$s")" = 0 ] || die "$s memory.swap.max is $(swapmax "$s"), not 0"; done
  mkdir -p "$E15_ROOT/e19"
  local zram_loaded=0 t
  lsmod | grep -q '^zram ' && zram_loaded=1
  {
    echo "PRIOR_PAGE_CLUSTER=$(sysctl -n vm.page-cluster)"
    echo "PRIOR_ZRAM_LOADED=$zram_loaded"
    for s in "${CLOSED_SLICES[@]}"; do echo "PRIOR_${s%%.*}=$(swapmax "$s")"; done
    for t in "${TIMERS[@]}"; do echo "PRIOR_TIMER_${t//[-.]/_}=$(systemctl is-active "$t" 2>/dev/null || true)"; done
  } >"$STATE"
  m_init
  m_section "E19 host setup"
  for t in "${TIMERS[@]}"; do
    sudo -n systemctl stop "$t"
    m_change "systemctl stop $t" "systemctl start $t"
  done
  sudo -n python3 -I "$HERE/swapguard.py" --root "$CG/e15.slice" --open e15-vms.slice --out "$GUARD_OUT" --once
  sudo -n systemd-run --quiet --unit e19-swapguard --property=Restart=on-failure \
    python3 -I "$HERE/swapguard.py" --root "$CG/e15.slice" --open e15-vms.slice --out "$GUARD_OUT"
  m_change "systemd-run --unit e19-swapguard swapguard.py (memory.swap.max = 0 under e15.slice)" "systemctl stop e19-swapguard"
  for s in "${CLOSED_SLICES[@]}"; do
    sudo -n systemctl set-property --runtime "$s" MemorySwapMax=0
    m_change "$s MemorySwapMax=0 (--runtime)" "rm /run/systemd/system.control/$s.d/50-MemorySwapMax.conf; daemon-reload; memory.swap.max back to its prior value"
  done
  sudo -n modprobe zram num_devices=1
  [ "$zram_loaded" = 1 ] || m_change "modprobe zram" "rmmod zram"
  echo lz4 | sudo -n tee "$ZDEV/comp_algorithm" >/dev/null
  echo "$ZSIZE" | sudo -n tee "$ZDEV/disksize" >/dev/null
  sudo -n mkswap -q /dev/zram0 >/dev/null
  sudo -n swapon -p 100 /dev/zram0
  m_change "zram0 lz4 $ZSIZE, mkswap, swapon -p 100" "swapoff /dev/zram0; echo 1 > $ZDEV/reset"
  sudo -n sysctl -q vm.page-cluster=0
  m_change "vm.page-cluster=0 (was $(grep PRIOR_PAGE_CLUSTER "$STATE" | cut -d= -f2))" "sysctl vm.page-cluster=<prior>"
  # Last: the E15 slices open to swap only once the guard holds everything beneath them at 0.
  systemctl is-active --quiet e19-swapguard || die "e19-swapguard is not running: not opening the E15 slices"
  for s in "${OPEN_SLICES[@]}"; do
    sudo -n systemctl set-property --runtime "$s" MemorySwapMax=infinity
    m_change "$s MemorySwapMax=infinity (--runtime)" "rm /run/systemd/system.control/$s.d/50-MemorySwapMax.conf; daemon-reload; memory.swap.max back to 0"
  done
  status
}

restore_cg() { # SLICE VALUE: after the drop-in is gone, make the cgroup file read VALUE
  local s=$1 want=$2 p
  p="$(cgpath "$s")/memory.swap.max"
  [ "$(cat "$p")" = "$want" ] || echo "$want" | sudo -n tee "$p" >/dev/null
  [ "$(cat "$p")" = "$want" ] || die "$s memory.swap.max reads $(cat "$p"), not $want"
}

down() {
  [ -f "$STATE" ] || die "no $STATE: nothing to undo"
  # shellcheck disable=SC1090
  . "$STATE"
  m_init
  m_section "E19 host teardown"
  local s t v
  for s in "${OPEN_SLICES[@]}"; do
    sudo -n systemctl set-property --runtime "$s" MemorySwapMax=0
    sudo -n rm -f "/run/systemd/system.control/$s.d/50-MemorySwapMax.conf"
  done
  for s in "${CLOSED_SLICES[@]}"; do sudo -n rm -f "/run/systemd/system.control/$s.d/50-MemorySwapMax.conf"; done
  sudo -n systemctl daemon-reload
  for s in "${OPEN_SLICES[@]}"; do restore_cg "$s" 0; m_note "undone: $s MemorySwapMax (reads 0)"; done
  if swapon --show --noheadings 2>/dev/null | grep -q zram0; then sudo -n swapoff /dev/zram0; fi
  [ ! -d "$ZDEV" ] || echo 1 | sudo -n tee "$ZDEV/reset" >/dev/null
  m_note "undone: swapoff /dev/zram0, reset"
  if [ "${PRIOR_ZRAM_LOADED:-1}" = 0 ]; then sudo -n rmmod zram && m_note "undone: rmmod zram"; fi
  sudo -n sysctl -q vm.page-cluster="$PRIOR_PAGE_CLUSTER"
  m_note "undone: vm.page-cluster=$PRIOR_PAGE_CLUSTER"
  for s in "${CLOSED_SLICES[@]}"; do
    v=PRIOR_${s%%.*}
    restore_cg "$s" "${!v}"
    m_note "undone: $s MemorySwapMax (reads ${!v})"
  done
  sudo -n systemctl stop e19-swapguard 2>/dev/null || true
  sudo -n systemctl reset-failed e19-swapguard 2>/dev/null || true
  m_note "undone: e19-swapguard stopped"
  for t in "${TIMERS[@]}"; do
    v=PRIOR_TIMER_${t//[-.]/_}
    if [ "${!v}" = active ]; then sudo -n systemctl start "$t"; m_note "undone: systemctl start $t"; fi
  done
  [ -z "$(swapon --show --noheadings 2>/dev/null)" ] || die "swap is still on after down"
  rm -f "$STATE"
  status
}

case "${1:-}" in
up) up ;;
down) down ;;
status) status ;;
*) echo "usage: $0 up|down|status" >&2; exit 2 ;;
esac
