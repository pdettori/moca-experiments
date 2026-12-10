#!/usr/bin/env bash
# experiments/e20-pmem-dax-rootfs/rig/pin-file.sh -- start, stop and check E20's rootfs pin (SPEC §4.2 arm
# pmem-dax-pin, PLAN Task 3), and build the helper.
#
#   pin-file.sh build          (login user) go build rig/pin-file into $E15_ROOT/bin/e20-pin-file
#   pin-file.sh start FILE     (root) run `e20-pin-file lock FILE` in its own cgroup, $E20_PIN_CG
#                              (/sys/fs/cgroup/e20-pin), so the pinned pages are charged there and to no
#                              VM; waits for its JSON line, records it and the pid under $E15_ROOT/state
#   pin-file.sh stop           (root) SIGTERM the pin, wait for it, remove its cgroup and state
#   pin-file.sh status         exit 0 and print the pin's line while one is running, else exit 1
#   pin-file.sh drop FILE...   (root) `e20-pin-file drop`: every arm's rung starts with the rootfs's
#                              clean page cache dropped, so each run's first reader is a VM (or the pin)
#
# Standalone (no lib.sh): rung.sh runs it under sudo. E15_ROOT defaults to /srv/e15.
set -euo pipefail
E15_ROOT=${E15_ROOT:-/srv/e15}
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN=${E20_PIN_BIN:-$E15_ROOT/bin/e20-pin-file}
CG=${E20_PIN_CG:-/sys/fs/cgroup/e20-pin}
STATE=$E15_ROOT/state
PIDF=$STATE/e20-pin.pid
REPF=$STATE/e20-pin.json
LOGF=$STATE/e20-pin.log

die() {
  echo "pin-file.sh: $*" >&2
  exit 1
}

alive() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }

case "${1:-}" in
build)
  [ "$(id -u)" != 0 ] || die "build as the login user"
  mkdir -p "$E15_ROOT/bin"
  (cd "$HERE/pin-file" && env PATH="$E15_ROOT/go-toolchain/bin:$PATH" GOTOOLCHAIN=go1.26.0 GOWORK=off \
    GOPATH="$E15_ROOT/go/user" GOMODCACHE="$E15_ROOT/go/user/mod" GOCACHE="$E15_ROOT/go/user/cache" \
    CGO_ENABLED=0 go build -trimpath -o "$BIN.tmp" . && mv "$BIN.tmp" "$BIN")
  sha256sum "$BIN"
  ;;
start)
  [ $# -eq 2 ] || die "usage: pin-file.sh start FILE"
  [ "$(id -u)" = 0 ] || die "start runs as root (sudo)"
  [ -x "$BIN" ] || die "no $BIN; run pin-file.sh build first"
  [ -f "$2" ] || die "no file $2"
  ! alive || die "a pin is already running (pid $(cat "$PIDF")): stop it first"
  mkdir -p "$STATE" "$CG"
  rm -f "$REPF" "$LOGF" "$PIDF"
  # The child records its own pid (setsid may fork) and joins the cgroup before exec, so every page the mlock
  # faults in is charged to $CG. setsid: the pin outlives the sudo and ssh sessions that started it.
  CG=$CG BIN=$BIN F=$2 PIDF=$PIDF setsid sh -c 'echo $$ >"$PIDF" && echo $$ >"$CG/cgroup.procs" && exec "$BIN" lock "$F"' \
    >"$REPF" 2>"$LOGF" </dev/null &
  for _ in $(seq 1 600); do # the lock of a ~1 GiB file takes seconds; a hang is the failure after 10 min
    [ -s "$REPF" ] && break
    if [ -s "$PIDF" ]; then alive || die "the pin exited before locking: $(cat "$LOGF")"; fi
    sleep 1 # timing: polls a child the kernel gives no completion event for
  done
  [ -s "$REPF" ] || die "the pin did not report within 600 s"
  grep -q '"locked":true' "$REPF" || die "the pin reported no lock: $(cat "$REPF")"
  printf '%s cgroup %s memory.current %s\n' "$(cat "$REPF")" "$CG" "$(cat "$CG/memory.current")"
  ;;
stop)
  [ "$(id -u)" = 0 ] || die "stop runs as root (sudo)"
  if alive; then
    pid=$(cat "$PIDF")
    kill -TERM "$pid"
    for _ in $(seq 1 120); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.5 # timing: waits for a signalled process to exit
    done
    ! kill -0 "$pid" 2>/dev/null || die "the pin (pid $pid) did not exit on SIGTERM"
  fi
  rm -f "$PIDF"
  [ ! -d "$CG" ] || rmdir "$CG" 2>/dev/null || die "cannot remove $CG: $(cat "$CG/cgroup.procs" | tr '\n' ' ')"
  echo "pin-file.sh: stopped"
  ;;
status)
  if alive; then
    printf 'pinned %s\n' "$(cat "$REPF" 2>/dev/null)"
    exit 0
  fi
  exit 1
  ;;
drop)
  shift
  [ $# -ge 1 ] || die "usage: pin-file.sh drop FILE..."
  [ "$(id -u)" = 0 ] || die "drop runs as root (sudo)"
  [ -x "$BIN" ] || die "no $BIN; run pin-file.sh build first"
  "$BIN" drop "$@"
  ;;
*) die "usage: pin-file.sh {build|start FILE|stop|status|drop FILE...}" ;;
esac
