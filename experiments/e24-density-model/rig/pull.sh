#!/usr/bin/env bash
# experiments/e24-density-model/rig/pull.sh (laptop): copy E24's rung directories and chain files from the metal host.
#   RIG_IP=<RIG_IP> bash experiments/e24-density-model/rig/pull.sh RAW_DIR
# RAW_DIR gets the full rung directories (calls, samples, worker logs: the next data-v* release's members), the chain's
# own directory and E24's manifest, as they are on the rig:
#   RAW_DIR/runs/{default,lowduty,pin2700}/<arm>/...   the e24 arms and control (calibrations, smoke, ladders, seeds,
#                                               control; pin2700: cell A′'s)
#   RAW_DIR/chain/                              /srv/e15/e24: seeds.json, per-call ladder.json and rows, logs, .done
#   RAW_DIR/e24-manifest.md                     ~/e24-manifest.md, E24's own (never E15's host manifest: its header names
#                                               the host)
# The repo (experiments/e24-density-model/results/) gets the small files only, with the same relative paths: from runs/
# record.json, params.json, N1/baseline.json, ladder.json, e24-verdict.json, grace-rerun.json and the grace re-runs'
# symlinks; from chain/ *.json, *.done, *.log, binaries.sha256 and capped-host.txt; and e24-manifest.md.
# Before anything reaches the repo: a token scan of RAW_DIR (refuse on a hit); then, in a staging copy, the rig's
# address, its hostname (full and short) and any ip-N-N-N-N name are replaced by <RIG_IP> and <RIG_HOST>, AWS volume
# and instance ids by <EBS-VOLUME> and <INSTANCE>, and the copy is scanned again for tokens, the address, hostnames,
# dotted private IPv4 addresses and AWS ids (vol<hex> serials, snap-, eni-, ami-, ARNs); on any hit nothing is copied
# (exit 1).
# Tests: E24_PULL_ROOT (a local directory standing in for the rig: absolute paths under it, the home in its home/, the
# hostname in its etc/hostname) and E24_RESULTS (the repo's results directory).
set -euo pipefail
RAW=${1:?usage: pull.sh RAW_DIR}
K=${E24_RIG_KEY:-$HOME/.ssh/id_ed25519}
H=ubuntu@${RIG_IP:?set RIG_IP}
S="ssh -o BatchMode=yes -i $K"
W="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RES=${E24_RESULTS:-$W/experiments/e24-density-model/results}
LOCAL=${E24_PULL_ROOT:-}
# rig_path PATH: an absolute rig path, or one relative to the login user's home, as rsync's source.
rig_path() { case "$1" in /*) echo "$LOCAL$1" ;; *) echo "$LOCAL/home/$1" ;; esac; }
if [ -n "$LOCAL" ]; then
  has() { [ -e "$(rig_path "$1")" ]; }
  get() { rsync -a "$(rig_path "$1")" "$2"; }
  RHOST=$(cat "$LOCAL/etc/hostname")
else
  has() { $S "$H" "test -e $1"; }
  get() { rsync -a -e "$S" "$H:$1" "$2"; }
  RHOST=$($S "$H" hostname)
fi
mkdir -p "$RAW/chain" "$RES"
for p in default lowduty pin2700; do
  for a in e24-resident e24-sbx e24-lease control; do
    if has "/srv/e15/runs/$p/$a"; then
      mkdir -p "$RAW/runs/$p/$a"
      get "/srv/e15/runs/$p/$a/" "$RAW/runs/$p/$a/"
    fi
  done
done
get /srv/e15/e24/ "$RAW/chain/"
get e24-manifest.md "$RAW/e24-manifest.md"
TOKENS='BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{20,}|MOCA_RELAY_EXEC_TOKEN='
if grep -rlE "$TOKENS" "$RAW" 2>/dev/null; then
  echo "pull.sh: token-like content found (above); nothing copied into the repo" >&2
  exit 1
fi
STG=$(mktemp -d)
trap 'rm -rf "$STG"' EXIT
# stage FIND_ARGS...: copy what find selects under RAW into the staging copy, symlinks as symlinks.
stage() {
  (cd "$RAW" && find "$@" -print) | while read -r f; do
    mkdir -p "$STG/$(dirname "$f")"
    cp -pP "$RAW/$f" "$STG/$f"
  done
}
[ ! -d "$RAW/runs" ] || stage runs \( -name record.json -o -name params.json -o -name baseline.json -o -name ladder.json \
  -o -name e24-verdict.json -o -name grace-rerun.json -o -type l \)
stage chain -type f \( -name '*.json' -o -name '*.done' -o -name '*.log' -o -name binaries.sha256 -o -name capped-host.txt \)
cp -p "$RAW/e24-manifest.md" "$STG/e24-manifest.md"
esc() { printf '%s' "$1" | sed 's/[.[\*^$/]/\\&/g'; }
HOSTRE='ip-[0-9]{1,3}(-[0-9]{1,3}){3}'
# A dotted private IPv4 address (10/8, 172.16/12, 192.168/16) is not scrubbed: any one left refuses the copy (final review
# M4; the chain's published logs include the bring-up setup logs). 127.0.0.1 is not one.
PRIVRE='(^|[^0-9.])(10(\.[0-9]{1,3}){3}|172\.(1[6-9]|2[0-9]|3[01])(\.[0-9]{1,3}){2}|192\.168(\.[0-9]{1,3}){2})([^0-9]|$)'
# The instance-id scrub needs a non-alphanumeric left boundary, so it never rewrites the tail of another token (xyzi-<hex>).
SCRUB=(-e "s/$(esc "$RIG_IP")/<RIG_IP>/g" -e "s/$HOSTRE/<RIG_HOST>/g" -e "s/vol-[0-9a-f]{8,}/<EBS-VOLUME>/g"
  -e "s/(^|[^0-9A-Za-z])i-[0-9a-f]{12,}/\1<INSTANCE>/g")
# AWS ids the scrub does not rewrite refuse the copy (fail closed): a volume id with or without its hyphen (the NVMe serial
# is vol<hex>), instance, snapshot, ENI and AMI ids, and any ARN (it carries the account id). A bare 12-digit number is not
# one: slice_memory_max in params.json and record.json is 12 digits.
AWSRE='vol-?[0-9a-f]{8,}|(^|[^0-9A-Za-z])(i|snap|eni|ami)-[0-9a-f]{8,}|arn:aws:'
LEAKS="$TOKENS|$HOSTRE|$PRIVRE|$AWSRE|$(esc "$RIG_IP")"
if [ -n "$RHOST" ]; then
  SCRUB=(-e "s/$(esc "$RHOST")/<RIG_HOST>/g" -e "s/$(esc "${RHOST%%.*}")/<RIG_HOST>/g" "${SCRUB[@]}")
  LEAKS="$LEAKS|$(esc "${RHOST%%.*}")"
fi
find "$STG" -type f -exec sed -E -i.scrub "${SCRUB[@]}" {} + && find "$STG" -name '*.scrub' -type f -exec rm -f {} +
if grep -rlE "$LEAKS" "$STG" 2>/dev/null; then
  echo "pull.sh: a token, the rig's address, a hostname or an AWS id survived the scrub (above); nothing copied into the repo" >&2
  exit 1
fi
(cd "$STG" && tar cf - .) | (cd "$RES" && tar xpf -)
echo "pulled into $RAW; small files (address and hostname scrubbed) under $RES"
