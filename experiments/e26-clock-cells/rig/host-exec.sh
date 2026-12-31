#!/bin/bash
# experiments/e26-clock-cells/rig/host-exec.sh -- E26's no-sandbox arm `host` (rig arm e26-host; SPEC §5, decision D3):
# the per-Exec wrapper, installed by setup.sh (E26=1) as /srv/e15/e26/shim/bash.
#
# The shebang is /bin/bash on purpose: this file is named `bash` and its directory is first on the reference worker's
# PATH, so `#!/usr/bin/env bash` would find itself. Written for bash 3.2 too (the tests' macOS /bin/bash).
#
# moca's reference worker (remote-worker/cmd/worker at 55236bf) runs every Exec as
# exec.CommandContext(ctx, "bash", "-c", CMD) (remote-worker/internal/exec/runner.go), with cwd SH_WORKSPACE_ROOT/<key>,
# in its own process group (Setpgid), which it SIGKILLs as a whole (-pid) on a timeout or an Abort. So this wrapper is
# that `bash`. For `bash -c CMD [ARG...]` it:
#   1. checks the cwd is one session's workspace, $E26_WS_ROOT/<key> (a key as the worker's validWorkspaceKey);
#   2. writes one start line to $E26_HOST_LOG (the rung's banner check reads the first):
#        e26-host start root=ROOTFS slice=e15-host.slice quota=100% netns=e26-host ws=CWD pid=PID
#   3. execs, in place (so PID stays the worker's child and the group leader):
#        systemd-run --scope --quiet --slice=e15-host.slice -p CPUQuota=100% --
#          nsenter --net=/run/netns/e26-host -- unshare -m --fork --
#            /bin/bash THIS --e26-setup ...  (the setup, below)  --  chroot MERGED/<key> /bin/bash -c ...
#      nsenter --net enters the existing namespace (host-netns.sh's; `unshare --net=FILE` would instead create a new one
#      and bind-mount it onto FILE, review R17) and execs in place (no --fork).
#      systemd-run --scope and nsenter exec their command in place, unshare --fork forks one child, and the setup, env and chroot
#      exec in place: no step calls setsid or setpgid, so every process the command starts stays in the worker's
#      process group and dies with it (tests/host.test.sh "a killed process group leaves no child").
#   The session's root is one overlay per key, $E26_MERGED/<key>: lower $E26_ROOTFS (read-only: the overlay never
#   writes its lower layer), upper and work $E26_UPPER/<key>/{upper,work} (the session's $HOME, caches and every write
#   outside the workspace, kept for the session's later Execs). It is mounted once, host-wide, when the rung seeds the
#   workspaces (E15's lib.sh e26_host_seed), and unmounted at the rung's end; an Exec never mounts an overlay, so two
#   Execs of one session that overlap (E15 SPEC §5.3's overlapping calls, or a background child that outlives its Exec)
#   share the one mount instead of mounting two overlays on one upper and work dir (review 5106278067).
#   The setup (--e26-setup), in the Exec's new mount namespace (unshare -m makes it private; it is made private again
#   here): the key's overlay must be a mount point (else exit 125, nothing run); it is bound onto itself in this
#   namespace, then on it a tmpfs /tmp; proc; sysfs read-only; a small /dev (null, zero, full, random, urandom, tty
#   bound from the host; fd links; a tmpfs /dev/shm); the cwd bound to $E26_GUEST_WS. All of these stay in the Exec's
#   namespace. Then, with the guest init's environment only (env -i: PATH, the proxy settings and the placeholder
#   tokens of the leaf's /sbin/init; HOME=/ and TERM=linux, the kernel's to init), it execs
#        chroot MERGED/<key> /bin/bash -c 'cd -- "$1" || exit 126; exec /bin/bash -c "$2" ...' e26-host GUEST_WS CMD [ARG...]
#      (GNU chroot always changes to /, and the guest agent runs every command in its workspace).
#   chroot holds the toolchain constant; it is not isolation (SPEC §5).
#
# Settings (environment; the worker passes E26_* through to its commands; defaults are the rig's):
#   E26_BASE /srv/e15/e26; E26_ROOTFS $E26_BASE/rootfs (the start line's root=); E26_MERGED $E26_BASE/merged (the
#   per-key overlays' mount points, $E26_MERGED/<key>; their uppers under E26_UPPER are lib.sh's, not read here);
#   E26_WS_ROOT /srv/e15/workspaces/e26-host; E26_GUEST_WS /workspace; E26_HOST_LOG $E26_BASE/host-exec.log;
#   E26_REAL_BASH /bin/bash (the host's shell for the setup step).
#   E26_DRYRUN=1: write the start line, then print the assembled command (line 1) and the setup's steps (one per
#   line, the chroot last) instead of running them (tests).
# Exit: 2 without -c (usage); 126 for a cwd that is not a session's workspace or a start line that cannot be written;
# 125 when a setup step fails (the key's overlay not mounted among them), with one line
#   e26-host exit=125 ws=CWD pid=PID step=STEP
# appended to $E26_HOST_LOG (the rung counts them into host-leftover.json); otherwise the command's own status.
set -u
SELF=${BASH_SOURCE[0]}
case "$SELF" in /*) ;; *) SELF=$(cd "$(dirname "$SELF")" && pwd)/$(basename "$SELF") ;; esac
BASE=${E26_BASE:-/srv/e15/e26}
ROOTFS=${E26_ROOTFS:-$BASE/rootfs}
MERGED=${E26_MERGED:-$BASE/merged}
WS_ROOT=${E26_WS_ROOT:-/srv/e15/workspaces/e26-host}
GUEST_WS=${E26_GUEST_WS:-/workspace}
HOST_LOG=${E26_HOST_LOG:-$BASE/host-exec.log}
REAL_BASH=${E26_REAL_BASH:-/bin/bash}
SLICE=e15-host.slice
QUOTA=100%
NETNS=e26-host
# shellcheck disable=SC2054  # NO_PROXY's commas are its value, not array separators
# The guest's command environment: E24's leaf /sbin/init exports (moca deploy/microvm/build-snapshot.sh at 55236bf)
# and the kernel's HOME and TERM for init. The guest agent passes init's environment to every command unchanged.
GUEST_ENV=(
  HOME=/ TERM=linux
  PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  HTTPS_PROXY=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128
  HTTP_PROXY=http://127.0.0.1:3128 http_proxy=http://127.0.0.1:3128
  NO_PROXY=localhost,127.0.0.1,::1 no_proxy=localhost,127.0.0.1,::1
  GH_TOKEN=moca-placeholder GITHUB_TOKEN=moca-placeholder
)
# The command inside the root: into the workspace, then the command as the worker gave it.
# shellcheck disable=SC2016  # expanded by the guest's bash, not here
INNER='cd -- "$1" || exit 126; shift; c=$1; shift; exec /bin/bash -c "$c" "$@"'

die() {
  printf 'e26-host: %s\n' "$1" >&2
  exit "$2"
}
dry() { [ "${E26_DRYRUN:-}" = 1 ]; }
SETUP_WS=""
# step CMD...: one setup step; printed under E26_DRYRUN=1, else run; on a failure one exit=125 line in the host log,
# then exit 125.
step() {
  if dry; then
    printf '%q ' "$@" | sed 's/ $//'
    echo
  else
    "$@" || {
      printf 'e26-host exit=125 ws=%s pid=%s step=%s\n' "$SETUP_WS" "$$" "$*" >>"$HOST_LOG" 2>/dev/null
      die "setup step failed: $*" 125
    }
  fi
}

# setup MERGED WS GUEST_WS -- CMD...: in the Exec's mount namespace, the key's overlay (mounted host-wide at seed
# time) bound and the mounts on it, then CMD with the guest's environment only.
setup() {
  local merged=$1 ws=$2 gws=$3 n
  shift 3
  [ "${1:-}" = -- ] || die "--e26-setup: no -- before the command" 2
  shift
  SETUP_WS=$ws
  step mount --make-rprivate /
  step mountpoint -q "$merged"
  step mount --bind "$merged" "$merged"
  step mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$merged/tmp"
  step mount -t proc proc "$merged/proc"
  step mount -t sysfs -o ro,nosuid,nodev,noexec sysfs "$merged/sys"
  step mount -t tmpfs -o mode=0755,nosuid tmpfs "$merged/dev"
  for n in null zero full random urandom tty; do
    step touch "$merged/dev/$n"
    step mount --bind "/dev/$n" "$merged/dev/$n"
  done
  step ln -s /proc/self/fd "$merged/dev/fd"
  step ln -s /proc/self/fd/0 "$merged/dev/stdin"
  step ln -s /proc/self/fd/1 "$merged/dev/stdout"
  step ln -s /proc/self/fd/2 "$merged/dev/stderr"
  step mkdir -p "$merged/dev/shm"
  step mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$merged/dev/shm"
  step mkdir -p "$merged$gws"
  step mount --bind "$ws" "$merged$gws"
  if dry; then
    printf '%q ' env -i "${GUEST_ENV[@]}" "$@" | sed 's/ $//'
    echo
    exit 0
  fi
  exec env -i "${GUEST_ENV[@]}" "$@"
}

if [ "${1:-}" = --e26-setup ]; then
  shift
  [ $# -ge 4 ] || die "--e26-setup: MERGED WS GUEST_WS -- CMD..." 2
  setup "$@"
fi

[ "${1:-}" = -c ] && [ $# -ge 2 ] ||
  die "usage: bash -c COMMAND [ARG...] (the reference worker's call; this is E26's host-exec wrapper, not a shell)" 2
CMD=$2
shift 2

dir=$(pwd -P) || die "cannot read the cwd" 126
key=${dir##*/}
ws_root=$(cd -P "$WS_ROOT" 2>/dev/null && pwd) || die "no workspace root $WS_ROOT" 126
[ "${dir%/*}" = "$ws_root" ] || die "cwd $dir is not a session workspace under $WS_ROOT" 126
case "$key" in [A-Za-z0-9]*) ;; *) die "cwd $dir: $key is not a workspace key" 126 ;; esac
case "$key" in *[!A-Za-z0-9._-]*) die "cwd $dir: $key is not a workspace key" 126 ;; esac
root=$MERGED/$key

printf 'e26-host start root=%s slice=%s quota=%s netns=%s ws=%s pid=%s\n' \
  "$ROOTFS" "$SLICE" "$QUOTA" "$NETNS" "$dir" "$$" >>"$HOST_LOG" || die "cannot write the start line to $HOST_LOG" 126

CHROOT=$(command -v chroot) || die "no chroot on PATH" 126
cmd=(systemd-run --scope --quiet "--slice=$SLICE" -p "CPUQuota=$QUOTA" --
  nsenter "--net=/run/netns/$NETNS" -- unshare -m --fork --
  "$REAL_BASH" "$SELF" --e26-setup "$root" "$dir" "$GUEST_WS" --
  "$CHROOT" "$root" /bin/bash -c "$INNER" e26-host "$GUEST_WS" "$CMD" "$@")
if dry; then
  printf '%q ' "${cmd[@]}" | sed 's/ $//'
  echo
  setup "$root" "$dir" "$GUEST_WS" -- "$CHROOT" "$root" /bin/bash -c "$INNER" e26-host "$GUEST_WS" "$CMD" "$@"
fi
exec "${cmd[@]}"
