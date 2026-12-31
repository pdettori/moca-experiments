#!/usr/bin/env bash
# experiments/e26-clock-cells/rig/tests/switch.test.sh: E26's host switches (SPEC §6.3, §6.4; PLAN Task 6).
#   - smt.sh status|off|on: the old smt/control recorded in e26-smt.prev and the manifest; refused while pinned;
#   - turbo.sh pin and unpin (E24's) with 48 of 96 CPUs offline: only the online policies written and recorded;
#   - cstates.sh status|base|deep|shallow: deep disables POLL, C1 and C1E; shallow C6; base restores the record;
#     an unknown layout exits 5 and changes nothing;
#   - hostcheck.sh shipped: exit 0 only on an unpinned host with SMT on, no cpuidle state disabled, no record and no
#     mount left under the e26-host arm's overlay dirs (a fake $E24_PROC/self/mountinfo).
# A fake 96-CPU E24_SYS tree (E24's pattern): cpu0-95 with cpufreq policy0-95 (one CPU each, as intel_pstate) and
# cpuidle states POLL C1 C1E C6. Writing smt/control changes no file in a fake tree, so the test plays the kernel's
# part (kernel_smt): with SMT off, CPUs 48-95 read online 0, their cpuidle states are gone (Task 5's snapshot shape)
# and their policies are inactive. The real kernel answers EBUSY for every attribute of an inactive policy, read or
# write; the fake makes 48-71's policy files unreadable and unwritable (mode 000), and 72-95's readable (affected_cpus
# naming the offline CPU) but read-only, so any write to an offline policy fails. No sleeps, no polls: every script
# runs to its exit.
# Run: bash experiments/e26-clock-cells/rig/tests/switch.test.sh   (SHELLCHECK=/path/to/shellcheck if not on PATH)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
E26R=$(cd "$HERE/.." && pwd)
TURBO=$(cd "$HERE/../../../e24-density-model/rig" && pwd)/turbo.sh
SMT=$E26R/smt.sh
CST=$E26R/cstates.sh
HC=$E26R/hostcheck.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(cd -P "$(mktemp -d)" && pwd)
trap 'chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"' EXIT

# --- lint ---------------------------------------------------------------------------------------
SC="${SHELLCHECK:-$(command -v shellcheck || true)}"
for f in "$SMT" "$CST" "$HC" "$TURBO" "$HERE/switch.test.sh"; do
  if [ ! -f "$f" ]; then
    check "${f##*/} exists" missing present
    continue
  fi
  bash -n "$f" 2>"$T/n.out"
  check "${f##*/}: bash -n" "$?/$(cat "$T/n.out")" "0/"
  if [ -n "$SC" ]; then
    "$SC" -x "$f" >"$T/sc.out" 2>&1
    check "${f##*/}: shellcheck" "$?/$(head -3 "$T/sc.out")" "0/"
  fi
done

# --- the fake host ------------------------------------------------------------------------------
CPU=$T/sys/devices/system/cpu
POL=$CPU/cpufreq
CTL=$CPU/smt/control
M=$T/state/manifest.md
SPREV=$T/state/e26-smt.prev
CPREV=$T/state/e26-cstates.prev
PSTATE=$T/state/e24-pin.prev
NAMES=(POLL C1 C1E C6)
mkdir -p "$T/path" "$T/state" "$CPU/cpu0/cpufreq" "$CPU/intel_pstate" "$CPU/smt" "$CPU/cpuidle" "$T/proc"
cat >"$T/path/stub" <<'S'
#!/usr/bin/env bash
echo "$(basename "$0") $*" >>"$STUB_CALLS"
S
chmod +x "$T/path/stub"
for c in sudo reboot systemctl shutdown; do cp "$T/path/stub" "$T/path/$c"; done
: >"$T/calls"
printf 'MemTotal:       395316224 kB\n' >"$T/proc/meminfo"
# the host's mount table (hostcheck.sh reads $E24_PROC/self/mountinfo): the shipped one has nothing under $T/root/e26
mkdir -p "$T/proc/self"
MI=$T/proc/self/mountinfo
MI0='22 1 259:2 / / rw,relatime shared:1 - xfs /dev/nvme0n1p2 rw
30 22 259:3 / /srv/e15 rw,relatime shared:9 - xfs /dev/nvme1n1 rw'
printf '%s\n' "$MI0" >"$MI"
echo intel_pstate >"$CPU/cpu0/cpufreq/scaling_driver"
echo 0 >"$CPU/intel_pstate/no_turbo"
echo intel_idle >"$CPU/cpuidle/current_driver"
echo on >"$CTL"
echo 1 >"$CPU/smt/active"
# fresh: a shipped host. Policy N: cpuinfo 800000-3800000, scaling min 800000 and max 3800000 (policy1 1000000 and
# 3500000, so a restore that writes another policy's values shows). cpuidle disable 0 everywhere.
fresh() {
  chmod -R u+rwx "$CPU" 2>/dev/null
  local n k d
  for n in $(seq 0 95); do
    d=$POL/policy$n
    mkdir -p "$d"
    echo 800000 >"$d/cpuinfo_min_freq"
    echo 3800000 >"$d/cpuinfo_max_freq"
    echo 800000 >"$d/scaling_min_freq"
    echo 3800000 >"$d/scaling_max_freq"
    echo "$n" >"$d/affected_cpus"
    mkdir -p "$CPU/cpu$n"
    [ "$n" = 0 ] || echo 1 >"$CPU/cpu$n/online" # cpu0 has no online file, as on the rig
    rm -rf "$CPU/cpu$n/cpuidle"
    for k in 0 1 2 3; do
      mkdir -p "$CPU/cpu$n/cpuidle/state$k"
      echo "${NAMES[$k]}" >"$CPU/cpu$n/cpuidle/state$k/name"
      echo 0 >"$CPU/cpu$n/cpuidle/state$k/disable"
    done
  done
  echo 1000000 >"$POL/policy1/scaling_min_freq"
  echo 3500000 >"$POL/policy1/scaling_max_freq"
  echo on >"$CTL"
  rm -f "$SPREV" "$CPREV" "$PSTATE" "$T/state/e24-no_turbo.prev"
}
# kernel_smt off|on: the kernel's part of a write to smt/control (see the header).
kernel_smt() {
  local n
  for n in $(seq 48 95); do
    if [ "$1" = off ]; then
      echo 0 >"$CPU/cpu$n/online"
      rm -rf "$CPU/cpu$n/cpuidle"
      if [ "$n" -lt 72 ]; then chmod 000 "$POL/policy$n"/*; else chmod a-w "$POL/policy$n"/*; fi
    else
      chmod u+rw "$POL/policy$n"/*
      echo 1 >"$CPU/cpu$n/online"
      local k
      for k in 0 1 2 3; do
        mkdir -p "$CPU/cpu$n/cpuidle/state$k"
        echo "${NAMES[$k]}" >"$CPU/cpu$n/cpuidle/state$k/name"
        echo 0 >"$CPU/cpu$n/cpuidle/state$k/disable"
      done
    fi
  done
}
run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" E24_SYS="$T/sys" E24_PROC="$T/proc" E24_MANIFEST="$M" E26_ROOT="$T/root" bash "$@"
}
# undo_of TEXT: the UNDO command of the manifest's last line holding TEXT.
undo_of() { grep -F -- "$1" "$M" | sed -n 's/^- .* | UNDO: //p' | tail -1; }
undos() { grep -F -- "$1" "$M" | grep -c ' | UNDO: '; }
# freqs FROM TO: "MIN MAX" of policies FROM..TO, counted: "COUNT MIN MAX;" per distinct pair (unreadable: "?").
freqs() {
  local n
  for n in $(seq "$1" "$2"); do
    echo "$(cat "$POL/policy$n/scaling_min_freq" 2>/dev/null || echo '?') $(cat "$POL/policy$n/scaling_max_freq" 2>/dev/null || echo '?')"
  done | sort | uniq -c | awk '{ printf "%s %s %s;", $1, $2, $3 }'
}
# disabled NAME: how many CPUs have state NAME disabled.
disabled() { grep -lx 1 "$CPU"/cpu*/cpuidle/state*/disable 2>/dev/null | while read -r f; do read -r n <"${f%/disable}/name"; echo "$n"; done | grep -cx "$1"; }
# idle_sum: every cpuidle disable file and value, for "changed nothing".
idle_sum() { find "$CPU" -path '*cpuidle/state*' -name disable | sort | xargs grep -H '' | cksum; }

fresh
SHIPPED="1 1000000 3500000;95 800000 3800000;"

echo "smt.sh"
out=$(run "$SMT" status 2>&1)
check "smt status: control, active, online count" "$?/$(tr '\n' ';' <<<"$out")" "0/control on;active 1;online 96 of 96;"
out=$(run "$SMT" on 2>&1)
check "smt on with nothing recorded: exit 1, nothing changed" "$?/$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)" "1/on/"
out=$(run "$SMT" off 2>&1)
check "smt: off records and writes; on restores (off: exit 0, control off, the old value recorded)" \
  "$?/$(cat "$CTL")/$(cat "$SPREV" 2>/dev/null)" "0/off/on"
check "smt off: the manifest records the old value with its undo, before the change" \
  "$(undo_of 'e26 smt.sh off:')" "echo on | tee $CTL >/dev/null && rm -f $SPREV"
run "$SMT" off >/dev/null 2>&1
check "smt off twice: the first record kept, one UNDO" "$(cat "$SPREV")/$(undos 'e26 smt.sh off:')" "on/1"
out=$(run "$SMT" on 2>&1)
check "smt: off records and writes; on restores (on: exit 0, control on, the record dropped)" \
  "$?/$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)/$(grep -c '^- .* e26 smt.sh on: ' "$M")" "0/on//1"
run "$SMT" off >/dev/null 2>&1
bash -c "$(undo_of 'e26 smt.sh off:')"
check "smt off, then teardown's replay of its UNDO: control on, the record gone" \
  "$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)" "on/"
check "smt: no sudo, reboot or systemctl on a writable tree" "$(tr '\n' ';' <"$T/calls")" ""
echo notsupported >"$CTL"
out=$(run "$SMT" off 2>&1)
check "smt off with control notsupported: exit 5, nothing changed" "$?/$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)" "5/notsupported/"
echo on >"$CTL"
out=$(run "$SMT" bogus 2>&1)
check "smt: unknown verb is usage, exit 2" "$?/$(grep -c usage <<<"$out")" "2/1"

# Pinned: off and on both refused (exit 3), SMT goes off first and comes back after the unpin (SPEC §6.3).
run "$TURBO" pin 2700000 >/dev/null 2>&1
out=$(run "$SMT" off 2>&1)
check "smt: off refused while pinned; on refused while pinned (off: exit 3, control on, no record)" \
  "$?/$(grep -c 'pinned' <<<"$out")/$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)" "3/1/on/"
run "$TURBO" unpin >/dev/null 2>&1
run "$SMT" off >/dev/null 2>&1
kernel_smt off
out=$(run "$TURBO" pin 2700000 2>&1)
check "pin with 48 online CPUs pins every online policy and records only those (exit 0)" "$?" "0"
check "pin with 48 online: policies 0-47 at 2700000" "$(freqs 0 47)" "48 2700000 2700000;"
check "pin with 48 online: policies 48-71 (inactive, unreadable) untouched" "$(freqs 48 71)" "24 ? ?;"
check "pin with 48 online: policies 72-95 (affected_cpus offline) untouched" "$(freqs 72 95)" "24 800000 3800000;"
check "pin with 48 online: the record holds exactly policies 0-47" \
  "$(wc -l <"$PSTATE" | tr -d ' ')/$(awk '{ sub(/.*policy/, "", $1); print $1 }' "$PSTATE" | sort -n | tr '\n' ' ')" \
  "48/$(seq 0 47 | tr '\n' ' ')"
check "pin with 48 online: the record's old values" "$(grep -c ' 800000 3800000$' "$PSTATE")/$(grep -c "^$POL/policy1 1000000 3500000\$" "$PSTATE")" "47/1"
check "pin with 48 online: the manifest counts 48 policies, its UNDO names no offline policy" \
  "$(grep -c 'pin: scaling_min_freq and scaling_max_freq of 48 policies' "$M")/$(undo_of 'e24 turbo.sh pin: ' | grep -oE 'policy(4[89]|[5-9][0-9])/' | wc -l | tr -d ' ')" "1/0"
out=$(run "$SMT" on 2>&1)
check "smt: off refused while pinned; on refused while pinned (on: exit 3, control off, record kept)" \
  "$?/$(grep -c 'unpin first' <<<"$out")/$(cat "$CTL")/$(cat "$SPREV")" "3/1/off/on"
out=$(run "$TURBO" unpin 2>&1)
check "unpin after SMT on restores all 96 (unpin with 48 online: exit 0, the record dropped)" \
  "$?/$([ -e "$PSTATE" ] && echo prev)" "0/"
run "$SMT" on >/dev/null 2>&1
kernel_smt on
check "unpin after SMT on restores all 96 (all 96 policies at their shipped min/max)" \
  "$(freqs 0 95)" "$SHIPPED"
check "unpin after SMT on restores all 96 (SMT on, no record)" "$(cat "$CTL")/$([ -e "$SPREV" ] && echo prev)" "on/"

# Unpin while a recorded policy is offline (SMT turned off by hand after the pin): refused, nothing written, record kept.
fresh
run "$TURBO" pin 2700000 >/dev/null 2>&1
echo off >"$CTL"
kernel_smt off
out=$(run "$TURBO" unpin 2>&1)
check "unpin with a recorded policy now offline: exit 3, nothing written, the record kept" \
  "$?/$(freqs 0 47)/$(wc -l <"$PSTATE" | tr -d ' ')" "3/48 2700000 2700000;/96"
echo on >"$CTL"
kernel_smt on
run "$TURBO" unpin >/dev/null 2>&1
check "and once back online, unpin restores all 96" "$?/$(freqs 0 95)" "0/$SHIPPED"

echo "cstates.sh"
fresh
out=$(run "$CST" status 2>&1)
check "cstates status: driver and each state's disabled count" "$?/$(tr '\n' ';' <<<"$out")" \
  "0/driver intel_idle;online 96;POLL disabled 0;C1 disabled 0;C1E disabled 0;C6 disabled 0;"
out=$(run "$CST" base 2>&1)
check "cstates base with nothing recorded: exit 1" "$?/$([ -e "$CPREV" ] && echo prev)" "1/"
echo 1 >"$CPU/cpu5/cpuidle/state3/disable" # a shipped value that is not 0: base must restore it exactly
out=$(run "$CST" deep 2>&1)
check "cstates: deep disables POLL C1 C1E (exit 0; POLL C1 C1E on 96, C6 on cpu5 only)" \
  "$?/$(disabled POLL)/$(disabled C1)/$(disabled C1E)/$(disabled C6)" "0/96/96/96/1"
check "cstates deep: the record holds every state of every online CPU" "$(wc -l <"$CPREV" | tr -d ' ')/$(grep -c ' 1$' "$CPREV")" "384/1"
check "cstates deep: one UNDO line, before the change" "$(undos 'e26 cstates.sh deep:')" "1"
u0=$(grep -c ' | UNDO: ' "$M")
out=$(run "$CST" shallow 2>&1)
check "cstates: shallow disables C6 (exit 0; C6 on 96, POLL C1 C1E back to the record)" \
  "$?/$(disabled POLL)/$(disabled C1)/$(disabled C1E)/$(disabled C6)" "0/0/0/0/96"
check "cstates shallow after deep: the first record kept, no second UNDO" \
  "$(wc -l <"$CPREV" | tr -d ' ')/$(grep -c ' 1$' "$CPREV")/$(grep -c ' | UNDO: ' "$M")" "384/1/$u0"
out=$(run "$CST" base 2>&1)
check "cstates: base restores (exit 0, exactly the record: cpu5's C6 still 1, the rest 0, record dropped)" \
  "$?/$(disabled POLL)/$(disabled C1)/$(disabled C1E)/$(disabled C6)/$(cat "$CPU/cpu5/cpuidle/state3/disable")/$([ -e "$CPREV" ] && echo prev)" \
  "0/0/0/0/1/1/"
echo 0 >"$CPU/cpu5/cpuidle/state3/disable"
run "$CST" shallow >/dev/null 2>&1
bash -c "$(undo_of 'e26 cstates.sh shallow:')"
check "cstates shallow, then teardown's replay of its UNDO: nothing disabled, the record gone" \
  "$(disabled C6)/$([ -e "$CPREV" ] && echo prev)" "0/"

# Unknown layouts: exit 5, nothing changed, no record, no manifest line.
lines0=$(wc -l <"$M")
sum0=$(idle_sum)
echo C3 >"$CPU/cpu7/cpuidle/state2/name"
out=$(run "$CST" deep 2>&1)
check "cstates: unknown state names exit 5 and change nothing (a C3 on cpu7)" \
  "$?/$(idle_sum)/$([ -e "$CPREV" ] && echo prev)/$(wc -l <"$M")" "5/$sum0//$lines0"
echo C1E >"$CPU/cpu7/cpuidle/state2/name"
rm -rf "$CPU/cpu9/cpuidle/state0"
sum0=$(idle_sum)
out=$(run "$CST" shallow 2>&1)
check "cstates: unknown state names exit 5 and change nothing (cpu9 without POLL)" \
  "$?/$(idle_sum)/$([ -e "$CPREV" ] && echo prev)/$(wc -l <"$M")" "5/$sum0//$lines0"
fresh
echo acpi_idle >"$CPU/cpuidle/current_driver"
sum0=$(idle_sum)
out=$(run "$CST" deep 2>&1)
check "cstates: driver acpi_idle exits 5 and changes nothing" "$?/$(idle_sum)/$([ -e "$CPREV" ] && echo prev)" "5/$sum0/"
echo intel_idle >"$CPU/cpuidle/current_driver"
out=$(run "$CST" bogus 2>&1)
check "cstates: unknown verb is usage, exit 2" "$?/$(grep -c usage <<<"$out")" "2/1"

# With SMT off, only the online CPUs (Task 5: an offline CPU has no cpuidle states).
echo off >"$CTL"
kernel_smt off
out=$(run "$CST" deep 2>&1)
check "cstates deep with 48 online: exit 0, POLL disabled on 48, the record 192 lines" \
  "$?/$(disabled POLL)/$(wc -l <"$CPREV" | tr -d ' ')" "0/48/192"
run "$CST" base >/dev/null 2>&1
echo on >"$CTL"
kernel_smt on

# A write that fails half-way: non-zero, the UNDO already in the manifest, and base still restores.
fresh
chmod a-w "$CPU/cpu40/cpuidle/state1/disable"
n=$(undos 'e26 cstates.sh deep:')
out=$(run "$CST" deep 2>&1)
check "cstates deep whose write fails: non-zero, the UNDO recorded before the change" "$?/$(undos 'e26 cstates.sh deep:')" "1/$((n + 1))"
chmod u+w "$CPU/cpu40/cpuidle/state1/disable"
run "$CST" base >/dev/null 2>&1
check "after the failed deep, base restores" "$?/$(disabled POLL)/$(disabled C1)/$([ -e "$CPREV" ] && echo prev)" "0/0/0/"

# A read-only sysfs (the real one): writes and the recorded undo go through sudo -n.
chmod a-w "$CPU"/cpu*/cpuidle/state*/disable "$CTL"
: >"$T/calls"
run "$CST" deep >/dev/null 2>&1
check "cstates deep on a read-only sysfs: sudo -n tee" "$(head -1 "$T/calls")" "sudo -n tee $CPU/cpu0/cpuidle/state0/disable"
check "cstates deep on a read-only sysfs: the undo uses sudo -n" "$(undo_of 'e26 cstates.sh deep:' | grep -c 'sudo -n tee')" "1"
rm -f "$CPREV" # the deep above went through the sudo stub: no disable file was written
: >"$T/calls"
run "$SMT" off >/dev/null 2>&1
check "smt off on a read-only control: sudo -n tee, and its undo" \
  "$(tr '\n' ';' <"$T/calls")/$(undo_of 'e26 smt.sh off:')" "sudo -n tee $CTL;/echo on | sudo -n tee $CTL >/dev/null && rm -f $SPREV"
chmod u+w "$CPU"/cpu*/cpuidle/state*/disable "$CTL"

echo "hostcheck.sh"
fresh
out=$(run "$HC" shipped 2>&1)
check "hostcheck shipped on a shipped host: exit 0" "$?" "0"
run "$TURBO" pin 2700000 >/dev/null 2>&1
out=$(run "$HC" shipped 2>&1)
check "stage refuses a host left pinned or with SMT off or a disabled state (pinned: exit 1, named)" \
  "$?/$(grep -c 'pinned' <<<"$out")/$(grep -c "$PSTATE" <<<"$out")" "1/2/1"
run "$TURBO" unpin >/dev/null 2>&1
echo 2700000 >"$POL/policy3/scaling_min_freq"
echo 2700000 >"$POL/policy3/scaling_max_freq"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: a policy pinned by hand (no record): exit 1, named" "$?/$(grep -c 'policy3' <<<"$out")" "1/1"
fresh
run "$SMT" off >/dev/null 2>&1
kernel_smt off
out=$(run "$HC" shipped 2>&1)
check "stage refuses a host left pinned or with SMT off or a disabled state (SMT off: exit 1, named)" \
  "$?/$(grep -c 'SMT control off' <<<"$out")/$(grep -c '48 CPUs offline' <<<"$out")/$(grep -c "$SPREV" <<<"$out")" "1/1/1/1"
echo on >"$CTL"
kernel_smt on
rm -f "$SPREV"
echo 1 >"$CPU/cpu12/cpuidle/state3/disable"
out=$(run "$HC" shipped 2>&1)
check "stage refuses a host left pinned or with SMT off or a disabled state (C6 disabled: exit 1, named)" \
  "$?/$(grep -c 'cpuidle C6 disabled on 1 CPU' <<<"$out")" "1/1"
echo 0 >"$CPU/cpu12/cpuidle/state3/disable"
echo 0 >"$CPREV"
echo 0 >"$T/state/e24-no_turbo.prev"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: records left (cstates, turbo off): exit 1, each named" \
  "$?/$(grep -c "$CPREV" <<<"$out")/$(grep -c "e24-no_turbo.prev" <<<"$out")" "1/1/1"
rm -f "$CPREV" "$T/state/e24-no_turbo.prev"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: back to shipped: exit 0" "$?" "0"
# review 5110323809: a key overlay left by a rung that died after e26_host_seed, or an nscost.sh scratch overlay
printf '%s\n' "$MI0" "41 30 0:61 / $T/root/e26/merged/e15-h-0-0 rw - overlay overlay rw,lowerdir=$T/root/e26/rootfs" \
  "42 30 0:62 / $T/root/e26/merged/e26-banner-probe rw - overlay overlay rw" >"$MI"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: key overlays left under \$E26_ROOT/e26/merged: exit 1, counted and named" \
  "$?/$(grep -c "2 mount(s) left under $T/root/e26/merged (e26-host key overlay" <<<"$out")" "1/1"
printf '%s\n' "$MI0" "43 30 0:63 / $T/root/e26/nscost/m/7 rw - overlay overlay rw" >"$MI"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: an nscost.sh scratch overlay left: exit 1, named" \
  "$?/$(grep -c "1 mount(s) left under $T/root/e26/nscost (nscost.sh" <<<"$out")" "1/1"
printf '%s\n' "$MI0" "44 30 0:64 / $T/root/e26/merged-old rw - xfs /dev/x rw" "45 30 0:65 / $T/root/e26 rw - xfs /dev/y rw" >"$MI"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: a mount beside the overlay dirs (merged-old, e26 itself) is not one of them: exit 0" "$?" "0"
rm -f "$MI"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: no readable mount table: exit 1, named" "$?/$(grep -c "cannot read the mount table $MI" <<<"$out")" "1/1"
printf '%s\n' "$MI0" >"$MI"
out=$(run "$HC" shipped 2>&1)
check "hostcheck: mounts cleared: exit 0" "$?" "0"
out=$(run "$HC" 2>&1)
check "hostcheck: no verb is usage, exit 2" "$?/$(grep -c usage <<<"$out")" "2/1"

if [ "$fails" = 0 ]; then
  echo "switch.test.sh: all checks passed"
else
  echo "switch.test.sh: $fails check(s) FAILED"
  exit 1
fi
