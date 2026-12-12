#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/tests/build-pmem.test.sh -- PLAN Task 1's tests, laptop or rig.
#
#   1. build-snapshot-pmem.patch applies cleanly to E20_MOCA_PIN's deploy/microvm/build-snapshot.sh.
#   2. The patched boot_quiesce_snapshot_firecracker, run with stubs, sends exactly the expected
#      Firecracker API calls for each E20_ROOTFS_DEV, and blk's calls equal the UNPATCHED function's.
#   3. An unknown E20_ROOTFS_DEV fails before any API call.
#   4. snapshot-e20.sh's guest device check passes and fails as it should against fake /proc and /sys
#      trees for each device.
#
# Needs a moca checkout with the pin: MOCA (default ../../../../moca next to the experiments repo, or
# ~/gh/moca). Usage: bash tests/build-pmem.test.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG="$(cd "$HERE/.." && pwd)"
# shellcheck source=../e20-pins.sh
. "$RIG/e20-pins.sh"
MOCA=${MOCA:-}
for c in "$MOCA" "$RIG/../../../../moca" "$HOME/gh/moca"; do
  [ -n "$c" ] && git -C "$c" cat-file -e "$E20_MOCA_PIN^{commit}" 2>/dev/null && MOCA=$c && break
done
git -C "$MOCA" cat-file -e "$E20_MOCA_PIN^{commit}" 2>/dev/null || {
  echo "build-pmem.test.sh: no moca checkout with $E20_MOCA_PIN (set MOCA)" >&2
  exit 2
}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
pass=0 fail=0
check() { # NAME GOT WANT
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"
  fi
}

# 1. The patch applies to the pin.
mkdir -p "$TMP/a" "$TMP/b"
git -C "$MOCA" archive "$E20_MOCA_PIN" deploy/microvm/build-snapshot.sh | tar -x -C "$TMP/a"
git -C "$MOCA" archive "$E20_MOCA_PIN" deploy/microvm/build-snapshot.sh | tar -x -C "$TMP/b"
if (cd "$TMP/b" && patch -p1 --forward --quiet <"$RIG/build-snapshot-pmem.patch"); then
  check "patch applies" ok ok
else
  check "patch applies" failed ok
fi
check "patched script parses" "$(bash -n "$TMP/b/deploy/microvm/build-snapshot.sh" && echo ok)" ok

# 2. Extract boot_quiesce_snapshot_firecracker and run it with stubs that record API calls.
extract() { sed -n '/^boot_quiesce_snapshot_firecracker() {$/,/^}$/p' "$1"; }
run_fn() { # SCRIPT DEV -> the API calls, one per line
  local script=$1 dev=$2
  (
    set +eu
    STAGE=$TMP/stage
    mkdir -p "$STAGE"
    # shellcheck disable=SC2034 # read by the extracted function
    GUEST_RAM_MB=1024 VCPUS=1
    api_put() { printf 'PUT %s %s\n' "$2" "$3"; }
    api_patch() { printf 'PATCH %s %s\n' "$2" "$3"; }
    log() { :; }
    chroot() { :; }
    command_not_found_handle() { return 0; }
    for f in prepare_jail ensure_workspace_image wait_for_socket wait_for_agent probe_capabilities \
      probe_guest_kernel check_git_identity check_egress_listener check_dev_fd check_var \
      check_lease_support quiesce_guest teardown_jail; do
      eval "$f() { :; }"
    done
    eval "$(extract "$script")"
    E20_ROOTFS_DEV=$dev E20_EXTRA_BOOT_ARGS="${EXTRA:-}" boot_quiesce_snapshot_firecracker
  )
}
orig=$(E20_ROOTFS_DEV="" run_fn "$TMP/a/deploy/microvm/build-snapshot.sh" "")
check "blk = unpatched" "$(run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" blk)" "$orig"
check "unset dev = unpatched" "$(E20_ROOTFS_DEV="" run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" "")" "$orig"
boot() { printf 'PUT /boot-source {"kernel_image_path":"/kernel","boot_args":"%s"}' "$1"; }
ROOTFS_RO='PUT /drives/rootfs {"drive_id":"rootfs","path_on_host":"/rootfs","is_root_device":false,"is_read_only":true}'
PMEM='PUT /pmem/rootfs {"id":"rootfs","path_on_host":"/rootfs","root_device":true,"read_only":true}'
for dev in pmem dax; do
  got=$(run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" "$dev")
  args="console=ttyS0 ro reboot=k panic=1 pci=off root=/dev/pmem0"
  [ "$dev" = pmem ] || args="$args rootflags=dax"
  check "$dev boot args" "$(printf '%s\n' "$got" | grep '/boot-source')" "$(boot "$args")"
  check "$dev rootfs drive not root" "$(printf '%s\n' "$got" | grep '/drives/rootfs')" "$ROOTFS_RO"
  check "$dev pmem root" "$(printf '%s\n' "$got" | grep '/pmem/')" "$PMEM"
  # Device order: the rootfs drive before the workspace drive (guest /dev/vda, /dev/vdb).
  check "$dev drive order" "$(printf '%s\n' "$got" | grep -o '/drives/[a-z]*' | tr '\n' ' ')" "/drives/rootfs /drives/workspace "
  # Everything else is unchanged.
  check "$dev rest unchanged" \
    "$(printf '%s\n' "$got" | grep -v '/boot-source\|/drives/rootfs\|/pmem/')" \
    "$(printf '%s\n' "$orig" | grep -v '/boot-source\|/drives/rootfs')"
done

# 2b. E21's boot-argument hook: appended for every device, refused with a character outside the allowed set.
FPR=page_reporting.page_reporting_order=0
got=$(EXTRA=$FPR run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" blk)
check "blk + extra boot args" "$(printf '%s\n' "$got" | grep '/boot-source')" "$(boot "console=ttyS0 ro reboot=k panic=1 pci=off $FPR")"
check "blk + extra: drives unchanged" "$(printf '%s\n' "$got" | grep -v '/boot-source')" "$(printf '%s\n' "$orig" | grep -v '/boot-source')"
got=$(EXTRA=$FPR run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" dax)
check "dax + extra boot args" "$(printf '%s\n' "$got" | grep '/boot-source')" "$(boot "console=ttyS0 ro reboot=k panic=1 pci=off root=/dev/pmem0 rootflags=dax $FPR")"
bad=$(EXTRA='x"}' run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" blk 2>/dev/null; echo "rc=$?")
check "extra boot args with a quote refused" "$(printf '%s\n' "$bad" | tail -1)/$(printf '%s\n' "$bad" | grep -c '/boot-source')" "rc=1/0"

# 3. An unknown device stops before any API call.
bad=$(run_fn "$TMP/b/deploy/microvm/build-snapshot.sh" nvme 2>/dev/null; echo "rc=$?")
check "unknown dev refused" "$bad" "rc=1"

# 4. The guest device check, against fake trees.
snapsh=$RIG/snapshot-e20.sh
vcmd() { # DEV -> e20_verify_cmd's text, extracted without running snapshot-e20.sh's preamble
  (
    eval "$(sed -n '/^e20_verify_cmd() {$/,/^}$/p' "$snapsh")"
    e20_verify_cmd "$1"
  )
}
fake() { # ROOT ROOTDEV OPTS: a guest's /proc/mounts and /sys/block, and a mountpoint stub
  local r=$1
  mkdir -p "$r/proc" "$r/sys/block/pmem0" "$r/sys/block/vda" "$r/sys/block/vdb" "$r/bin"
  printf '/dev/root / ext4 %s 0 0\n/dev/vdb /workspace ext4 rw,noatime 0 0\n' "$3" >"$r/proc/mounts"
  echo 259:0 >"$r/sys/block/pmem0/dev"
  echo 254:0 >"$r/sys/block/vda/dev"
  echo 254:16 >"$r/sys/block/vdb/dev"
  printf '#!/bin/sh\necho %s\n' "$2" >"$r/bin/mountpoint"
  chmod +x "$r/bin/mountpoint"
  echo "console=ttyS0" >"$r/proc/cmdline"
}
run_check() { # WANT ROOTDEV OPTS -> exit code of the device check
  local r=$TMP/g$RANDOM
  fake "$r" "$2" "$3"
  vcmd "$1" | sed -e "s#/proc/#$r/proc/#g" -e "s#/sys/block/#$r/sys/block/#g" >"$r/check.sh"
  PATH="$r/bin:$PATH" bash "$r/check.sh" >/dev/null 2>&1
  echo $?
}
check "check blk ok" "$(run_check blk 254:0 ro,relatime)" 0
check "check blk refuses pmem root" "$(run_check blk 259:0 ro,relatime)" 82
check "check pmem ok" "$(run_check pmem 259:0 ro,relatime)" 0
check "check pmem refuses dax" "$(run_check pmem 259:0 ro,relatime,dax=always)" 83
check "check dax ok (dax=always)" "$(run_check dax 259:0 ro,relatime,dax=always)" 0
check "check dax ok (dax)" "$(run_check dax 259:0 ro,dax)" 0
check "check dax refuses no dax" "$(run_check dax 259:0 ro,relatime)" 84
check "check dax refuses blk root" "$(run_check dax 254:0 ro,dax=always)" 84

# 5. E21's reporting-order check in the verify VM, against a fake sysfs file.
fpr_check() { # WANT VALUE -> exit code (VALUE "" = no sysfs file)
  local r=$TMP/f$RANDOM
  mkdir -p "$r"
  [ -z "$2" ] || echo "$2" >"$r/order"
  (
    eval "$(sed -n '/^e20_fpr_cmd() {$/,/^}$/p' "$snapsh")"
    e20_fpr_cmd "$1"
  ) | sed -e "s#/sys/module/page_reporting/parameters/page_reporting_order#$r/order#g" >"$r/c.sh"
  bash "$r/c.sh" >"$r/out" 2>&1
  echo "$?:$(grep -c 'E20 fpr order: ' "$r/out")"
}
check "fpr: order 0 wanted and set" "$(fpr_check 0 0)" "0:1"
check "fpr: order 0 wanted, default 9 set" "$(fpr_check 0 9)" "86:1"
check "fpr: no order wanted, any value printed" "$(fpr_check "" 9)" "0:1"
check "fpr: wanted but no sysfs file" "$(fpr_check 4 "")" "86:1"

printf 'build-pmem.test.sh: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
