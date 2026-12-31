#!/usr/bin/env bash
# shellcheck disable=SC2016  # single-quoted $ here are stub bodies, scripts for bash -c and python, and grep patterns
# experiments/e26-clock-cells/rig/tests/host.test.sh: E26's host arm (rig arm e26-host; SPEC §5, PLAN Task 4).
#   - host-exec.sh, the per-Exec wrapper: under E26_DRYRUN=1 (the assembled command and the setup's steps), and with
#     fake systemd-run, unshare, chroot and mount that exec through (the process-group kill), as the reference worker
#     calls it (`bash -c CMD` with the shim first on PATH, cwd the session's workspace, its own process group);
#   - the live kill check, as root with the real systemd-run, unshare and chroot (skipped without root, E26_LIVE_ROOTFS
#     and the netns);
#   - host-netns.sh on a fake `ip`;
#   - lib.sh's e26-host arm (E26=1 implies E24=1, the unit env, the binary, the unit, seeding, the banner check) and
#     setup.sh's E26 blocks (8d, the midduty corpus; 8e, the host arm), on a scratch E15 root with fake sudo, go, mount.
# Tests wait on events: the kill check blocks on the read end of a pipe whose write end every process of the command
# holds, so the read returns (EOF) exactly when the last of them has exited. A survivor is a hang, and the hang is the
# failure. No sleeps, no polls.
# Run: bash experiments/e26-clock-cells/rig/tests/host.test.sh   (SHELLCHECK=/path/to/shellcheck if not on PATH)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
E26R=$(cd "$HERE/.." && pwd)
# E15's rig: the repo's layout (experiments/e15-session-density/rig) on the laptop, the rig's (/srv/e15/src/e15/rig,
# sync.sh) when bring-up runs this file from /srv/e15/src/e26/rig/tests.
if [ -d "$HERE/../../../e15-session-density/rig" ]; then RIG=$(cd "$HERE/../../../e15-session-density/rig" && pwd)
else RIG=$(cd "$HERE/../../../e15/rig" && pwd); fi
WRAP=$E26R/host-exec.sh
NETNS=$E26R/host-netns.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(cd -P "$(mktemp -d)" && pwd)
# the live test's key overlay, if a failed check left it mounted, comes off before the tree is removed
cleanup() {
  local m
  for m in "$T"/live/merged/*; do if mountpoint -q "$m" 2>/dev/null; then umount "$m"; fi; done
  rm -rf "$T"
}
trap cleanup EXIT

# --- lint ---------------------------------------------------------------------------------------
SC="${SHELLCHECK:-$(command -v shellcheck || true)}"
for f in "$WRAP" "$NETNS" "$HERE/host.test.sh"; do
  bash -n "$f" 2>"$T/n.out"
  check "bash -n ${f##*/}" "$([ -s "$T/n.out" ] && echo FAIL || echo clean)" "clean"
  if [ -n "$SC" ]; then
    "$SC" -x "$f" >"$T/sc.out" 2>&1
    check "shellcheck ${f##*/}" "$([ -s "$T/sc.out" ] && echo FAIL || echo clean)" "clean"
    [ -s "$T/sc.out" ] && sed 's/^/    /' "$T/sc.out" | head -20
  elif [ -n "${E26_LIVE_ROOTFS:-}" ]; then
    echo "  skip: shellcheck ${f##*/} (bring-up's live run on the rig, which has no shellcheck; the laptop's runs lint)"
  else
    check "shellcheck available" "missing" "present"
  fi
done
check "host-exec.sh: its shebang is /bin/bash (it is named bash and first on PATH: env bash would find itself)" \
  "$(head -1 "$WRAP")" "#!/bin/bash"

# --- the wrapper, dry run -------------------------------------------------------------------------
B=$T/e26
WSR=$T/workspaces/e26-host
mkdir -p "$B/rootfs" "$B/upper" "$B/merged/e15-r1-0-0"/{tmp,proc,sys,dev} "$WSR/e15-r1-0-0" "$T/guest-ws"
HLOG=$T/host-exec.log
wenv=(E26_BASE="$B" E26_ROOTFS="$B/rootfs" E26_UPPER="$B/upper" E26_MERGED="$B/merged" E26_WS_ROOT="$WSR"
  E26_HOST_LOG="$HLOG")
# drun CWD ARGS...: the wrapper under E26_DRYRUN=1 in CWD; stdout to $T/dry.out, stderr to $T/dry.err; prints rc
drun() {
  local cwd=$1
  shift
  (cd "$cwd" && env "${wenv[@]}" E26_DRYRUN=1 bash "$WRAP" "$@" >"$T/dry.out" 2>"$T/dry.err")
  echo $?
}
: >"$HLOG"
rc=$(drun "$WSR/e15-r1-0-0" -c 'echo hi | wc -c')
ws=$(cd "$WSR/e15-r1-0-0" && pwd -P)
mk=$B/merged/e15-r1-0-0
# line N of the dry run
dl() { sed -n "${1}p" "$T/dry.out"; }
check "host wrapper: assembles scope, quota, namespaces, overlay, chroot in order (line 1: the command; the overlay the key's, bound)" \
  "$rc/$(dl 1 | grep -cF "systemd-run --scope --quiet --slice=e15-host.slice -p CPUQuota=100% -- nsenter --net=/run/netns/e26-host -- unshare -m --fork -- /bin/bash $WRAP --e26-setup $mk $ws /workspace -- ")/$(dl 1 | grep -cE "[ /]chroot $mk /bin/bash -c ")" \
  "0/1/1"
# the setup's steps, in order: the private mounts, the key's overlay checked mounted and bound, the tmpfs /tmp, ...,
# the workspace bind, the chroot last
order=$(awk '/^mount --make-rprivate/ {print "private"} /^mountpoint -q / {print "mounted"} /^mount -t overlay/ {print "overlay"}
  /^mount --bind [^ ]*\/merged\/e15-r1-0-0 [^ ]*\/merged\/e15-r1-0-0$/ {print "bind"} /^mount -t tmpfs .* [^ ]*\/merged\/e15-r1-0-0\/tmp$/ {print "tmp"}
  /^mount --bind .* [^ ]*\/merged\/e15-r1-0-0\/workspace$/ {print "ws"} /^env -i / && /[ \/]chroot / {print "chroot"}' "$T/dry.out" | tr '\n' ' ')
check "host wrapper: the setup runs private, the key's overlay checked mounted and bound (never a new overlay), tmpfs /tmp, the workspace bind, then the chroot, last (review 5106278067)" \
  "$order/$(tail -1 "$T/dry.out" | grep -c '^env -i .*[ /]chroot ')" "private mounted bind tmp ws chroot /1"
check "host wrapper: the root is the key's overlay \$E26_MERGED/<key> (mounted at seed time, lib.sh); the workspace is bound at /workspace" \
  "$(grep -cxF "mountpoint -q $mk" "$T/dry.out")/$(grep -cxF "mount --bind $mk $mk" "$T/dry.out")/$(grep -cxF "mount --bind $ws $mk/workspace" "$T/dry.out")/$(grep -c overlay "$T/dry.out")" \
  "1/1/1/0"
check "host wrapper: the command runs with the guest init's environment only (env -i, PATH, HOME=/, the proxy), in /workspace" \
  "$(tail -1 "$T/dry.out" | grep -cF 'env -i HOME=/ TERM=linux PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HTTPS_PROXY=http://127.0.0.1:3128')/$(tail -1 "$T/dry.out" | grep -cF "e26-host /workspace echo\\ hi\\ \\|\\ wc\\ -c")" \
  "1/1"

check "host wrapper: joins the existing netns (nsenter --net=), never unshare --net= (which makes a new one over the file)" \
  "$(dl 1 | grep -c 'nsenter --net=/run/netns/e26-host -- unshare ')/$(dl 1 | grep -cE 'unshare [^-]*(-[^ ]+ )*--net')" "1/0"

# --- the start line ---------------------------------------------------------------------------------
check "host wrapper: logs one start line with every field" \
  "$(wc -l <"$HLOG" | tr -d ' ')/$(sed -E 's/pid=[0-9]+$/pid=<n>/' "$HLOG")" \
  "1/e26-host start root=$B/rootfs slice=e15-host.slice quota=100% netns=e26-host ws=$ws pid=<n>"
: >"$HLOG"
rc=$(drun "$WSR/e15-r1-0-0" -c true)
rc2=$(drun "$WSR/e15-r1-0-0" -c true)
check "host wrapper: one start line per Exec (two Execs, two lines), each with its own pid" \
  "$rc$rc2/$(wc -l <"$HLOG" | tr -d ' ')/$(awk '{print $NF}' "$HLOG" | sort -u | wc -l | tr -d ' ')" "00/2/2"

# --- refusals -----------------------------------------------------------------------------------------
: >"$HLOG"
r1=$(drun "$WSR/e15-r1-0-0")
r2=$(drun "$WSR/e15-r1-0-0" -x 'echo hi')
r3=$(drun "$WSR/e15-r1-0-0" -c)
r4=$(drun "$WSR/e15-r1-0-0" script.sh)
check "host wrapper: refuses without -c (exit 2), nothing logged, nothing run" \
  "$r1 $r2 $r3 $r4/$(wc -c <"$HLOG" | tr -d ' ')/$(grep -c 'usage: bash -c COMMAND' "$T/dry.err")" "2 2 2 2/0/1"
r1=$(drun "$T" -c true)
r2=$(drun "$WSR" -c true)
mkdir -p "$T/workspaces/elsewhere/e15-r1-0-0"
r3=$(drun "$T/workspaces/elsewhere/e15-r1-0-0" -c true)
mkdir -p "$WSR/.reclaiming-x"
r4=$(drun "$WSR/.reclaiming-x" -c true)
check "host wrapper: refuses a cwd that is not one session's workspace (exit 126), nothing logged" \
  "$r1 $r2 $r3 $r4/$(wc -c <"$HLOG" | tr -d ' ')" "126 126 126 126/0"

# --- the process-group kill (unprivileged: fakes that exec through) ---------------------------------------
# The fakes: systemd-run, nsenter and unshare drop their options up to "--" and exec the rest; nsenter records its
# options (it must join /run/netns/e26-host by --net=, in place); unshare refuses --net= (util-linux would create a
# new namespace and mount it over the file: review R17), then forks (its --fork) and waits, as the real one does;
# chroot drops the root and execs the rest; mount, the setup's only
# privileged step, does nothing. The shim is the wrapper as `bash`, first on PATH, as on the rig, so the fakes'
# interpreter is /bin/bash by path (`env bash` would find the shim).
F=$T/fake
mkdir -p "$F" "$T/shim"
cat >"$F/systemd-run" <<'S'
#!/bin/bash
while [ "$1" != -- ]; do shift; done
shift
exec "$@"
S
cat >"$F/nsenter" <<S
#!/bin/bash
o=()
while [ "\$1" != -- ]; do o+=("\$1"); shift; done
shift
echo "nsenter \${o[*]} -- \$1" >>"$T/nsenter.log"
exec "\$@"
S
cat >"$F/unshare" <<'S'
#!/bin/bash
for a; do case "$a" in --net*) echo "fake unshare: --net= creates a new namespace" >&2; exit 1 ;; esac; done
while [ "$1" != -- ]; do shift; done
shift
"$@" &
wait $!
S
cat >"$F/chroot" <<'S'
#!/bin/bash
shift
exec "$@"
S
printf '#!/bin/bash\nexit 0\n' >"$F/mount"
# mountpoint -q DIR: the key's overlay is mounted (lib.sh mounts it at seed time), unless FAKE_UNMOUNTED is set
printf '#!/bin/bash\n[ -z "${FAKE_UNMOUNTED:-}" ]\n' >"$F/mountpoint"
chmod +x "$F"/*
cp "$WRAP" "$T/shim/bash"
chmod 0755 "$T/shim/bash"
# A hang here is the failure (a survivor keeps the pipe open), and the test carries no timer of its own (moca's
# "Tests and time"): a runner bounds it from outside, e.g. `timeout 600 bash host.test.sh` (CI's job timeout does the
# same), and reads a timeout as this check failing.
# killtest PATH_PREFIX: start `bash -c CMD` as the worker does (cwd the workspace, a new process group, PATH with the
# shim first), wait until CMD has started `sleep 3600` (its "started" line: an event), SIGKILL the group, reap the
# wrapper, then block on the pipe's read end until every process of the command has exited. Prints
# "started/<rc of the wrapper>/eof".
killtest() {
  (cd "$WSR/e15-r1-0-0" && env "${wenv[@]}" E26_GUEST_WS="$T/guest-ws" PATH="$1:$PATH" python3 -I -c '
import os, signal, subprocess, sys
r, w = os.pipe()
p = subprocess.Popen(["bash", "-c", "sleep 3600 & echo started; wait"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                     pass_fds=(w,), preexec_fn=os.setpgrp)   # the worker: Setpgid
os.close(w)
line = p.stdout.readline().decode().strip()                  # the command started sleep
os.killpg(p.pid, signal.SIGKILL)                             # the worker: kill(-pid, SIGKILL)
rc = p.wait()
data = os.read(r, 1)                                         # EOF once no process holds w: blocks while one lives
print("%s/%s/%s" % (line, rc, "eof" if data == b"" else "data"))
')
}
check "host wrapper: a killed process group leaves no child (fakes that exec through; unshare forks)" \
  "$(killtest "$T/shim:$F")" "started/-9/eof"
check "host wrapper: the kill check ran the wrapper (its start line), not the host's bash; nsenter joined the netns" \
  "$(grep -c "^e26-host start .* ws=$ws pid=" "$HLOG")/$(cat "$T/nsenter.log")" "1/nsenter --net=/run/netns/e26-host -- unshare"
# the key's overlay not mounted (a rung that did not seed it): the setup refuses, exit 125, nothing run, one exit=125
# line in the host log for the rung's count (lib.sh e26_host_leftover)
: >"$HLOG"
o125=$(cd "$WSR/e15-r1-0-0" && env "${wenv[@]}" E26_GUEST_WS="$T/guest-ws" FAKE_UNMOUNTED=1 PATH="$T/shim:$F:$PATH" bash -c 'echo RAN' 2>"$T/125.err")
r125=$?
check "host wrapper: the key's overlay not mounted: exit 125, the command not run, one exit=125 line naming the step" \
  "$r125/$o125/$(grep -c "^e26-host exit=125 ws=$ws pid=[0-9]* step=mountpoint -q $mk\$" "$HLOG")" "125//1"
# The live variant: root, Linux, the real systemd-run, unshare and chroot, the netns, and a guest rootfs to chroot into.
if [ "$(id -u)" = 0 ] && [ -n "${E26_LIVE_ROOTFS:-}" ] && [ -e /run/netns/e26-host ] && command -v systemd-run >/dev/null; then
  B=$T/live
  K=e15-r1-0-0
  # the key's overlay, mounted host-wide as lib.sh's e26_host_seed mounts it (unmounted below, and by the EXIT trap)
  mkdir -p "$B/upper/$K/upper" "$B/upper/$K/work" "$B/merged/$K"
  mount -t overlay overlay -o "lowerdir=$E26_LIVE_ROOTFS,upperdir=$B/upper/$K/upper,workdir=$B/upper/$K/work" "$B/merged/$K"
  wenv=(E26_BASE="$B" E26_ROOTFS="$E26_LIVE_ROOTFS" E26_UPPER="$B/upper" E26_MERGED="$B/merged" E26_WS_ROOT="$WSR"
    E26_HOST_LOG="$HLOG")
  check "host wrapper: a killed process group leaves no child (live: systemd-run --scope, nsenter, unshare, chroot)" \
    "$(killtest "$T/shim")" "started/-9/eof"
  # The Exec joined host-netns.sh's namespace (lo up, nothing else), and left no extra mount on its file: a new
  # namespace per Exec (unshare --net=FILE) would show lo down and stack one more mount on /run/netns/e26-host.
  mounts0=$(findmnt -n /run/netns/e26-host | wc -l | tr -d ' ')
  links=$(cd "$WSR/e15-r1-0-0" && env "${wenv[@]}" PATH="$T/shim:$PATH" bash -c \
    'if command -v ip >/dev/null; then ip -br link; else for d in /sys/class/net/*; do f=$(cat "$d/flags"); [ $((f & 1)) = 1 ] && u=UP || u=DOWN; echo "${d##*/} $u"; done; fi')
  check "host wrapper (live): inside an Exec, only lo, and it is UP (the shared netns, not a new one)" \
    "$(awk '{print $1}' <<<"$links" | tr '\n' ' ')/$(grep -c '^lo .*UP' <<<"$links")" "lo /1"
  # iproute2 lists the named netns twice in mountinfo, one peer group under /run and under /run/netns (seen on the rig
  # 2026-12-31: shared:347 twice), so the check is that the Execs add none, not a count of one.
  mounts1=$(findmnt -n /run/netns/e26-host | wc -l | tr -d ' ')
  check "host wrapper (live): the Execs add no mount on /run/netns/e26-host (it is entered, not created)" \
    "$([ "$mounts0" -ge 1 ] && echo some)/$((mounts1 - mounts0))" "some/0"
  # review 5106278067: two Execs of one key that overlap both run, on the one overlay. The first writes /e26-a, says it
  # is up (a FIFO in the workspace), and holds until the second has written /e26-b and read /e26-a; then it reads
  # /e26-b. Each blocks on the other's event, never on a clock.
  h125=$(grep -c '^e26-host exit=125 ' "$HLOG" || true) # earlier checks' refusals are not this check's
  mkfifo "$WSR/$K/ready" "$WSR/$K/go"
  (cd "$WSR/$K" && env "${wenv[@]}" PATH="$T/shim:$PATH" bash -c \
    'echo a >/e26-a && echo up >/workspace/ready && read -r _ </workspace/go && cat /e26-b' >"$T/ov1.out" 2>&1
  echo $? >"$T/ov1.rc") &
  ov1=$!
  read -r _ <"$WSR/$K/ready" # the first Exec is inside its root, its namespace live
  ov2=$(cd "$WSR/$K" && env "${wenv[@]}" PATH="$T/shim:$PATH" bash -c 'echo b >/e26-b && cat /e26-a' 2>&1)
  ov2rc=$?
  echo go >"$WSR/$K/go"
  wait "$ov1"
  check "host wrapper (live): two overlapping Execs of one key both succeed, sharing its one overlay" \
    "$ov2rc/$ov2/$(cat "$T/ov1.rc")/$(cat "$T/ov1.out")/$(($(grep -c '^e26-host exit=125 ' "$HLOG" || true) - h125))" "0/a/0/b/0"
  rm -f "$WSR/$K/ready" "$WSR/$K/go"
  umount "$B/merged/$K"
else
  echo "  skip: host wrapper: a killed process group leaves no child (live; needs root, E26_LIVE_ROOTFS and netns e26-host)"
fi

# --- host-netns.sh on a fake ip -------------------------------------------------------------------------
# The fake keeps its state in $NSD: list (the namespaces) and <ns>.lo (up|down); EXTRA_LINK adds a link to show.
NSD=$T/ns
NP=$T/nspath
mkdir -p "$NSD" "$NP"
: >"$NSD/list"
cat >"$NP/ip" <<'S'
#!/usr/bin/env bash
echo "ip $*" >>"$NSD/calls"
case "$*" in
"netns list") cat "$NSD/list" ;;
"netns add "*) echo "$3" >>"$NSD/list"; echo down >"$NSD/$3.lo" ;;
"netns delete "*) grep -vx "$3" "$NSD/list" >"$NSD/list.new"; mv "$NSD/list.new" "$NSD/list"; rm -f "$NSD/$3.lo" ;;
"-n "*" link set lo up") echo up >"$NSD/$2.lo" ;;
"-n "*" -br link show")
  if [ "$(cat "$NSD/$2.lo")" = up ]; then echo "lo               UNKNOWN        00:00:00:00:00:00 <LOOPBACK,UP,LOWER_UP>"
  else echo "lo               DOWN           00:00:00:00:00:00 <LOOPBACK>"; fi
  [ -z "${EXTRA_LINK:-}" ] || echo "veth0@if2        UP             aa:bb:cc:dd:ee:ff <BROADCAST,MULTICAST,UP,LOWER_UP>" ;;
*) exit 1 ;;
esac
S
printf '#!/usr/bin/env bash\n[ "$1" = -n ] && shift\necho "sudo $*" >>"$NSD/calls"\nexec "$@"\n' >"$NP/sudo"
chmod +x "$NP"/*
M=$T/manifest.md
nsrun() { env PATH="$NP:$PATH" NSD="$NSD" E26_MANIFEST="$M" "$@" bash "$NETNS" "${NSV[@]}" >"$T/ns.out" 2>&1; echo $?; }
NSV=(status)
check "netns status: absent -> exit 1" "$(nsrun)/$(cat "$T/ns.out")" "1/e26-host absent"
NSV=(up)
rc=$(nsrun)
check "netns up: creates e26-host with lo up, no veth, no nft (ip netns add; ip -n e26-host link set lo up only)" \
  "$rc/$(grep -E '^ip netns add|^ip -n e26-host link' "$NSD/calls" | tr '\n' ';')/$(grep -c -E 'veth|nft|link add' "$NSD/calls")" \
  "0/ip netns add e26-host;ip -n e26-host link set lo up;/0"
check "netns up: one manifest line, its undo host-netns.sh down" \
  "$(grep -c ' | UNDO: ' "$M")/$(sed -n 's/^- .* | UNDO: //p' "$M")" "1/bash $NETNS down"
NSV=(status)
check "netns status: up with lo only -> exit 0" "$(nsrun)/$(cat "$T/ns.out")" "0/e26-host up links=lo"
NSV=(up)
: >"$NSD/calls"
check "netns up again: no change, no second manifest line" \
  "$(nsrun)/$(grep -c 'netns add' "$NSD/calls")/$(grep -c ' | UNDO: ' "$M")" "0/0/1"
NSV=(status)
check "netns status: another link in the namespace -> exit 1" "$(nsrun EXTRA_LINK=1)" "1"
NSV=(up)
check "netns up: present but not loopback-only -> exit 1, nothing changed" \
  "$(nsrun EXTRA_LINK=1)/$(grep -c ' | UNDO: ' "$M")" "1/1"
NSV=(down)
check "netns down: deletes e26-host; status then absent" "$(nsrun)/$(grep -c e26-host "$NSD/list")" "0/0"
NSV=(bogus)
check "netns: an unknown verb is usage (exit 2)" "$(nsrun)" "2"

# --- lib.sh: the e26-host arm -----------------------------------------------------------------------------
R=$T/e15-rig-test.e26
mkdir -p "$R"/{state,secrets,bin,logs,workspaces,snapshots}
echo fresh-metal >"$R/state/host_profile"
PINS=$T/pins.sh
printf 'E17B_MOCA_PIN=%s\nE24_MOCA_PIN=%s\n' 1717171717171717171717171717171717171717 2424242424242424242424242424242424242424 >"$PINS"
printf 'MemTotal:       402653184 kB\n' >"$T/meminfo"
# lsh EXPR [VAR=val ...]: lib.sh and points.sh sourced under the scratch root, fresh-metal, E24 and E17B unset
lsh() {
  local expr=$1
  shift
  env -u E17B -u E24 -u E26 -u E26_LIVE_ROOTFS E15_HOST_PROFILE=fresh-metal E15_ROOT="$R" E15_TEST_ROOT="$R" E15_TEST_PINS="$PINS" \
    E15_MEMINFO="$T/meminfo" E15_MANIFEST="$T/lib-m.md" "$@" \
    bash -c 'source "$1"; source "$2"; eval "$3"' _ "$RIG/lib.sh" "$RIG/points.sh" "$expr" 2>&1
}
check "lib.sh: E26=1 alone is E24=1 (exported): E24's pin, checkout, arms and the -e24 worker" \
  "$(lsh 'echo "$E15_MOCA_PIN ${E15_MOCA##*/} $(bash -c "echo \$E24 \$E17B \$E26")"; e15_is_arm e24-sbx && worker_bin e24-sbx | sed "s#.*/##"' E26=1 | tr '\n' ' ')" \
  "2424242424242424242424242424242424242424 moca-e24 1 1 1 microvm-worker-e24 "
check "lib.sh: E26=1 alone resolves as E24=1 E26=1 (every E15_, E17B, E24 and E26 variable)" \
  "$([ "$(lsh 'for v in $(compgen -v E15_; compgen -v E17B; compgen -v E24; compgen -v E26); do declare -p "$v"; done' E26=1 | sha256sum)" = "$(lsh 'for v in $(compgen -v E15_; compgen -v E17B; compgen -v E24; compgen -v E26); do declare -p "$v"; done' E24=1 E26=1 | sha256sum)" ] && echo same || echo differ)" "same"
check "lib.sh: e26-host is an arm under E26=1 on fresh-metal only (not E24=1 alone, not aws-prelim); point default runs it" \
  "$(lsh 'e15_is_arm e26-host && echo yes; e15_point_arms default' E26=1 | tr '\n' '|')/$(lsh 'e15_is_arm e26-host || echo no; e15_point_arms default' E24=1 | tr '\n' '|')/$(lsh 'e15_is_arm e26-host || echo no' E26=1 E15_HOST_PROFILE=aws-prelim E15_ROOT="$T/e15-rig-test.aws" E15_TEST_ROOT="$T/e15-rig-test.aws")" \
  "yes|e24-resident e24-sbx e24-lease control e26-host|/no|e24-resident e24-sbx e24-lease control|/no"
check "lib.sh: with E26 unset no E26 variable is defined (E24=1 or nothing), and E26=0 is unset" \
  "$(lsh 'compgen -v E26 | wc -l | tr -d " "' E24=1)/$(lsh 'compgen -v E26 | wc -l | tr -d " "')/$(lsh 'compgen -v E26_ | wc -l | tr -d " "; e15_is_arm e26-host || echo no' E26=0 | tr '\n' ' ')" \
  "0/0/0 no "
check "lib.sh: e26-host's worker is \$E15_BIN/e26-worker, its warm-up 1200 s; refused with E26 unset" \
  "$(lsh 'worker_bin e26-host; e15_default_warmup e26-host' E26=1 | sed "s#$R/##" | tr '\n' ' ')/$(lsh '(worker_bin e26-host) >/dev/null 2>&1; echo $?' E24=1)" \
  "bin/e26-worker 1200 /1"
mkdir -p "$T/rung"
lsh "worker_env e26-host '$T/rung/worker.env'" E26=1 >/dev/null
WE=$T/rung/worker.env
check "lib.sh: e26-host unit env has the shim first on PATH and the workspace root" \
  "$(sed -n 's/^PATH=//p' "$WE" | cut -d: -f1)/$(sed -n 's/^SH_WORKSPACE_ROOT=//p' "$WE")" "$R/e26/shim/$R/workspaces/e26-host"
check "lib.sh: e26-host unit env: E24's relay settings and slots, the wrapper's settings, the host log in the rung dir, no VM knob" \
  "$(grep -cxE "RELAY_ADDR=127.0.0.1:9643|RELAY_TLS=false|SANDBOX_ID=e15|WORKER_MAX_CONCURRENT=1024|SH_WORKSPACE_IDLE=24h|E26_GUEST_WS=/workspace|E26_WS_ROOT=$R/workspaces/e26-host|E26_ROOTFS=$R/e26/rootfs|E26_HOST_LOG=$T/rung/host-exec.log" "$WE")/$(grep -cE '^SH_(VMM|SNAPSHOT|JAILER|FIRECRACKER|CHROOT|GUEST_RAM|STANDBY|MAX_)' "$WE")" \
  "9/0"
check "lib.sh: e26-host unit env: PATH after the shim is systemd's default (an EnvironmentFile does not expand \$PATH)" \
  "$(sed -n 's/^PATH=//p' "$WE" | cut -d: -f2-)" "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
check "lib.sh: worker_env e26-host refused with E26 unset" "$(lsh "(worker_env e26-host '$T/rung/x.env') >/dev/null 2>&1; echo \$?" E24=1)" "1"
check "lib.sh: E26_GUEST_WS is /workspace (the leaf's /sbin/init: agent --workdir /workspace)" \
  "$(lsh 'echo $E26_GUEST_WS $E26_NETNS $E26_HOST_SLICE' E26=1)" "/workspace e26-host e15-host.slice"

# start_worker e26-host: fake sudo records systemd-run's argv and writes the reference worker's banner and attach line
# to its StandardOutput file; systemctl reports nothing active; host-netns.sh status is the fake ip's (up, from above).
SW=$T/swpath
mkdir -p "$SW"
cat >"$SW/sudo" <<S
#!/usr/bin/env bash
[ "\$1" = -n ] && shift
case "\$1" in
systemd-run)
  echo "\$*" >>"$T/sysd.log"
  for a; do case "\$a" in StandardOutput=file:*)
    printf '2026/12/30 10:00:00 worker: relay=127.0.0.1:9643 sandbox_id=e15 tls=false capacity=1024 caps=[bash] labels=map[] workspace_root=%s workspace_idle=24h0m0s\n2026/12/30 10:00:00 worker: attached, serving execs\n' "$R/workspaces/e26-host" >"\${a#StandardOutput=file:}" ;;
  esac; done ;;
systemctl) exit 0 ;;
*) exec "\$@" ;;
esac
S
printf '#!/usr/bin/env bash\nexit 1\n' >"$SW/systemctl"
# findmnt -rn -o OPTIONS -M DIR: the rootfs's mount options, from $T/ro.state (default ro,relatime; "none": no mount)
cat >"$SW/findmnt" <<S
#!/usr/bin/env bash
st=\$(cat "$T/ro.state" 2>/dev/null || echo ro,relatime)
[ "\$st" != none ] || exit 1
echo "\$st"
S
chmod +x "$SW"/*
NSV=(up)
nsrun >/dev/null
mkdir -p "$R/e26/shim" "$R/e26/rootfs/bin"
printf '#!/bin/sh\n' >"$R/bin/e26-worker"
cp "$WRAP" "$R/e26/shim/bash"
printf '#!/bin/sh\n' >"$R/e26/rootfs/bin/bash"
chmod +x "$R/bin/e26-worker" "$R/e26/shim/bash" "$R/e26/rootfs/bin/bash"
: >"$T/sysd.log"
lsh "start_worker e26-host '$T/rung'" E26=1 PATH="$SW:$NP:$PATH" NSD="$NSD" >"$T/sw.out"
check "lib.sh: the e26-host unit runs e26-worker as root (no User=) with both env files, no /dev/kvm, and attaches" \
  "$?/$(grep -c -- "--unit=e15-worker.service --slice=e15-vms.slice .*EnvironmentFile=$R/secrets/worker.env -p EnvironmentFile=$T/rung/worker.env .* $R/bin/e26-worker\$" "$T/sysd.log")/$(grep -c -e 'User=' -e '/dev/kvm' -e 'LimitMEMLOCK' "$T/sysd.log")" \
  "0/1/0"
rm "$R/e26/shim/bash"
lsh "start_worker e26-host '$T/rung'" E26=1 PATH="$SW:$NP:$PATH" NSD="$NSD" >"$T/sw.out"
check "lib.sh: the e26-host unit is not started without the shim (names it)" \
  "$?/$(grep -c "no shim $R/e26/shim/bash" "$T/sw.out")" "1/1"
cp "$WRAP" "$R/e26/shim/bash"
chmod 0755 "$R/e26/shim/bash"
for st in rw,relatime none; do
  echo "$st" >"$T/ro.state"
  : >"$T/sysd.log"
  lsh "start_worker e26-host '$T/rung'" E26=1 PATH="$SW:$NP:$PATH" NSD="$NSD" >"$T/sw.out"
  check "lib.sh: the e26-host unit is not started when the rootfs is not mounted read-only ($st)" \
    "$?/$(grep -c 'is not mounted read-only' "$T/sw.out")/$(grep -c . "$T/sysd.log")" "1/1/0"
done
rm -f "$T/ro.state"
NSV=(down)
nsrun >/dev/null
: >"$T/sysd.log"
lsh "start_worker e26-host '$T/rung'" E26=1 PATH="$SW:$NP:$PATH" NSD="$NSD" >"$T/sw.out"
check "lib.sh: the e26-host unit is not started without the netns (host-netns.sh status)" \
  "$?/$(grep -c 'netns e26-host is not up' "$T/sw.out")/$(grep -c . "$T/sysd.log")" "1/1/0"

# e26_host_seed: one directory copy of the template tree per key, the uppers wiped (fake cp: drops --reflink).
CP=$T/cppath
mkdir -p "$CP"
printf '#!/usr/bin/env bash\nargs=(); for a; do case "$a" in --reflink=*) ;; *) args+=("$a") ;; esac; done\nexec /bin/cp "${args[@]}"\n' >"$CP/cp"
printf '#!/usr/bin/env bash\n[ "$1" = -n ] && shift\nexec "$@"\n' >"$CP/sudo"
# mount, umount, mountpoint: the host's mount table in $T/ovl.state (one mount point per line), every mount and umount
# in $T/ovl.log; FAKE_UMOUNT_FAIL=1: umount fails
cat >"$CP/mount" <<S
#!/usr/bin/env bash
echo "mount \$*" >>"$T/ovl.log"
echo "\${@: -1}" >>"$T/ovl.state"
S
cat >"$CP/umount" <<S
#!/usr/bin/env bash
echo "umount \$*" >>"$T/ovl.log"
[ -z "\${FAKE_UMOUNT_FAIL:-}" ] || exit 1
grep -vxF "\$1" "$T/ovl.state" >"$T/ovl.state.new"
mv "$T/ovl.state.new" "$T/ovl.state"
S
cat >"$CP/mountpoint" <<S
#!/usr/bin/env bash
grep -qxF "\$2" "$T/ovl.state"
S
chmod +x "$CP"/*
: >"$T/ovl.state"
: >"$T/ovl.log"
TPL=$R/e26/template-ws/template
mkdir -p "$TPL/project/src" "$R/e26/upper/e15-old-0-0/upper" "$R/workspaces/e26-host/e15-old-0-0" "$R/e26/merged/e15-old-0-0"
echo "$R/e26/merged/e15-old-0-0" >"$T/ovl.state" # an earlier rung's overlay, still mounted
echo data >"$TPL/project/src/a.py"
echo ok >"$TPL/README"
: >"$T/lib-m.md"
lsh 'e15_point default; e26_host_seed "$(e26_template_ws)" r2 2 3' E26=1 PATH="$CP:$PATH" >"$T/seed.out"
check "lib.sh: e26_host_seed copies the template tree per key (N=2, K=3: six e15-r2-s-q), wipes earlier uppers and workspaces" \
  "$?/$(find "$R/workspaces/e26-host" -mindepth 1 -maxdepth 1 | sed 's#.*/##' | sort | tr '\n' ' ')/$(cat "$R/workspaces/e26-host/e15-r2-1-2/project/src/a.py")/$(find "$R/e26/upper" -mindepth 1 -maxdepth 1 ! -name 'e15-r2-*' ! -name e26-banner-probe | wc -l | tr -d ' ')" \
  "0/e15-r2-0-0 e15-r2-0-1 e15-r2-0-2 e15-r2-1-0 e15-r2-1-1 e15-r2-1-2 /data/0"
check "lib.sh: e26_host_seed mounts one overlay per key host-wide (six keys and the banner probe's), each on its own upper and work (review 5106278067)" \
  "$(grep -c '^mount -t overlay ' "$T/ovl.log")/$(sort "$T/ovl.state" | sed "s#^$R/e26/merged/##" | tr '\n' ' ')/$(grep -cxF "mount -t overlay overlay -o lowerdir=$R/e26/rootfs,upperdir=$R/e26/upper/e15-r2-1-2/upper,workdir=$R/e26/upper/e15-r2-1-2/work $R/e26/merged/e15-r2-1-2" "$T/ovl.log")" \
  "7/e15-r2-0-0 e15-r2-0-1 e15-r2-0-2 e15-r2-1-0 e15-r2-1-1 e15-r2-1-2 e26-banner-probe /1"
check "lib.sh: e26_host_seed unmounts an earlier rung's overlay first, and records the mounts in the manifest with their undo, before them" \
  "$(head -1 "$T/ovl.log")/$(grep "e26-host: 7 key overlays mounted host-wide at $R/e26/merged/<key> " "$T/lib-m.md" | grep -cF "| UNDO: for d in $R/e26/merged/*; do if mountpoint -q \"\$d\"; then sudo -n umount \"\$d\"; fi; done")" \
  "umount $R/e26/merged/e15-old-0-0/1"
# the UNDO replayed as teardown.sh replays it (bash -c, unprivileged, sudo -n for the umount): with nothing mounted
# it succeeds (no Retry section); with one key still mounted it unmounts it
cp "$T/ovl.state" "$T/ovl.saved"
grep 'e26-host: 7 key overlays mounted host-wide' "$T/lib-m.md" >"$T/td-m.md"
: >"$T/ovl.state"
: >"$T/ovl.log"
tdrun() {
  env -u E26 E15_HOST_PROFILE=fresh-metal E15_ROOT="$R" E15_TEST_ROOT="$R" E15_TEST_PINS="$PINS" E15_MEMINFO="$T/meminfo" \
    E15_MANIFEST="$T/td-m.md" E15_TEARDOWN_VERIFY=0 PATH="$CP:$PATH" bash "$RIG/teardown.sh" >"$T/td.out" 2>&1
  echo $?
}
check "lib.sh: the overlays' UNDO, replayed by teardown.sh with nothing mounted, exits 0 (no Retry section, no umount)" \
  "$(tdrun)/$(grep -c '^## Retry' "$T/td-m.md")/$(grep -c 'replayed (exit 0): for d in' "$T/td-m.md")/$(grep -c . "$T/ovl.log")" "0/0/1/0"
grep 'e26-host: 7 key overlays mounted host-wide' "$T/lib-m.md" >"$T/td-m.md"
echo "$R/e26/merged/e15-r2-0-1" >"$T/ovl.state"
check "lib.sh: the overlays' UNDO, replayed by teardown.sh, unmounts a key still mounted (sudo -n umount)" \
  "$(tdrun)/$(cat "$T/ovl.log")/$(grep -c . "$T/ovl.state")" "0/umount $R/e26/merged/e15-r2-0-1/0"
# nscost.sh (bring-up): N scratch overlays mounted for the unshare -m timing, recorded first, all gone after
: >"$T/ovl.state"
: >"$T/ovl.log"
printf '#!/usr/bin/env bash\necho "unshare $*" >>"%s"\n' "$T/ovl.log" >"$CP/unshare"
chmod +x "$CP/unshare"
: >"$T/nsc-m.md"
nsc=$(env PATH="$CP:$PATH" E24_MANIFEST="$T/nsc-m.md" E26_NSCOST_DIR="$T/nscost" E26_NSCOST_REPS=3 bash "$E26R/nscost.sh" 4 2>&1)
check "nscost.sh: times unshare -m true at 0 and at N overlays, mounts N, unmounts all, removes its dir, manifest first" \
  "$?/$(sed -E 's/[0-9]+\.[0-9]+ ms/<t> ms/g' <<<"$nsc")/$(grep -c '^mount -t overlay ' "$T/ovl.log")/$(grep -c '^unshare -m true$' "$T/ovl.log")/$(grep -c . "$T/ovl.state")/$([ -e "$T/nscost" ] && echo dir)/$(grep -c "4 scratch overlays mounted at $T/nscost/m/<i> .* | UNDO: for d in $T/nscost/m/\*; do if mountpoint" "$T/nsc-m.md")" \
  "0/nscost: unshare -m true: 0 overlays <t> ms, 4 overlays <t> ms (median of 3)/4/6/0//1"
mv "$T/ovl.saved" "$T/ovl.state" # the seed's seven mounts again, for the unmount checks below
lsh 'e26_host_unmount e26-banner-probe' E26=1 PATH="$CP:$PATH" >/dev/null
check "lib.sh: e26_host_unmount KEY unmounts that key's overlay only (the banner probe's), one manifest note" \
  "$?/$(grep -c . "$T/ovl.state")/$(grep -c "$R/e26/merged/e26-banner-probe" "$T/ovl.state")/$(grep -c "e26-host: 1 key overlay(s) unmounted from $R/e26/merged (e26-banner-probe)" "$T/lib-m.md")" "0/6/0/1"
lsh 'e26_host_unmount' E26=1 PATH="$CP:$PATH" >/dev/null
check "lib.sh: e26_host_unmount unmounts every key's overlay at the rung's end, one manifest note" \
  "$?/$(grep -c . "$T/ovl.state")/$(grep -c "e26-host: 6 key overlay(s) unmounted from $R/e26/merged\$" "$T/lib-m.md")" "0/0/1"
echo "$R/e26/merged/e15-r2-0-0" >"$T/ovl.state"
lsh 'e26_host_unmount' E26=1 PATH="$CP:$PATH" FAKE_UMOUNT_FAIL=1 >/dev/null
check "lib.sh: e26_host_unmount returns 1 when an unmount fails, and says so in the manifest" \
  "$?/$(grep -c 'an unmount FAILED' "$T/lib-m.md")" "1/1"
lsh 'e15_point default; e26_host_seed "$(e26_template_ws)" r3 1 1' E26=1 PATH="$CP:$PATH" FAKE_UMOUNT_FAIL=1 >"$T/seed.out"
check "lib.sh: e26_host_seed refuses while an overlay stays mounted (umount fails): nothing removed, nothing mounted" \
  "$?/$(grep -c 'is still mounted' "$T/seed.out")/$(find "$R/workspaces/e26-host" -mindepth 1 -maxdepth 1 -name 'e15-r2-*' | wc -l | tr -d ' ')/$(grep -c . "$T/ovl.state")" \
  "1/1/6/1"
rm -f "$T/ovl.state"
lsh 'e26_host_seed "$E26_TEMPLATE_WS/none" r3 1 1' E26=1 PATH="$CP:$PATH" >"$T/seed.out"
check "lib.sh: e26_host_seed without a template tree dies, naming setup.sh" "$?/$(grep -c 'no template tree .*run E26=1 setup.sh' "$T/seed.out")" "1/1"

# e26_host_banner_check WORKER_LOG HOST_LOG
BW=$T/bw.log
BH=$T/bh.log
banner() { printf '2026/12/30 10:00:00 worker: relay=127.0.0.1:9643 sandbox_id=e15 tls=false capacity=1024 caps=[bash base64 file python3 git] labels=map[] workspace_root=%s workspace_idle=24h0m0s\n' "$1" >"$BW"; }
sline() { printf '%s\n' "$1" >"$BH"; }
good="e26-host start root=$R/e26/rootfs slice=e15-host.slice quota=100% netns=e26-host ws=$R/workspaces/e26-host/e26-banner-probe pid=4242"
bc() { lsh "e26_host_banner_check '$BW' '$BH' && echo pass" E26=1 | tail -1; }
banner "$R/workspaces/e26-host"
sline "$good"
check "lib.sh: banner check passes the reference worker's banner and a full start line" "$(bc)" "pass"
sline "${good/ quota=100%/}"
check "lib.sh: banner check refuses a start line without quota" "$(bc | grep -c 'first start line has no quota=100%')" "1"
sline "${good/quota=100%/quota=200%}"
check "lib.sh: banner check refuses another quota" "$(bc | grep -c 'no quota=100%')" "1"
for f in "root=$R/e26/rootfs" "slice=e15-host.slice" "netns=e26-host" "pid=4242"; do
  sline "${good/ $f/}"
  check "lib.sh: banner check refuses a start line without ${f%%=*}" "$(bc | grep -c "first start line has no ${f%%=*}=")" "1"
done
sline "${good/ws=$R\/workspaces\/e26-host/ws=\/tmp}"
check "lib.sh: banner check refuses a start line whose ws is not under the workspace root" "$(bc | grep -c 'no ws= under')" "1"
: >"$BH"
check "lib.sh: banner check refuses no start line" "$(bc | grep -c 'no wrapper start line')" "1"
sline "$good"
banner /srv/e15/workspaces
check "lib.sh: banner check refuses a banner with another workspace root" "$(bc | grep -c 'does not show workspace_root=')" "1"
: >"$BW"
check "lib.sh: banner check refuses no banner" "$(bc | grep -c 'no reference worker banner')" "1"
# e26_host_leftover OUT CGROUP_DIR: a fake e15-host.slice with two scopes, one holding two pids and one a nested cgroup
HC=$T/cg/e15-host.slice
mkdir -p "$HC/run-a.scope" "$HC/run-b.scope/sub"
printf '101\n102\n' >"$HC/run-a.scope/cgroup.procs"
: >"$HC/run-b.scope/cgroup.procs"
printf '201\n' >"$HC/run-b.scope/sub/cgroup.procs"
: >"$HC/cgroup.procs"
mkdir -p "$T/lrung"
printf 'e26-host start root=/r slice=e15-host.slice quota=100%% netns=e26-host ws=/w/a pid=1\ne26-host exit=125 ws=/w/a pid=2 step=mountpoint -q /m/a\ne26-host exit=125 ws=/w/b pid=3 step=mount --bind /m/b /m/b\n' >"$T/lrung/host-exec.log"
lsh "e26_host_leftover '$T/lrung/left.json' '$HC'; e26_host_leftover '$T/cg/left0.json' '$T/cg/none'" E26=1 >/dev/null
check "lib.sh: e26_host_leftover records the scopes and tasks still in e15-host.slice, and the wrapper's exit 125s from the rung's host-exec.log (an absent slice and log as none)" \
  "$(cat "$T/lrung/left.json")/$(cat "$T/cg/left0.json")" \
  '{"slice": "e15-host.slice", "present": true, "scopes": 2, "tasks": 3, "exit125": 2}/{"slice": "e15-host.slice", "present": false, "scopes": 0, "tasks": 0, "exit125": 0}'
check "rung.sh: an e26-host rung writes host-leftover.json, then unmounts the key overlays, before its final stop_rung_units" \
  "$(grep -A2 '\[ "\$ARM" != e26-host \] || e26_host_leftover "\$DIR/host-leftover.json"' "$RIG/rung.sh" | tail -2 | cut -c1-45 | tr '\n' ';')" \
  '[ "$ARM" != e26-host ] || e26_host_unmount ||;stop_rung_units;'
check "rung.sh: the banner probe's overlay is unmounted before its workspace and upper are removed" \
  "$(grep -A1 'e26_host_unmount "\$E26_PROBE_KEY"' "$RIG/rung.sh" | tail -1 | grep -c 'sudo -n rm -rf "${E26_HOST_WS_ROOT:?}/$E26_PROBE_KEY"')" "1"
check "lib.sh: stop_rung_units stops e15-host.slice under E26=1 only" \
  "$(grep -c 'stop_e15_unit "$E26_HOST_SLICE"' "$RIG/lib.sh")/$(grep -A6 '^stop_rung_units()' "$RIG/lib.sh" | grep -c '"${E26:-}" != 1 ] || stop_e15_unit "$E26_HOST_SLICE"')" "1/1"

# --- setup.sh 8d (the midduty corpus) and 8e (the host arm) ---------------------------------------------------------
# blk START END: the setup.sh block from the line matching START to the next matching END
blk() { sed -n "/$1/,/$2/p" "$RIG/setup.sh"; }
SN8D=$(blk '^# --- 8d. the midduty corpus' '^fi$')
SN8E=$(blk '^# --- 8e. ' '^# end e26 host arm$')
check "setup.sh: the 8d and 8e blocks exist" "$([ -n "$SN8D" ] && [ -n "$SN8E" ] && echo present)" "present"
# srun SNIPPET [VAR=val ...]: a setup.sh block under the scratch root (METAL=1), lib.sh and points.sh sourced
srun() {
  local sn=$1
  shift
  rm -f "$R/state/artifacts"
  lsh "set -e; METAL=\${METAL:-1}; GOENV_USER=(GOFLAGS=-mod=mod); $sn" "$@" >"$T/srun.out"
  echo "rc=$?"
}
MD=$R/corpora/midduty
mkmd() { # [REPORT_SHA [FILE_SHA]]: a staged midduty corpus with its report and sha256 file
  mkdir -p "$MD"
  printf '{"session": "m"}\n' >"$MD/corpus.jsonl"
  local s
  s=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$MD/corpus.jsonl")
  printf '{"corpus_sha256": "%s"}\n' "${1:-$s}" >"$MD/corpus-report.json"
  printf '%s  corpus.jsonl\n' "${2:-$s}" >"$MD/corpus.jsonl.sha256"
}
check "setup.sh 8d: under E26=1, none staged -> a note, no artifact" \
  "$(srun "$SN8D" E26=1)/$(grep -c 'note: no .*midduty/corpus.jsonl staged' "$T/srun.out")/$(grep -c midduty "$R/state/artifacts" 2>/dev/null || echo 0)" "rc=0/1/0"
mkmd
check "setup.sh 8d: under E26=1 a matching corpus is recorded (state/artifacts corpus-midduty)" \
  "$(srun "$SN8D" E26=1)/$(cut -d' ' -f1,3 "$R/state/artifacts" | sed "s#$R/##")" "rc=0/corpus-midduty corpora/midduty/corpus.jsonl"
mkmd 0000000000000000000000000000000000000000000000000000000000000000
check "setup.sh 8d: a report sha256 mismatch dies" "$(srun "$SN8D" E26=1)/$(grep -c "is not its report's corpus_sha256" "$T/srun.out")" "rc=1/1"
mkmd "" 0000000000000000000000000000000000000000000000000000000000000000
check "setup.sh 8d: a corpus.jsonl.sha256 mismatch dies" "$(srun "$SN8D" E26=1)/$(grep -c "is not corpus.jsonl.sha256's" "$T/srun.out")" "rc=1/1"
mkmd
rm "$MD/corpus.jsonl.sha256"
check "setup.sh 8d: no corpus.jsonl.sha256 dies" "$(srun "$SN8D" E26=1)/$(grep -c 'no corpus.jsonl.sha256' "$T/srun.out")" "rc=1/1"
check "setup.sh 8d: with E26 unset (E24=1) or on aws-prelim nothing runs" \
  "$(srun "$SN8D" E24=1)/$(wc -c <"$T/srun.out" | tr -d ' ')/$(srun "$SN8D" E26=1 METAL=0)/$(wc -c <"$T/srun.out" | tr -d ' ')" "rc=0/0/rc=0/0"
rm -rf "$MD"

# 8e: fake go (records its args, writes the binary), mount (a loop mount of IMG copies IMG.tree), umount, mountpoint,
# sudo (exec through), and the fake ip for host-netns.sh.
SP=$T/setpath
mkdir -p "$SP"
cat >"$SP/go" <<S
#!/usr/bin/env bash
echo "go \$* (in \$PWD)" >>"$T/go.log"
while [ "\$1" != -o ]; do shift; done
printf '#!/bin/sh\n# built\n' >"\$2"; chmod +x "\$2"
S
# mount: -o loop,ro IMG DIR copies IMG.tree; --bind D D and -o remount,bind,ro D keep D's state in $T/mnt.state
# ("rw" or "ro"), which findmnt -M D reports (only for the rootfs; nothing else is a mount point here).
cat >"$SP/mount" <<S
#!/usr/bin/env bash
echo "mount \$*" >>"$T/mount.log"
case "\$1 \$2" in
"-o loop,ro") cp -R "\$3.tree/." "\$4/" ;;
"--bind \$3") [ "\$2" = "\$3" ] && echo rw >"$T/mnt.state" ;;
"-o remount,bind,ro") [ -f "$T/mnt.state" ] && echo ro >"$T/mnt.state" ;;
*) exit 1 ;;
esac
S
cat >"$SP/findmnt" <<S
#!/usr/bin/env bash
[ -f "$T/mnt.state" ] || exit 1
case "\$*" in *"-M $R/e26/rootfs"*) ;; *) exit 1 ;; esac
case "\$*" in *OPTIONS*) echo "\$(cat "$T/mnt.state"),relatime" ;; *) echo "$R/e26/rootfs" ;; esac
S
cat >"$SP/umount" <<S
#!/usr/bin/env bash
echo "umount \$*" >>"$T/mount.log"
d=\${@: -1}; rm -rf "\$d"/* "\$d"/.[!.]* 2>/dev/null; exit 0
S
printf '#!/usr/bin/env bash\nexit 1\n' >"$SP/mountpoint"
printf '#!/usr/bin/env bash\n[ "$1" = -n ] && shift\nexec "$@"\n' >"$SP/sudo"
chmod +x "$SP"/*
mkdir -p "$R/moca-e24/remote-worker" "$R/template" "$R/logs"
LEAF=$R/snapshots/e17b-24242424-1024
mkdir -p "$LEAF/rootfs.tree/usr/bin" "$LEAF/rootfs.tree/workspace" "$R/template/workspace.img.tree/project"
ln -s usr/bin "$LEAF/rootfs.tree/bin"
printf '#!/bin/sh\n' >"$LEAF/rootfs.tree/usr/bin/bash"
chmod +x "$LEAF/rootfs.tree/usr/bin/bash"
: >"$LEAF/rootfs"
printf '{"rootfs_sha256": "sha256:feed"}\n' >"$LEAF/manifest.json"
echo tree >"$R/template/workspace.img.tree/project/file"
echo image >"$R/template/workspace.img"
rm -rf "$R/e26" "$R/bin/e26-worker" "$R/state/go-e26-worker"
: >"$NSD/list"
: >"$T/go.log"
: >"$T/mount.log"
: >"$T/lib-m.md"
erun() { srun "$SN8E" E26=1 PATH="$SP:$NP:$PATH" NSD="$NSD"; }
rc=$(erun)
check "setup.sh 8e: builds e26-worker from remote-worker/cmd/worker in the E24 checkout, stamped with the pin" \
  "$rc/$(sed "s#$R/##g" "$T/go.log")/$(cat "$R/state/go-e26-worker")" \
  "rc=0/go build -o bin/e26-worker ./cmd/worker (in moca-e24/remote-worker)/2424242424242424242424242424242424242424"
check "setup.sh 8e: extracts the leaf rootfs and the default template tree read-only (loop,ro), each stamped" \
  "$(grep -c '^mount -o loop,ro' "$T/mount.log")/$([ -x "$R/e26/rootfs/bin/bash" ] && echo rootfs)/$(cat "$R/e26/template-ws/template/project/file")/$(cat "$R/state/e26-rootfs")/$([ -f "$R/state/e26-template" ] && echo 1)" \
  "2/rootfs/tree/sha256:feed/1"
check "setup.sh 8e: binds the rootfs onto itself and remounts it read-only, its UNDO in the manifest before the mount" \
  "$(grep -E '^mount (--bind|-o remount)' "$T/mount.log" | sed "s#$R/##g" | tr '\n' ';')/$(cat "$T/mnt.state")/$(grep -c "bind-mount $R/e26/rootfs read-only onto itself .* | UNDO: if mountpoint -q $R/e26/rootfs; then sudo -n umount $R/e26/rootfs; fi" "$T/lib-m.md")" \
  "mount --bind e26/rootfs e26/rootfs;mount -o remount,bind,ro e26/rootfs;/ro/1"
check "setup.sh 8e: installs host-exec.sh as e26/shim/bash (0755), makes the overlay's mount point and the uppers' dir" \
  "$(cmp -s "$WRAP" "$R/e26/shim/bash" && echo same)/$(stat -c %a "$R/e26/shim/bash" 2>/dev/null || stat -f %Lp "$R/e26/shim/bash")/$([ -d "$R/e26/merged" ] && [ -d "$R/e26/upper" ] && echo dirs)" \
  "same/755/dirs"
check "setup.sh 8e: brings the netns up (loopback only) with its manifest UNDO" \
  "$(grep -c e26-host "$NSD/list")/$(grep -c "| UNDO: bash $NETNS down" "$T/lib-m.md")" "1/1"
check "setup.sh 8e: PURGE lines for the worker, the rootfs, the template tree and the shim; artifacts recorded" \
  "$(grep -c ' | PURGE: ' "$T/lib-m.md")/$(cut -d' ' -f1 "$R/state/artifacts" | sort | tr '\n' ' ')" "4/e26-rootfs e26-shim e26-worker "
: >"$T/go.log"
: >"$T/mount.log"
rc=$(erun)
check "setup.sh 8e: a second run changes nothing (no build, no mount, no new manifest line)" \
  "$rc/$(wc -c <"$T/go.log" | tr -d ' ')/$(wc -c <"$T/mount.log" | tr -d ' ')/$(grep -c ' | PURGE: \| UNDO: ' "$T/lib-m.md")" "rc=0/0/0/6"
echo rw >"$T/mnt.state"
: >"$T/mount.log"
rc=$(erun)
check "setup.sh 8e: a bind left read-write (a half-done run) is remounted ro, no second bind, no second UNDO line" \
  "$rc/$(sed "s#$R/##g" "$T/mount.log" | tr '\n' ';')/$(cat "$T/mnt.state")/$(grep -c 'read-only onto itself' "$T/lib-m.md")" \
  "rc=0/mount -o remount,bind,ro e26/rootfs;/ro/1"
rm -f "$T/mnt.state"
: >"$T/mount.log"
rc=$(erun)
check "setup.sh 8e: after a reboot (no bind) the bind goes back on; the UNDO line is not repeated in the cycle" \
  "$rc/$(grep -c '^mount --bind' "$T/mount.log")/$(cat "$T/mnt.state")/$(grep -c 'read-only onto itself' "$T/lib-m.md")" "rc=0/1/ro/1"
echo 1111111111111111111111111111111111111111 >"$R/state/go-e26-worker"
rc=$(erun)
check "setup.sh 8e: refuses to overwrite an e26-worker built at another pin" \
  "$rc/$(grep -c 'refusing to overwrite .*e26-worker: it was built at 1111' "$T/srun.out")" "rc=1/1"
echo 2424242424242424242424242424242424242424 >"$R/state/go-e26-worker"
check "setup.sh 8e: with E26 unset (E24=1) nothing runs" "$(srun "$SN8E" E24=1 PATH="$SP:$NP:$PATH")/$(wc -c <"$T/srun.out" | tr -d ' ')" "rc=0/0"

echo
if [ "$fails" -eq 0 ]; then echo "host.test.sh: all checks passed"; else echo "host.test.sh: $fails check(s) FAILED"; fi
[ "$fails" -eq 0 ]
