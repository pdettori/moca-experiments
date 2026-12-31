#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/host-netns.sh up|down|status -- the named network namespace e26-host that every
# e26-host Exec enters (host-exec.sh: nsenter --net=/run/netns/e26-host, which joins this namespace; never
# `unshare --net=FILE`, which makes a new one and mounts it over FILE; SPEC §5 item 2, decision D3).
#
# The guests' egress, as the rig gives it to E24's VMs, read on the rig (<RIG_IP>, read-only) at Task 4 Step 1:
#   - E15's worker_env (rig/lib.sh) never sets MOCA_EGRESS_CONTROL_SOCK, the only switch for guest egress in moca's
#     vmpool at 55236bf (remote-worker/internal/vmpool/launcher_env.go): without it no VM gets an egress listener;
#   - a Firecracker guest has no network device (the leaf's /sbin/init: "the guest has no network device, so loopback
#     is the guest itself"); its HTTPS_PROXY points at the in-guest forwarder on 127.0.0.1:3128, whose vsock splice
#     has no host listener;
#   - `nft list ruleset` and `iptables-save` print nothing, no moca-egress process or unit runs, no netns exists.
# So the allowlist the VMs see is empty: loopback only. This namespace copies that: lo up, no veth, no nft (a network
# call fails in both arms the same way).
#
#   up      create e26-host with only lo, up. Recorded in the manifest (E15's line format) with `down` as the undo,
#           before the change. Already up as expected: nothing changes, nothing is recorded. Present but not as
#           expected (lo down or another link): exit 1, nothing changed.
#   down    delete e26-host (absent: nothing to do).
#   status  "e26-host up links=lo" and exit 0 when it exists with lo up and no other link; else the state and exit 1.
#
# The manifest is E15's (E15_MANIFEST, default ~/e15-manifest.md); E26_MANIFEST overrides it. `ip` runs with sudo -n
# unless this runs as root. Never touches any other namespace, link or rule set.
set -euo pipefail
USAGE="usage: host-netns.sh up|down|status"
NS=e26-host
MANIFEST=${E26_MANIFEST:-${E15_MANIFEST:-$HOME/e15-manifest.md}}
SELF=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")
S=()
[ "$(id -u)" = 0 ] || S=(sudo -n)

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
m_line() {
  [ -f "$MANIFEST" ] || printf '# E15 rig manifest (%s)\n\nEvery change E15 makes on this host, in order, with its undo.\n' \
    "$(hostname 2>/dev/null || echo host)" >"$MANIFEST"
  printf -- '- %s %s\n' "$(utc)" "$1" >>"$MANIFEST"
}
present() { "${S[@]}" ip netns list 2>/dev/null | awk '{print $1}' | grep -qx "$NS"; }
# links: "NAME STATE FLAGS" per link in the namespace (ip -br link show).
links() { "${S[@]}" ip -n "$NS" -br link show 2>/dev/null | awk '{print $1, $2, $NF}'; }
# state: "up links=lo" when only lo exists and is up, else "links=<names> lo=<up|down>".
state() {
  local names lo
  names=$(links | awk '{print $1}' | paste -sd, -)
  lo=down
  links | awk '$1 == "lo" && $3 ~ /[<,]UP[,>]/ {f = 1} END {exit !f}' && lo=up
  if [ "$names" = lo ] && [ "$lo" = up ]; then echo "up links=lo"; else echo "links=${names:-none} lo=$lo"; fi
}

case "${1:-}" in
status)
  present || {
    echo "$NS absent"
    exit 1
  }
  st=$(state)
  echo "$NS $st"
  [ "$st" = "up links=lo" ]
  ;;
up)
  if present; then
    st=$(state)
    [ "$st" = "up links=lo" ] || {
      echo "host-netns.sh: $NS exists but is not loopback-only ($st); run down first" >&2
      exit 1
    }
    echo "$NS already up (links=lo)"
    exit 0
  fi
  m_line "netns $NS: loopback only, as the guests' empty egress (E26 host arm) | UNDO: bash $SELF down"
  "${S[@]}" ip netns add "$NS"
  "${S[@]}" ip -n "$NS" link set lo up
  echo "$NS $(state)"
  ;;
down)
  if present; then "${S[@]}" ip netns delete "$NS"; fi
  echo "$NS absent"
  ;;
*)
  echo "$USAGE" >&2
  exit 2
  ;;
esac
