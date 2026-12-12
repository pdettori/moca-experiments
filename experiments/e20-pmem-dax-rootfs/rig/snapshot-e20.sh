#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/snapshot-e20.sh --fixture {orig|baked} --dev {blk|pmem|dax}
#
# Builds E20's snapshot leaf $E15_SNAPDIR/e20-<pin8>-<fixture>-<dev> (SPEC §4.2, PLAN Task 1) on the
# metal rig, under E20=1 (lib.sh's E20 profile: E20_MOCA_PIN, the checkout $E15_ROOT/moca-e20).
#
#   tree     one rootfs tree per fixture, built once and reused by every device of that fixture, so
#            the three leaves of a fixture boot the same files:
#              orig   E17's recipe (snapshot-e17b.sh's prepare_tree: build-rootfs.sh over the pinned
#                     sandbox image, plus the pytest wheels in the system site-packages);
#              baked  orig's tree plus the pycache venv at /opt/venv, built in a chroot of the tree
#                     from the same wheels.lock as E17's workspace venv (SPEC §4.1).
#            $E15_ROOT/rootfs-build-e20/<fixture>/tree, with tree.json beside it (never inside it).
#   build    dev blk: the pinned deploy/microvm/build-snapshot.sh, unchanged. dev pmem or dax: a copy
#            of the pinned deploy/microvm with build-snapshot-pmem.patch applied, run with
#            E20_ROOTFS_DEV=<dev> (pmem root device; dax also mounts it with DAX). The patch keeps the
#            rootfs attached as a read-only, non-root /dev/vda so the workspace stays /dev/vdb, the
#            name the worker mounts (SPEC §3.2 item 10).
#   verify   build-snapshot.sh's --verify-command runs E20's device check in the restored verify VM
#            (Phase 0 step 1): the root is the device asked for, DAX is on exactly for dax, and the
#            workspace mounted from /dev/vdb. A failed check fails the build, which publishes nothing.
#
# Run as the login user with passwordless sudo, after setup.sh with E20=1. The leaf must not exist.
set -euo pipefail
E15_PROG=snapshot-e20.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
E20_HERE=$HERE # snapshot-e17b.sh, sourced below, sets its own HERE
[ "${E20:-}" = 1 ] || {
  printf '%s: E20=1 is required (the leaves are built at E20_MOCA_PIN only)\n' "$E15_PROG" >&2
  exit 1
}
# E17's wrapper, for prepare_kernel and prepare_tree only (its main runs only when executed). The repo
# layout and the rig's staged one (/srv/e15/src/{e17,e20}, sync.sh).
for _e17s in "$HERE/../../e17-lease/rig/snapshot-e17b.sh" "$HERE/../../e17/rig/snapshot-e17b.sh"; do
  [ -f "$_e17s" ] && break
done
[ -f "$_e17s" ] || {
  printf '%s: no snapshot-e17b.sh next to the E20 rig scripts\n' "$E15_PROG" >&2
  exit 1
}
# snapshot-e17b.sh checks E17B/E17C/E17D before it sources lib.sh, which exports E17C=1 under E20=1.
export E17C=1
# shellcheck disable=SC1090 # sources lib.sh itself
. "$_e17s"
E15_PROG=snapshot-e20.sh

FIXTURE=""
DEV=""
WRITE_TEST=0
FPR_ORDER=""  # E21: --fpr-order N, the guest's page_reporting.page_reporting_order (unset: the kernel's default)
SCRATCH=0     # E21: --scratch, build into the stage directory only, to record the verify VM's output
E20_FEATURES=(lease-v1 balloon-fpr-v1)
E20_PATCH=$E20_HERE/build-snapshot-pmem.patch
E20_STAGE_ROOT=$E15_ROOT/rootfs-build-e20

e20_leaf() { echo "e20-${E15_MOCA_PIN:0:8}-$1-$2"; }

e20_args_ok() {
  case "$FIXTURE" in orig | baked) ;; *) echo "--fixture '$FIXTURE' is not orig or baked" >&2; return 1 ;; esac
  case "$DEV" in blk | pmem | dax) ;; *) echo "--dev '$DEV' is not blk, pmem or dax" >&2; return 1 ;; esac
  [[ ${E15_MOCA_PIN:0:8} =~ ^[0-9a-f]{8}$ ]] || { echo "E15_MOCA_PIN '$E15_MOCA_PIN' has no 8-hex prefix" >&2; return 1; }
}

# e20_leaf_new_ok LEAF: a new leaf directly under the real snapshots directory, not a symlink.
e20_leaf_new_ok() {
  local leaf=$1 parent
  [[ $leaf =~ ^e20-[0-9a-f]{8}-(orig|baked)-(blk|pmem|dax)(-o([0-9]|10))?$ ]] || { echo "leaf '$leaf' is not e20-<pin8>-<fixture>-<dev>[-o<N>]" >&2; return 1; }
  snaproot_ok || { echo "snapshots dir '$E15_SNAPDIR' is not the real /srv/e15/snapshots" >&2; return 1; }
  parent=$(cd -P "$E15_SNAPDIR" && pwd -P)
  [ "$parent" = "$E15_SNAPDIR" ] || { echo "'$E15_SNAPDIR' resolves elsewhere" >&2; return 1; }
  if [ -e "$E15_SNAPDIR/$leaf" ] || [ -L "$E15_SNAPDIR/$leaf" ]; then
    echo "leaf '$E15_SNAPDIR/$leaf' already exists" >&2
    return 1
  fi
}

# e20_verify_cmd DEV: the guest-side device check (bash, run by the verify VM as the guest agent's user,
# in the freshly mounted /workspace). Prints E20 lines, and exits nonzero when the device is not DEV.
e20_verify_cmd() {
  local want=$1
  # Literal: the guest's shell expands these, not this one.
  # shellcheck disable=SC2016
  printf '%s\n' \
    'set -u' \
    'echo "E20 uid: $(id -u)"' \
    'echo "E20 cmdline: $(cat /proc/cmdline)"' \
    'echo "E20 root mount: $(awk '\''$2=="/"{print $1, $3, $4}'\'' /proc/mounts | tail -n 1)"' \
    'echo "E20 workspace mount: $(awk '\''$2=="/workspace"{print $1, $3}'\'' /proc/mounts | tail -n 1)"' \
    'root_dev=$(mountpoint -d /)' \
    'pmem_dev=$(cat /sys/block/pmem0/dev 2>/dev/null || echo none)' \
    'vda_dev=$(cat /sys/block/vda/dev 2>/dev/null || echo none)' \
    'echo "E20 devs: root $root_dev pmem0 $pmem_dev vda $vda_dev vdb $(cat /sys/block/vdb/dev 2>/dev/null || echo none)"' \
    'opts=$(awk '\''$2=="/"{print $4}'\'' /proc/mounts | tail -n 1)' \
    'case ",$opts," in *,dax,* | *,dax=always,*) dax=on ;; *) dax=off ;; esac' \
    'echo "E20 dax: $dax"' \
    'awk '\''$2=="/workspace"{f=1} END{exit !f}'\'' /proc/mounts || { echo "E20 FAIL: /workspace not mounted"; exit 81; }' \
    "want=$want" \
    'case "$want" in' \
    '  blk) [ "$root_dev" = "$vda_dev" ] && [ "$dax" = off ] || { echo "E20 FAIL: want blk root"; exit 82; } ;;' \
    '  pmem) [ "$root_dev" = "$pmem_dev" ] && [ "$dax" = off ] || { echo "E20 FAIL: want pmem root without dax"; exit 83; } ;;' \
    '  dax) [ "$root_dev" = "$pmem_dev" ] && [ "$dax" = on ] || { echo "E20 FAIL: want pmem root with dax"; exit 84; } ;;' \
    'esac' \
    'echo "E20 OK $want"'
}

# e20_fpr_cmd [WANT]: E21. Print the guest's free-page reporting order; with WANT, exit nonzero unless it is WANT.
e20_fpr_cmd() {
  # shellcheck disable=SC2016
  printf '%s\n' \
    'fpr=$(cat /sys/module/page_reporting/parameters/page_reporting_order 2>/dev/null || echo none)' \
    'echo "E20 fpr order: $fpr"'
  if [ -n "${1:-}" ]; then
    printf '%s\n' "[ \"\$fpr\" = $1 ] || { echo \"E20 FAIL: want fpr order $1\"; exit 86; }"
  fi
}

# e20_write_test_cmd: Phase 0 step 4, appended to the device check in a --write-test build. As root, one
# 4 KiB write at the end of /dev/pmem0, which Firecracker maps read-only. On x86 a write KVM can decode is
# discarded by Firecracker; one it cannot decode stops the VM. "SURVIVED" means the VM kept running.
e20_write_test_cmd() {
  # shellcheck disable=SC2016
  printf '%s
' \
    '[ "$(id -u)" = 0 ] || { echo "E20 WRITE-TEST not root"; exit 85; }' \
    'sz=$(cat /sys/block/pmem0/size)' \
    'dd if=/dev/urandom of=/dev/pmem0 bs=4096 count=1 seek=$((sz / 8 - 1)) conv=notrunc,fsync 2>&1 | sed "s/^/E20 dd: /"' \
    'echo "E20 dd rc: ${PIPESTATUS[0]}"' \
    '# The guest kernel refuses to open a mounted block device for writing, so also write through DAX: remount' \
    '# the root read-write and write a file, so the CPU stores go to the pmem range the host maps read-only.' \
    'mount -o remount,rw / 2>&1 | sed "s/^/E20 remount: /"; echo "E20 remount rc: ${PIPESTATUS[0]}"' \
    'echo "E20 root mount now: $(awk '\''$2=="/"{print $4}'\'' /proc/mounts | tail -n 1)"' \
    'echo e20-write-test >/e20-write-test 2>&1; echo "E20 file write rc: $?"' \
    'sync; echo 3 >/proc/sys/vm/drop_caches' \
    'echo "E20 file read back: $(cat /e20-write-test 2>&1)"' \
    'mount -o remount,ro / 2>&1 | sed "s/^/E20 remount-ro: /"' \
    'dmesg 2>/dev/null | grep -i -E "ext4|pmem|dax|error" | tail -n 5 | sed "s/^/E20 dmesg: /"' \
    'echo "E20 WRITE-TEST SURVIVED"'
}

# e20_prepare_tree: the fixture's tree, built once (tree.json records it). baked starts from orig's.
e20_prepare_tree() {
  local fx=$1 stage=$E20_STAGE_ROOT/$1
  if sudo -n test -f "$stage/tree.json"; then
    log "tree: reusing $stage/tree ($(sudo -n cat "$stage/tree.json"))"
    return 0
  fi
  [ ! -L "$E20_STAGE_ROOT" ] && [ ! -L "$stage" ] || die "refusing a symlinked stage $stage"
  sudo -n rm -rf -- "${stage:?}/tree"
  sudo -n mkdir -p "$stage"
  if [ "$fx" = orig ]; then
    prepare_kernel
    local leaf_was=${LEAF:-}
    LEAF=$(e20_leaf orig tree) # prepare_tree's log names only; restored below
    prepare_tree "$stage/tree"
    LEAF=$leaf_was
  else
    e20_prepare_tree orig
    log "tree: baked = orig + /opt/venv"
    sudo -n cp -a "$E20_STAGE_ROOT/orig/tree" "$stage/tree"
    e20_bake_venv "$stage/tree"
  fi
  sudo -n python3 - "$stage/tree" "$fx" "$E15_MOCA_PIN" <<'PY' | sudo -n tee "$stage/tree.json" >/dev/null
import hashlib, json, os, sys
root, fx, pin = sys.argv[1:4]
h, n = hashlib.sha256(), 0
for d, dirs, files in os.walk(root):
    dirs.sort()
    for f in sorted(files):
        p = os.path.join(d, f)
        rel = os.path.relpath(p, root)
        if os.path.islink(p):
            h.update(b"L" + rel.encode() + b"\0" + os.readlink(p).encode() + b"\0")
        elif os.path.isfile(p):
            with open(p, "rb") as fh:
                h.update(b"F" + rel.encode() + b"\0" + hashlib.sha256(fh.read()).digest())
            n += 1
print(json.dumps({"fixture": fx, "moca_pin": pin, "files": n, "content_sha256": h.hexdigest()}))
PY
}

# e20_bake_venv TREE: the pycache venv at /opt/venv, built by the tree's own python3.9 in a chroot,
# from E17's wheels.lock (build_pycache_workspace.sh's recipe, with /opt/venv in place of
# /workspace/venv). Bytecode is compiled at install, as in the workspace venv.
e20_bake_venv() {
  local tree=$1 lock="" wheels="$E15_ROOT/wheels-pycache" m c i
  for c in "$E20_HERE/../../e17-lease/workload/wheels.lock" "$E20_HERE/../../e17/workload/wheels.lock"; do
    [ -f "$c" ] && lock=$c && break
  done
  [ -n "$lock" ] || die "no E17 wheels.lock next to the E20 rig scripts"
  python3 - "$lock" "$wheels" <<'PY' || die "wheel check failed against $lock"
import hashlib, os, sys
lock, wheels = sys.argv[1], sys.argv[2]
for line in open(lock):
    if not line.strip() or line.startswith("#"):
        continue
    want, name = line.split()
    with open(os.path.join(wheels, name), "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != want:
        sys.exit(f"{name}: sha256 {got}, lock pins {want}")
PY
  # The chroot's mounts, as build_pycache_workspace.sh's: the wheels read-only at /mnt, a tmpfs /tmp (so
  # pip's scratch files never land in the tree), /dev and /proc. Unmounted in reverse below.
  E20_CHROOT_MOUNTS=("$tree/mnt" "$tree/tmp" "$tree/dev" "$tree/proc")
  for m in "${E20_CHROOT_MOUNTS[@]}"; do ! mountpoint -q "$m" || die "$m is already a mount point"; done
  sudo -n mount --bind -o ro "$wheels" "$tree/mnt"
  sudo -n mount -o remount,bind,ro "$tree/mnt"
  sudo -n mount -t tmpfs -o size=512m tmpfs "$tree/tmp"
  sudo -n mount --bind /dev "$tree/dev"
  sudo -n mount -t proc proc "$tree/proc"
  python3 - "$lock" <<'PY' | sudo -n tee "$tree/tmp/.e20-requirements.txt" >/dev/null
import sys
for line in open(sys.argv[1]):
    if line.strip() and not line.startswith("#"):
        sha, name = line.split()
        dist, version = name.split("-")[:2]
        print(f"{dist}=={version} --hash=sha256:{sha}")
PY
  e20_in_tree() { sudo -n chroot "$tree" /usr/bin/env -i PATH=/usr/bin:/bin HOME=/tmp TMPDIR=/tmp "$@"; }
  local rc=0
  {
    e20_in_tree /usr/bin/python3.9 -m venv --system-site-packages /opt/venv &&
      e20_in_tree /opt/venv/bin/python -m pip install -q --no-index --no-cache-dir --disable-pip-version-check \
        --ignore-installed --require-hashes --find-links /mnt -r /tmp/.e20-requirements.txt &&
      e20_in_tree /opt/venv/bin/python -c 'import numpy, pandas, scipy, sklearn, pytest' &&
      e20_in_tree /opt/venv/bin/python -c 'import platform, numpy, pandas, scipy, sklearn, pytest
print("python %s, numpy %s, pandas %s, scipy %s, scikit-learn %s, pytest %s" % (platform.python_version(),
      numpy.__version__, pandas.__version__, scipy.__version__, sklearn.__version__, pytest.__version__))' |
      sudo -n tee "$E20_STAGE_ROOT/baked/venv.txt" >/dev/null
  } || rc=$?
  for ((i = ${#E20_CHROOT_MOUNTS[@]} - 1; i >= 0; i--)); do sudo -n umount "${E20_CHROOT_MOUNTS[$i]}" || true; done
  [ "$rc" = 0 ] || die "the /opt/venv build failed (rc $rc)"
  log "tree: /opt/venv $(sudo -n cat "$E20_STAGE_ROOT/baked/venv.txt")"
}

# e20_build_script DEV: the build-snapshot.sh to run. blk: the checkout's own. pmem, dax: a patched copy.
e20_build_script() {
  # blk without extra boot arguments runs the pinned script itself; anything else runs the patched copy (its blk path
  # is the pinned script's plus the E21 boot-argument hook).
  if [ "$1" = blk ] && [ -z "$FPR_ORDER" ]; then
    echo "$E15_MOCA/deploy/microvm/build-snapshot.sh"
    return 0
  fi
  local d=$E15_ROOT/e20/scripts-${E15_MOCA_PIN:0:8} # the login user's: the stage root is root-owned
  # Built under a temp name and renamed once patched, so a failed attempt never leaves an unpatched copy here;
  # an existing copy is used only while it carries the patch's marker.
  # Both markers: E20's device switch and E21's boot-argument hook (a copy patched before the hook lacks it).
  if ! grep -q 'E20_ROOTFS_DEV' "$d/deploy/microvm/build-snapshot.sh" 2>/dev/null ||
    ! grep -q 'E20_EXTRA_BOOT_ARGS' "$d/deploy/microvm/build-snapshot.sh" 2>/dev/null; then
    local t=$d.tmp
    rm -rf -- "${d:?}" "${t:?}"
    mkdir -p "$t"
    git -C "$E15_MOCA" archive "$E15_MOCA_PIN" deploy/microvm | tar -x -C "$t"
    (cd "$t" && patch -p1 --forward --dry-run <"$E20_PATCH" >/dev/null) ||
      die "build-snapshot-pmem.patch does not apply to $E15_MOCA_PIN's deploy/microvm/build-snapshot.sh"
    (cd "$t" && patch -p1 --forward --quiet <"$E20_PATCH")
    grep -q 'E20_ROOTFS_DEV' "$t/deploy/microvm/build-snapshot.sh" && grep -q 'E20_EXTRA_BOOT_ARGS' "$t/deploy/microvm/build-snapshot.sh" ||
      die "the patched copy lacks E20_ROOTFS_DEV or E20_EXTRA_BOOT_ARGS"
    mv "$t" "$d"
  fi
  echo "$d/deploy/microvm/build-snapshot.sh"
}

e20_main() {
  while [ $# -gt 0 ]; do
    case "$1" in
    --write-test)
      WRITE_TEST=1
      shift
      ;;
    --scratch)
      SCRATCH=1
      shift
      ;;
    --fpr-order)
      [ $# -ge 2 ] || die "--fpr-order needs a value"
      [[ $2 =~ ^([0-9]|10)$ ]] || die "--fpr-order '$2' is not 0-10"
      FPR_ORDER=$2
      shift 2
      ;;
    --fixture | --dev)
      [ $# -ge 2 ] || die "$1 needs a value"
      if [ "$1" = --fixture ]; then FIXTURE=$2; else DEV=$2; fi
      shift 2
      ;;
    *) die "unknown argument '$1' (usage: --fixture {orig|baked} --dev {blk|pmem|dax} [--fpr-order N] [--scratch | --write-test])" ;;
    esac
  done
  e20_args_ok || die "bad arguments"
  [ "$E15_HOST_PROFILE" = fresh-metal ] || die "E20 snapshots are built on the fresh-metal rig only"
  e20_require_pin
  [ "$(id -u)" != 0 ] || die "run as the login user, not root (sudo -n is used per step)"
  sudo -n true 2>/dev/null || die "needs passwordless sudo"
  [ "$(git -C "$E15_MOCA" rev-parse HEAD)" = "$E15_MOCA_PIN" ] || die "$E15_MOCA is not at E20_MOCA_PIN $E15_MOCA_PIN"
  [ -z "$(swapon --show 2>/dev/null)" ] || die "swap is on: build-snapshot.sh refuses it, and E20 runs with swap off"
  PATH=$(e15_path)
  export PATH
  refuse_shared_paths "$E15_ROOT" "$E15_MANIFEST" "$E15_SNAPDIR"
  mkdir -p "$E15_LOGS"
  LEAF=$(e20_leaf "$FIXTURE" "$DEV")
  [ -z "$FPR_ORDER" ] || LEAF=$LEAF-o$FPR_ORDER
  RAM=1024
  local out=$E15_SNAPDIR/$LEAF script vcmd extra=""
  [ -z "$FPR_ORDER" ] || extra="page_reporting.page_reporting_order=$FPR_ORDER"
  vcmd=$(printf '%s\n%s\n' "$(e20_verify_cmd "$DEV")" "$(e20_fpr_cmd "$FPR_ORDER")")
  [ "$WRITE_TEST" = 0 ] || [ "$SCRATCH" = 0 ] || die "--scratch and --write-test are exclusive"
  if [ "$SCRATCH" = 1 ]; then
    LEAF=$LEAF-scratch
    out=$E20_STAGE_ROOT/$LEAF # never under the snapshots directory; removed once its verify output is kept
    sudo -n rm -rf -- "${out:?}"
  elif [ "$WRITE_TEST" = 1 ]; then
    [ "$DEV" != blk ] || die "--write-test is for the pmem devices"
    LEAF=$LEAF-wtest
    out=$E20_STAGE_ROOT/$LEAF # scratch: never under the snapshots directory, removed after the test
    sudo -n rm -rf -- "${out:?}"
    vcmd=$(printf '%s\n%s\n' "$vcmd" "$(e20_write_test_cmd)")
  else
    e20_leaf_new_ok "$LEAF" || die "refusing leaf '$LEAF'"
  fi
  local vlog=$E15_LOGS/build-snapshot-$LEAF.log
  m_init
  m_section "E20 snapshot $LEAF"
  KERNEL=$E15_ROOT/kernel/$E15_KERNEL_NAME
  e20_prepare_tree "$FIXTURE"
  [ -f "$KERNEL" ] || prepare_kernel
  script=$(e20_build_script "$DEV")
  local -a GOENV_ROOT
  mapfile -t GOENV_ROOT < <(e15_goenv root)
  log "$script ($DEV) --image $LEAF --out $out (log $vlog)"
  [ "$WRITE_TEST" = 1 ] || [ "$SCRATCH" = 1 ] || e20_leaf_new_ok "$LEAF" || die "leaf '$LEAF' appeared meanwhile; not touching it"
  # shellcheck disable=SC2024 # the log is the login user's, as in snapshot-e17b.sh
  if ! sudo -n env PATH="$PATH" "${GOENV_ROOT[@]}" TMPDIR="$E15_ROOT" E20_ROOTFS_DEV="$DEV" E20_EXTRA_BOOT_ARGS="$extra" \
    bash "$script" --kernel "$KERNEL" --rootfs "$E20_STAGE_ROOT/$FIXTURE/tree" --agent "$E15_MOCA/remote-worker" \
    --image "$LEAF" --vmm firecracker --guest-ram-mb "$RAM" --out "$out" \
    --verify-command "$vcmd" >"$vlog" 2>&1; then
    grep 'E20 ' "$vlog" >&2 || true
    sudo -n test ! -e "$out" || sudo -n rm -rf -- "${out:?}"
    die "build-snapshot.sh failed for $LEAF; see $vlog"
  fi
  if [ "$WRITE_TEST" = 1 ]; then
    e20_write_test_report "$out" "$vlog"
    return 0
  fi
  if [ "$SCRATCH" = 1 ]; then
    grep 'E20 ' "$vlog" | sed 's/^.*\(E20 \)/\1/' >"$E15_LOGS/e20-verify-$LEAF.txt"
    sudo -n rm -rf -- "${out:?}"
    m_note "E20 scratch build $LEAF: verify output kept in $E15_LOGS/e20-verify-$LEAF.txt; scratch $out removed"
    cat "$E15_LOGS/e20-verify-$LEAF.txt" >&2
    return 0
  fi
  grep -q "E20 OK $DEV" "$vlog" || die "the verify VM did not report 'E20 OK $DEV'; see $vlog"
  # shellcheck disable=SC2024 # a copy into the login user's logs
  sudo -n cat "$out/manifest.json" >"$E15_LOGS/manifest-$LEAF.json"
  local feats f
  feats=$(sudo -n python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1])).get("features", [])))' "$out/manifest.json")
  for f in "${E20_FEATURES[@]}"; do
    printf '%s\n' "$feats" | grep -qx "$f" || die "manifest $out/manifest.json lacks $f"
  done
  grep 'E20 ' "$vlog" | sed 's/^.*\(E20 \)/\1/' >"$E15_LOGS/e20-verify-$LEAF.txt"
  m_purge "built E20 snapshot $out ($DEV, tree $(sudo -n cat "$E20_STAGE_ROOT/$FIXTURE/tree.json"))" "sudo -n rm -rf $out"
  log "built $out"
  cat "$E15_LOGS/e20-verify-$LEAF.txt" >&2
}
# e20_write_test_report OUT LOG: SURVIVED in the log, and the published rootfs still hashes to the
# manifest's rootfs_sha256 (the write did not reach the file). Writes e20-write-test-<leaf>.json, then
# removes the scratch snapshot.
e20_write_test_report() {
  local out=$1 vlog=$2 want got survived=false rep=$E15_LOGS/e20-write-test-$LEAF.json
  grep -q 'E20 WRITE-TEST SURVIVED' "$vlog" && survived=true
  want=$(sudo -n python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["rootfs_sha256"].split(":")[-1])' "$out/manifest.json")
  got=$(sudo -n sha256sum "$out/rootfs" | cut -d' ' -f1)
  python3 -c 'import json,sys; print(json.dumps({"leaf": sys.argv[1], "survived": sys.argv[2] == "true", "rootfs_unchanged": sys.argv[3] == sys.argv[4], "manifest_rootfs_sha256": sys.argv[3], "rootfs_sha256_after": sys.argv[4]}))' \
    "$LEAF" "$survived" "$want" "$got" >"$rep"
  grep 'E20 ' "$vlog" | sed 's/^.*\(E20 \)/\1/' >"$E15_LOGS/e20-verify-$LEAF.txt"
  sudo -n rm -rf -- "${out:?}"
  m_note "E20 write test $LEAF: $(cat "$rep"); scratch $out removed"
  cat "$rep" >&2
  [ "$survived" = true ] && [ "$want" = "$got" ] || die "write test failed: $(cat "$rep")"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then e20_main "$@"; fi
