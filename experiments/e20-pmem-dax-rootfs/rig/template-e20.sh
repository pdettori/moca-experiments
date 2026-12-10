#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/template-e20.sh -- the baked fixture's workspace template (SPEC §4.1,
# PLAN Task 2), on the metal rig under E20=1.
#
# From E17's pycache template ($E15_ROOT/template-pycache-d256/workspace.img: data/, project/, venv/, BUILD)
# it writes $E15_ROOT/template-pycache-d256-baked/workspace.img, the same image with venv/ replaced by a
# symlink to /opt/venv, the venv snapshot-e20.sh bakes into the baked rootfs. library.json's commands run
# `../venv/bin/python` and grep `../venv/lib/...` from /workspace/project, so they resolve unchanged. The
# venv's version line is checked against the baked tree's (venv.txt), so both fixtures run one package set.
#
# Built under a temp name and renamed at the end, so a half-built image is never at the target path.
set -euo pipefail
E15_PROG=template-e20.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "${E20:-}" = 1 ] || {
  printf '%s: E20=1 is required\n' "$E15_PROG" >&2
  exit 1
}
for _lib in "$HERE/../../e15-session-density/rig/lib.sh" "$HERE/../../e15/rig/lib.sh"; do
  [ -f "$_lib" ] && break
done
# shellcheck disable=SC1090
. "$_lib"

SRC=${E20_TEMPLATE_SRC:-$E15_ROOT/template-pycache-d256/workspace.img}
DST_DIR=$E15_ROOT/template-pycache-d256-baked
DST=$DST_DIR/workspace.img
VENV_TXT=$E15_ROOT/rootfs-build-e20/baked/venv.txt

main() {
  [ "$(id -u)" != 0 ] || die "run as the login user, not root (sudo -n is used per step)"
  [ -f "$SRC" ] || die "no source template $SRC (E17's bringup.sh builds it)"
  sudo -n test -f "$VENV_TXT" || die "no $VENV_TXT: build the baked tree first (snapshot-e20.sh --fixture baked)"
  [ ! -e "$DST" ] || die "$DST exists; remove it first (it is recorded in the manifest)"
  m_init
  m_section "E20 baked workspace template"
  sudo -n mkdir -p "$DST_DIR"
  local tmp mnt want got
  tmp=$(sudo -n mktemp "$DST.build-XXXXXX")
  mnt=$(mktemp -d)
  # shellcheck disable=SC2064 # expand now: the paths are fixed
  trap "mountpoint -q '$mnt' && sudo -n umount '$mnt'; rmdir '$mnt' 2>/dev/null; sudo -n rm -f '$tmp'" EXIT
  sudo -n cp --reflink=auto --sparse=always "$SRC" "$tmp"
  sudo -n mount -o loop "$tmp" "$mnt"
  sudo -n test -d "$mnt/venv" && ! sudo -n test -L "$mnt/venv" || die "$SRC has no venv/ directory"
  want=$(sudo -n sed -n 's/^venv: //p' "$mnt/BUILD")
  got=$(sudo -n cat "$VENV_TXT")
  [ -n "$want" ] && [ "$want" = "$got" ] ||
    die "package sets differ: the template's venv is '$want', the baked rootfs's is '$got'"
  sudo -n rm -rf -- "${mnt:?}/venv"
  sudo -n ln -s /opt/venv "$mnt/venv"
  sudo -n chown -h 0:0 "$mnt/venv"
  printf 'e20: venv/ is a symlink to /opt/venv in the baked rootfs (%s)\n' "$got" | sudo -n tee -a "$mnt/BUILD" >/dev/null
  sync
  sudo -n umount "$mnt"
  sudo -n mv "$tmp" "$DST"
  trap - EXIT
  rmdir "$mnt"
  # The state stamp E17's bringup.sh writes per template (its sha256), which rung.sh records as template_sha256.
  stamp_set template-pycache-d256-baked "$(sudo -n sha256sum "$DST" | cut -d' ' -f1)"
  m_purge "built $DST from $SRC (venv/ -> /opt/venv; $got; stamp $(stamp_get template-pycache-d256-baked))" \
    "sudo -n rm -rf $DST_DIR; rm -f $E15_STATE/template-pycache-d256-baked"
  log "built $DST"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
