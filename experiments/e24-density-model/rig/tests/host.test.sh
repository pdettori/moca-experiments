#!/usr/bin/env bash
# experiments/e24-density-model/rig/tests/host.test.sh: cap.sh and turbo.sh on fake /sys, /proc and /etc roots, with a
# fake numactl and update-grub, and sudo, reboot and systemctl stubs that only record a call. The fake /sys has two
# cpufreq policies (turbo.sh pin and unpin).
# Run: bash experiments/e24-density-model/rig/tests/host.test.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAP=$HERE/../cap.sh
TURBO=$HERE/../turbo.sh
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok: $1"; else echo "  FAIL: $1 (want '$3', got '$2')"; fails=$((fails + 1)); fi; }
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/path" "$T/sys/devices/system/cpu/cpu0/cpufreq" "$T/sys/devices/system/cpu/intel_pstate" \
  "$T/proc" "$T/etc/default/grub.d" "$T/state"
cat >"$T/path/numactl" <<'S'
#!/usr/bin/env bash
[ "$1" = -H ] || exit 1
echo "available: ${NODES:-1} nodes (0)"
echo "node 0 cpus: 0 1 2 3"
S
cat >"$T/path/stub" <<'S'
#!/usr/bin/env bash
echo "$(basename "$0") $*" >>"$STUB_CALLS"
S
cat >"$T/path/update-grub" <<'S'
#!/usr/bin/env bash
echo "update-grub $*" >>"$STUB_CALLS"
exit "${GRUB_RC:-0}"
S
chmod +x "$T/path/numactl" "$T/path/stub" "$T/path/update-grub"
for c in sudo reboot systemctl shutdown; do cp "$T/path/stub" "$T/path/$c"; done
CFG=$T/etc/default/grub.d/99-e24-mem-cap.cfg
DRV=$T/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver
NT=$T/sys/devices/system/cpu/intel_pstate/no_turbo
M=$T/state/manifest.md
POL=$T/sys/devices/system/cpu/cpufreq
# policy N MIN MAX: a fake cpufreq policy, cpuinfo range 800000-3800000 kHz, scaling range MIN-MAX.
policy() {
  mkdir -p "$POL/policy$1"
  echo 800000 >"$POL/policy$1/cpuinfo_min_freq"
  echo 3800000 >"$POL/policy$1/cpuinfo_max_freq"
  echo "$2" >"$POL/policy$1/scaling_min_freq"
  echo "$3" >"$POL/policy$1/scaling_max_freq"
}
policy 0 800000 3800000
policy 1 1000000 3500000
# freqs: every policy's scaling min/max, "p0 MIN MAX;p1 MIN MAX;"
freqs() { for p in 0 1; do printf 'p%s %s %s;' "$p" "$(cat "$POL/policy$p/scaling_min_freq")" "$(cat "$POL/policy$p/scaling_max_freq")"; done; }
meminfo() { printf 'MemTotal:       %s kB\nMemFree:         1000 kB\n' "$1" >"$T/proc/meminfo"; }
meminfo 395316224 # 377 GiB
echo "BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet" >"$T/proc/cmdline"
echo intel_pstate >"$DRV"
echo 0 >"$NT"
: >"$T/calls"
run() {
  env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" E24_SYS="$T/sys" E24_PROC="$T/proc" E24_ETC="$T/etc" \
    E24_MANIFEST="$M" bash "$@"
}
calls() { tr '\n' ';' <"$T/calls"; }
# undo_of TEXT: the UNDO command of the manifest's last line holding TEXT.
undo_of() { grep -F -- "$1" "$M" | sed -n 's/^- .* | UNDO: //p' | tail -1; }
# undos TEXT: how many manifest UNDO lines hold TEXT.
undos() { grep -F -- "$1" "$M" | grep -c ' | UNDO: '; }
STATE=$T/state/e24-no_turbo.prev
PSTATE=$T/state/e24-pin.prev

out=$(NODES=2 run "$CAP" check 2>&1)
check "check refuses two nodes" "$?/$(grep -c 'available: 2 nodes' <<<"$out")" "1/1"
out=$(run "$CAP" check 2>&1)
check "check accepts one node" "$?" "0"
out=$(NODES=2 run "$CAP" apply 2>&1)
check "apply on two nodes: refused, no cfg, no update-grub" "$?/$([ -e "$CFG" ] && echo cfg)/$(calls)" "1//"

out=$(run "$CAP" apply 2>&1)
check "apply: exit 0" "$?" "0"
# shellcheck disable=SC2016  # the cfg's literal $GRUB_CMDLINE_LINUX_DEFAULT
check "apply writes cfg" "$(cat "$CFG" 2>/dev/null)" \
  'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT mem=192G"'
check "apply: update-grub once, no sudo, no reboot, no systemctl" "$(calls)" "update-grub ;"
check "apply: manifest records the cfg with its undo" "$(undo_of "$CFG")" "rm -f $CFG && update-grub"
check "apply: manifest says reboot required" "$(grep -c '^- .*reboot required' "$M")" "1"
check "apply: prints reboot required" "$(grep -c 'reboot required' <<<"$out")" "1"

out=$(run "$CAP" verify 2>&1)
check "verify refuses 377 GiB without mem=192G" "$?/$(grep -c '^MemTotal 377.0 GiB$' <<<"$out")" "1/1"
echo "BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet mem=192G" >"$T/proc/cmdline"
out=$(run "$CAP" verify 2>&1)
check "verify refuses 377 GiB even with mem=192G" "$?/$(grep -c '^MemTotal 377.0 GiB$' <<<"$out")" "1/1"
meminfo 197132288 # 188 GiB
out=$(run "$CAP" verify 2>&1)
check "verify accepts 188 GiB with mem=192G" "$?/$(grep -c '^MemTotal 188.0 GiB$' <<<"$out")" "0/1"
check "verify records MemTotal in the manifest" "$(grep -c '^- .*verify.*MemTotal 188.0 GiB' "$M")" "1"
echo "BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet xmem=192G" >"$T/proc/cmdline"
out=$(run "$CAP" verify 2>&1)
check "verify refuses 188 GiB without the mem=192G token" "$?" "1"
echo "BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet mem=192G" >"$T/proc/cmdline"
meminfo 178257920 # 170 GiB
out=$(run "$CAP" verify 2>&1)
check "verify refuses 170 GiB with mem=192G" "$?/$(grep -c '^MemTotal 170.0 GiB$' <<<"$out")" "1/1"
meminfo 188743680 # 180 GiB
run "$CAP" verify >/dev/null 2>&1
check "verify accepts exactly 180 GiB" "$?" "0"
meminfo 201326592 # 192 GiB
run "$CAP" verify >/dev/null 2>&1
check "verify accepts exactly 192 GiB" "$?" "0"
printf 'MemFree:         1000 kB\n' >"$T/proc/meminfo"
out=$(run "$CAP" verify 2>&1)
check "verify fails with no MemTotal line" "$?/$(grep -c '^MemTotal unknown$' <<<"$out")" "1/1"
printf 'MemTotal:       lots kB\n' >"$T/proc/meminfo"
out=$(run "$CAP" verify 2>&1)
check "verify fails with an unparseable MemTotal" "$?/$(grep -c '^MemTotal unknown$' <<<"$out")" "1/1"
check "verify records the missing MemTotal as FAIL" "$(grep -c '^- .*verify: MemTotal unknown, FAIL' "$M")" "2"
meminfo 197132288 # 188 GiB
out=$(run "$CAP" status 2>&1)
check "status: MemTotal and the cfg" "$(tr '\n' ';' <<<"$out")" "MemTotal 188.0 GiB;cfg $CFG present;"

: >"$T/calls"
out=$(run "$CAP" undo 2>&1)
check "undo removes cfg and runs update-grub" "$?/$([ -e "$CFG" ] && echo cfg)/$(calls)" "0//update-grub ;"
out=$(run "$CAP" status 2>&1)
check "status after undo: cfg absent" "$(tail -1 <<<"$out")" "cfg $CFG absent"
run "$CAP" apply >/dev/null 2>&1
env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" bash -c "$(undo_of "$CFG")"
check "the manifest's UNDO line, replayed as teardown.sh does, removes cfg" "$([ -e "$CFG" ] && echo cfg)" ""
out=$(run "$CAP" bogus 2>&1)
check "cap.sh: unknown verb is usage, exit 2" "$?/$(grep -c usage <<<"$out")" "2/1"
n=$(undos "$CFG")
out=$(GRUB_RC=1 run "$CAP" apply 2>&1)
check "apply with a failing update-grub: exit non-zero, the UNDO already recorded" "$?/$(undos "$CFG")" "1/$((n + 1))"
check "apply with a failing update-grub: its UNDO removes the cfg" "$(undo_of "$CFG")" "rm -f $CFG && update-grub"
rm -f "$CFG"

: >"$T/calls"
out=$(run "$TURBO" status 2>&1)
check "turbo status: driver, no_turbo, policy0's scaling min and max, MemTotal" "$(tr '\n' ';' <<<"$out")" \
  "scaling_driver intel_pstate;no_turbo 0;scaling_min_freq 800000;scaling_max_freq 3800000;MemTotal 188.0 GiB;"
out=$(run "$TURBO" on 2>&1)
check "turbo on with nothing recorded: refused, no_turbo unchanged" "$?/$(cat "$NT")" "1/0"
out=$(run "$TURBO" off 2>&1)
check "turbo off: no_turbo 1" "$?/$(cat "$NT")" "0/1"
check "turbo off: manifest records the old value with its undo" "$(undo_of 'no_turbo 0 -> 1')" "echo 0 | tee $NT >/dev/null && rm -f $STATE"
run "$TURBO" off >/dev/null 2>&1
out=$(run "$TURBO" on 2>&1)
check "turbo off/on round-trip restores prior value (off twice keeps the first)" "$?/$(cat "$NT")" "0/0"
check "turbo: no sudo, reboot or systemctl" "$(calls)" ""
out=$(run "$TURBO" on 2>&1)
check "turbo on again: nothing recorded, refused" "$?/$(cat "$NT")" "1/0"
n=$(undos 'no_turbo 0 -> 1')
run "$TURBO" off >/dev/null 2>&1
bash -c "$(undo_of 'no_turbo 0 -> 1')"
check "turbo off, then teardown's replay: no_turbo 0, the state file gone" "$(cat "$NT")/$([ -e "$STATE" ] && echo state)" "0/"
run "$TURBO" off >/dev/null 2>&1
check "turbo off after a teardown: a fresh UNDO in the manifest" "$(cat "$NT")/$(undos 'no_turbo 0 -> 1')" "1/$((n + 2))"
bash -c "$(undo_of 'no_turbo 0 -> 1')"
check "replaying that fresh UNDO restores turbo" "$(cat "$NT")/$([ -e "$STATE" ] && echo state)" "0/"
mkdir -p "$T/failtee"
printf '#!/usr/bin/env bash\ncat >/dev/null\nexit 1\n' >"$T/failtee/tee"
chmod +x "$T/failtee/tee"
run "$TURBO" off >/dev/null 2>&1
env PATH="$T/failtee:$PATH" bash -c "$(undo_of 'no_turbo 0 -> 1')"
check "an UNDO replay whose tee fails: non-zero, the state file kept" "$?/$([ -e "$STATE" ] && echo state)" "1/state"
run "$TURBO" on >/dev/null 2>&1
check "after the failed replay, turbo.sh on still restores" "$?/$(cat "$NT")/$([ -e "$STATE" ] && echo state)" "0/0/"
echo 1 >"$NT"
run "$TURBO" off >/dev/null 2>&1
run "$TURBO" on >/dev/null 2>&1
check "turbo round-trip from a prior 1 restores 1" "$(cat "$NT")" "1"
echo 0 >"$NT"
echo acpi-cpufreq >"$DRV"
out=$(run "$TURBO" off 2>&1)
check "turbo off refuses acpi-cpufreq with exit 5" "$?/$(grep -c 'pin the frequency with cpupower (SPEC §9)' <<<"$out")/$(cat "$NT")" "5/1/0"
out=$(run "$TURBO" bogus 2>&1)
check "turbo.sh: unknown verb is usage, exit 2" "$?/$(grep -c usage <<<"$out")" "2/1"

echo "turbo.sh pin and unpin"
echo intel_pstate >"$DRV"
P0="p0 800000 3800000;p1 1000000 3500000;"
for bad in "" abc 3.0GHz; do
  out=$(run "$TURBO" pin $bad 2>&1)
  check "pin '$bad': usage, exit 2, nothing changed" "$?/$(grep -c usage <<<"$out")/$(freqs)" "2/1/$P0"
done
out=$(run "$TURBO" pin 3900000 2>&1)
check "pin above cpuinfo_max_freq: refused (exit 1), nothing changed" \
  "$?/$(grep -c 'outside policy0.s cpuinfo range \[800000, 3800000\]' <<<"$out")/$(freqs)/$([ -e "$PSTATE" ] && echo state)" "1/1/$P0/"
out=$(run "$TURBO" pin 700000 2>&1)
check "pin below cpuinfo_min_freq: refused (exit 1), nothing changed" "$?/$(freqs)" "1/$P0"
run "$TURBO" off >/dev/null 2>&1
out=$(run "$TURBO" pin 3000000 2>&1)
check "pin while turbo is off: refused (exit 3), nothing changed" \
  "$?/$(grep -c 'one clock mode at a time' <<<"$out")/$(freqs)/$([ -e "$PSTATE" ] && echo state)" "3/1/$P0/"
run "$TURBO" on >/dev/null 2>&1
echo 1 >"$NT"
out=$(run "$TURBO" pin 3000000 2>&1)
check "pin while no_turbo is 1 (turbo off by hand): refused (exit 3)" "$?/$(freqs)" "3/$P0"
echo 0 >"$NT"
echo 0 >"$STATE"
out=$(run "$TURBO" pin 3000000 2>&1)
check "pin with an off record but no_turbo 0 (an off whose write failed): refused (exit 3)" "$?/$(freqs)" "3/$P0"
rm -f "$STATE"
: >"$T/calls"
out=$(run "$TURBO" pin 3000000 2>&1)
check "pin 3000000: exit 0, every policy's min and max 3000000" "$?/$(freqs)" "0/p0 3000000 3000000;p1 3000000 3000000;"
check "pin: the state file records every policy's old min and max" "$(tr '\n' ';' <"$PSTATE")" \
  "$POL/policy0 800000 3800000;$POL/policy1 1000000 3500000;"
check "pin: one UNDO line in the manifest" "$(undos 'e24 turbo.sh pin: ')" "1"
check "pin: no sudo on a writable sysfs" "$(calls)" ""
out=$(run "$TURBO" status 2>&1)
check "status while pinned: policy0's min and max" "$(grep '^scaling_m' <<<"$out" | tr '\n' ';')" \
  "scaling_min_freq 3000000;scaling_max_freq 3000000;"
out=$(run "$TURBO" off 2>&1)
check "off while pinned: refused (exit 3), no_turbo unchanged" \
  "$?/$(grep -c 'one clock mode at a time' <<<"$out")/$(cat "$NT")/$([ -e "$STATE" ] && echo state)" "3/1/0/"
out=$(run "$TURBO" pin 2900000 2>&1)
check "pin again: the new kHz, the first record kept, no second UNDO" \
  "$?/$(freqs)/$(tr '\n' ';' <"$PSTATE")/$(undos 'e24 turbo.sh pin: ')" \
  "0/p0 2900000 2900000;p1 2900000 2900000;/$POL/policy0 800000 3800000;$POL/policy1 1000000 3500000;/1"
out=$(run "$TURBO" unpin 2>&1)
check "unpin: exactly the recorded values, the state file dropped" "$?/$(freqs)/$([ -e "$PSTATE" ] && echo state)" "0/$P0/"
check "unpin: a manifest line" "$(grep -c '^- .* e24 turbo.sh unpin: ' "$M")" "1"
out=$(run "$TURBO" unpin 2>&1)
check "unpin with nothing recorded: exit 1, nothing changed" "$?/$(freqs)" "1/$P0"
run "$TURBO" pin 3000000 >/dev/null 2>&1
bash -c "$(undo_of 'e24 turbo.sh pin: ')"
check "pin, then teardown's replay of its UNDO: the recorded values, the state file gone" \
  "$?/$(freqs)/$([ -e "$PSTATE" ] && echo state)" "0/$P0/"
n=$(undos 'e24 turbo.sh pin: ')
chmod a-w "$POL/policy1/scaling_min_freq" # policy0 writable: no sudo, so this write fails
out=$(run "$TURBO" pin 3000000 2>&1)
check "pin whose write fails: non-zero, the UNDO recorded before the change" "$?/$(undos 'e24 turbo.sh pin: ')" "1/$((n + 1))"
chmod u+w "$POL/policy1/scaling_min_freq"
run "$TURBO" unpin >/dev/null 2>&1
check "after the failed pin, unpin restores" "$?/$(freqs)/$([ -e "$PSTATE" ] && echo state)" "0/$P0/"
mkdir -p "$T/nopol/devices/system/cpu/cpu0/cpufreq"
out=$(env PATH="$T/path:$PATH" STUB_CALLS="$T/calls" E24_SYS="$T/nopol" E24_PROC="$T/proc" E24_MANIFEST="$M" \
  bash "$TURBO" pin 3000000 2>&1)
check "pin with no cpufreq policy: exit 5" "$?" "5"

# A target this user cannot write (the real /sys and /etc): the write, and the recorded undo, go through sudo -n.
echo intel_pstate >"$DRV"
chmod a-w "$NT" "$T/etc/default/grub.d"
: >"$T/calls"
run "$TURBO" off >/dev/null 2>&1
check "turbo off on a read-only no_turbo: sudo -n tee" "$(calls)" "sudo -n tee $NT;"
check "turbo off on a read-only no_turbo: the undo uses sudo -n" "$(undo_of 'no_turbo 0 -> 1')" "echo 0 | sudo -n tee $NT >/dev/null && rm -f $STATE"
: >"$T/calls"
run "$CAP" apply >/dev/null 2>&1
check "apply into a read-only grub.d: sudo -n tee and update-grub" "$(calls)" "sudo -n tee $CFG;sudo -n update-grub;"
check "apply into a read-only grub.d: the undo uses sudo -n" "$(undo_of "$CFG")" "sudo -n rm -f $CFG && sudo -n update-grub"
chmod u+w "$NT" "$T/etc/default/grub.d"
chmod a-w "$POL"/policy*/scaling_m*_freq
rm -f "$STATE" # the off above went through the sudo stub: no_turbo was never written
: >"$T/calls"
run "$TURBO" pin 3000000 >/dev/null 2>&1
check "pin on a read-only sysfs: sudo -n tee, max widened, then min, then max" "$(calls | tr ';' '\n' | head -3 | tr '\n' ';')" \
  "sudo -n tee $POL/policy0/scaling_max_freq;sudo -n tee $POL/policy0/scaling_min_freq;sudo -n tee $POL/policy0/scaling_max_freq;"
check "pin on a read-only sysfs: the undo uses sudo -n" "$(undo_of 'e24 turbo.sh pin: ' | grep -c 'sudo -n tee')" "1"
chmod u+w "$POL"/policy*/scaling_m*_freq
rm -f "$PSTATE"

if [ "$fails" = 0 ]; then
  echo "host.test.sh: all checks passed"
else
  echo "host.test.sh: $fails check(s) FAILED"
  exit 1
fi
