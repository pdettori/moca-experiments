#!/usr/bin/env bash
# experiments/e15-session-density/rig/sample.sh OUT ORIGIN_EPOCH DURATION_S -- the 1 Hz host sampler (SPEC §9.1, §9.2).
#
# Appends one JSON object per second to OUT (samples.jsonl) until ORIGIN_EPOCH + DURATION_S, or
# until SIGTERM. Schema (analysis/record.py; Task 6 ruling):
#
#   t                   seconds since ORIGIN_EPOCH (rung.sh passes the epoch taken just before it
#                       execs the driver; rung.sh re-bases t onto the driver's own t0_epoch after
#                       the run, keeping ts -- see rung.sh "time origin")
#   ts                  wall clock, epoch seconds
#   mem_available_kb    /proc/meminfo MemAvailable
#   page_cache_kb       /proc/meminfo Cached
#   host_cpu_busy_pct   whole host, /proc/stat delta since the previous sample (absent on the first)
#   core_occ_lo, core_occ_hi   E24=1 only (experiments/e24-density-model/SPEC.md §3, §4.2): physical-core occupancy,
#                       0..1. Each CPU's busy fraction b over the same delta, from its cpuN line as host_cpu_busy_pct
#                       from the total; CPUs with the same $E15_SYS thread_siblings_list are one core. Per core,
#                       lo = max(b) of its threads and hi = min(1, sum b), each averaged over the cores. Absent on
#                       the first sample, and when no CPU has a topology file. With E24 unset (or anything but 1)
#                       neither field is written and the line is as before. SMT off (E26 X1): the kernel offlines the
#                       second threads, whose cpuN has no topology and no /proc/stat line, so they are never counted;
#                       each online CPU's list names itself only, so each is a core of one thread, with lo = hi = its
#                       own b (rig.test.sh "SMT off"; ruling R2 of E26's PLAN Task 5)
#   slice_mem_bytes     memory.current of the worker slice (e15.slice/e15-vms.slice: worker + VMs)
#   slice_cpu_usec      cpu.stat usage_usec of the same slice (cumulative)
#   e15_mem_bytes       memory.current of e15.slice (worker slice + relay + null-responder)
#   e15_cpu_usec        cpu.stat usage_usec of e15.slice (cumulative)
#   psi_cpu_some_avg10, psi_mem_some_avg10, psi_mem_full_avg10   host /proc/pressure
#   slice_psi_mem_some_avg10                                     worker slice memory.pressure
#   e15_mem_events      e15.slice memory.events {"high", "max", "oom_kill"} (cumulative counters;
#                       record.py takes their window start/end delta: "high" counts MemoryHigh
#                       reclaim throttling, which a memory_floor binding never sees). Absent when
#                       the file is unreadable
#   disk_used_pct, disk_used_kb   the filesystem holding /srv/e15 (df)
#   disk_read_mbs       read throughput of the block device holding /srv/e15, MB/s (10^6 bytes),
#                       /proc/diskstats sectors-read delta since the previous sample (absent on the
#                       first sample, or when the device is not found)
#   disk_await_ms       mean time per completed I/O (reads + writes) over the same delta, ms
#                       (absent when no I/O completed)
#   procs               process count ($E15_PROC/<pid> directories)
#   vm_mem              {"<cgroup>": memory.current} for every VM cgroup in the worker slice that
#                       holds a process (the worker's own service cgroup and idle pool cgroups are
#                       left out, so a median over vm_mem is a median over live VMs)
#   vm_fp               E17C=1 only (PLAN-E17C Task 3): {"<cgroup>": footprint} for the same VMs, the bytes the
#                       moca worker charges the VM (readLeaseFootprint, moca #974): memory.current less its
#                       reclaimable page cache, max(file - file_mapped - shmem - file_dirty - file_writeback, 0)
#                       from the cgroup's memory.stat, clamped at 0. A VM whose memory.stat is missing or lacks
#                       one of those five fields is left out (never written as 0)
#   vm_dirty            E17C=1 only: {"<cgroup>": memory.stat file_dirty} (bytes) for the same VMs, left out
#                       where memory.stat or its file_dirty is missing. With E17C unset (or anything but 1)
#                       neither field is written and the line is as before
#   host_slice_cpu_usec E26=1 only (experiments/e26-clock-cells/SPEC.md §9): cpu.stat usage_usec of
#                       e15.slice/e15-host.slice, where the e26-host arm's commands run (one scope per Exec;
#                       cumulative, null while the slice does not exist: systemd removes an empty slice, and the
#                       chain stops it at each e26-host rung's start and end, so a reader sums the positive steps).
#                       With E26 unset (or anything but 1) the field is not written and the line is as before
#   worker              the worker's /stats JSON (SH_DIAG_STATS_ADDR), when it answers
#
# Environment: E15_SLICE_DIR (default /sys/fs/cgroup/e15.slice), E15_STATS_URL
# (default http://127.0.0.1:9646/stats), E15_DISK_PATH (default /srv/e15; rung.sh passes the
# workspaces directory on fresh-metal, the device the guests read), E15_DISK_DEV (the
# diskstats device name; default: the device findmnt names for E15_DISK_PATH), E15_PROC (default
# /proc; tests point it at a fixture tree), E17C (1: write vm_fp and vm_dirty; rung.sh's environment,
# inherited), E24 (1: write core_occ_lo and core_occ_hi; inherited the same way), E15_SYS (default /sys; the
# topology root E24 reads, tests point it at a fixture tree), E26 (1: write host_slice_cpu_usec; inherited the same
# way).
set -uo pipefail

[ $# -eq 3 ] || {
  echo "usage: sample.sh OUT ORIGIN_EPOCH DURATION_S" >&2
  exit 2
}
OUT=$1
ORIGIN=$2
DURATION=$3
E15_DIR=${E15_SLICE_DIR:-/sys/fs/cgroup/e15.slice}
VMS_DIR=$E15_DIR/e15-vms.slice
STATS_URL=${E15_STATS_URL:-http://127.0.0.1:9646/stats}
DISK_PATH=${E15_DISK_PATH:-/srv/e15}
PROC=${E15_PROC:-/proc}
SYS=${E15_SYS:-/sys}
FP_ON=0
[ "${E17C:-}" != 1 ] || FP_ON=1
OCC_ON=0
[ "${E24:-}" != 1 ] || OCC_ON=1
HOSTCPU_ON=0
[ "${E26:-}" != 1 ] || HOSTCPU_ON=1
# The block device behind DISK_PATH, by name as /proc/diskstats lists it.
DISK_DEV=${E15_DISK_DEV:-}
if [ -z "$DISK_DEV" ] && command -v findmnt >/dev/null 2>&1; then
  majmin=$(findmnt -no MAJ:MIN -T "$DISK_PATH" 2>/dev/null | head -1 | tr -d ' ')
  [ -n "$majmin" ] && DISK_DEV=$(awk -v mm="$majmin" '$1":"$2==mm{print $3; exit}' "$PROC/diskstats" 2>/dev/null)
fi

stop=0
trap 'stop=1' TERM INT

# now: epoch seconds with microseconds, from bash itself (no fork).
now() { printf '%s' "${EPOCHREALTIME:-$(date +%s.%N)}"; }

# file_val FILE: first line of FILE, or empty.
file_val() {
  local v=""
  [ -r "$1" ] && read -r v <"$1"
  printf '%s' "$v"
}

# cpu_usec DIR: usage_usec from DIR/cpu.stat.
cpu_usec() {
  local k v
  [ -r "$1/cpu.stat" ] || return 0
  while read -r k v; do
    if [ "$k" = usage_usec ]; then
      printf '%s' "$v"
      return 0
    fi
  done <"$1/cpu.stat"
}

# psi FILE KIND: avg10 of the "some" or "full" line.
psi() {
  local kind f rest
  [ -r "$1" ] || return 0
  while read -r kind f rest; do
    if [ "$kind" = "$2" ]; then
      printf '%s' "${f#avg10=}"
      return 0
    fi
  done <"$1"
}

num() { [ -n "$1" ] && printf '%s' "$1" || printf 'null'; }

# mem_events FILE: {"high":N,"max":N,"oom_kill":N} from a cgroup memory.events, or empty.
mem_events() {
  local k v h="" m="" o=""
  [ -r "$1" ] || return 0
  while read -r k v; do
    case "$k" in high) h=$v ;; max) m=$v ;; oom_kill) o=$v ;; esac
  done <"$1"
  [ -n "$h$m$o" ] || return 0
  printf '{"high":%s,"max":%s,"oom_kill":%s}' "$(num "$h")" "$(num "$m")" "$(num "$o")"
}

# E24: each CPU's core, named by its thread_siblings_list ("0,48", "0-1"): "cpu0=0,48 cpu1=1,49 ...". Read once.
core_topo=""
if [ "$OCC_ON" = 1 ]; then
  for f in "$SYS"/devices/system/cpu/cpu[0-9]*/topology/thread_siblings_list; do
    sib=$(file_val "$f")
    [ -n "$sib" ] || continue
    c=${f%/topology/*}
    core_topo+="${core_topo:+ }${c##*/}=$sib"
  done
fi

prev_total=""
prev_idle=""
prev_cpu=""
prev_dts=""
prev_sect=""
prev_ios=""
prev_ioms=""

while [ "$stop" -eq 0 ]; do
  ts=$(now)
  t=$(awk -v a="$ts" -v b="$ORIGIN" 'BEGIN{printf "%.3f", a-b}')
  if awk -v t="$t" -v d="$DURATION" 'BEGIN{exit !(t>d)}'; then
    break
  fi

  memavail="" cached=""
  while read -r k v _; do
    case "$k" in
    MemAvailable:) memavail=$v ;;
    Cached:) cached=$v ;;
    esac
  done <"$PROC/meminfo"

  read -r _ u n s i w q sq st _ <"$PROC/stat"
  total=$((u + n + s + i + w + q + sq + st))
  idle=$((i + w))
  busy_field=""
  if [ -n "$prev_total" ] && [ "$total" -gt "$prev_total" ]; then
    busy_field=$(awk -v dt=$((total - prev_total)) -v di=$((idle - prev_idle)) \
      'BEGIN{printf "%.2f", (dt-di)*100.0/dt}')
  fi
  prev_total=$total
  prev_idle=$idle

  # E24: one awk pass over the cpuN lines. prev_cpu carries each CPU's "cpuN:total:idle" counters to the next
  # sample (awk's first output line); the second, when any core has a delta, is the two fields' JSON.
  occ_field=""
  if [ -n "$core_topo" ]; then
    occ=$(awk -v topo="$core_topo" -v prev="$prev_cpu" '
      BEGIN {
        n = split(topo, a, " "); for (j = 1; j <= n; j++) { split(a[j], kv, "="); core[kv[1]] = kv[2] }
        n = split(prev, a, " "); for (j = 1; j <= n; j++) { split(a[j], kv, ":"); pt[kv[1]] = kv[2]; pi[kv[1]] = kv[3] }
      }
      $1 ~ /^cpu[0-9]+$/ {
        t = $2 + $3 + $4 + $5 + $6 + $7 + $8 + $9; i = $5 + $6 # user..steal; idle + iowait
        st = st (st == "" ? "" : " ") $1 ":" t ":" i
        if (($1 in core) && ($1 in pt) && t > pt[$1]) {
          b = (t - pt[$1] - (i - pi[$1])) / (t - pt[$1]); c = core[$1]
          if (b < 0) b = 0; if (b > 1) b = 1 # a per-CPU iowait can step back
          if (!(c in lo) || b > lo[c]) lo[c] = b
          hi[c] += b
        }
      }
      END {
        print st
        for (c in lo) { nc++; sl += lo[c]; sh += (hi[c] > 1 ? 1 : hi[c]) }
        if (nc) printf ",\"core_occ_lo\":%.4f,\"core_occ_hi\":%.4f\n", sl / nc, sh / nc
      }' "$PROC/stat" 2>/dev/null)
    { read -r prev_cpu; read -r occ_field; } <<<"$occ"
  fi

  vm_json="" fp_json="" dirty_json=""
  if [ -d "$VMS_DIR" ]; then
    for d in "$VMS_DIR"/*/; do
      d=${d%/}
      name=${d##*/}
      case "$name" in *.service | *.scope | '*') continue ;; esac
      procs=$(file_val "$d/cgroup.procs")
      [ -n "$procs" ] || continue
      m=$(file_val "$d/memory.current")
      [ -n "$m" ] || continue
      vm_json+="${vm_json:+,}\"$name\":$m"
      [ "$FP_ON" = 1 ] || continue
      # E17C: one more read per VM, memory.stat, parsed in bash (no fork).
      [ -r "$d/memory.stat" ] || continue
      sf="" sm="" ss="" sd="" sw=""
      while read -r k v; do
        case "$k" in file) sf=$v ;; file_mapped) sm=$v ;; shmem) ss=$v ;; file_dirty) sd=$v ;; file_writeback) sw=$v ;; esac
      done <"$d/memory.stat"
      [ -n "$sd" ] && dirty_json+="${dirty_json:+,}\"$name\":$sd"
      [ -n "$sf" ] && [ -n "$sm" ] && [ -n "$ss" ] && [ -n "$sd" ] && [ -n "$sw" ] || continue
      rc=$((sf - sm - ss - sd - sw))
      [ "$rc" -gt 0 ] || rc=0
      fp=$((m - rc))
      [ "$fp" -gt 0 ] || fp=0
      fp_json+="${fp_json:+,}\"$name\":$fp"
    done
  fi

  pids=("$PROC"/[0-9]*)
  procs_n=${#pids[@]}

  disk=$(df -Pk "$DISK_PATH" 2>/dev/null | awk 'NR==2{gsub("%","",$5); print $5" "$3}')
  disk_pct=${disk% *}
  disk_kb=${disk#* }

  # /proc/diskstats: 4 reads completed, 6 sectors read, 7 ms reading, 8 writes completed, 11 ms writing
  dread_field="" dawait_field=""
  if [ -n "$DISK_DEV" ]; then
    ds=$(awk -v d="$DISK_DEV" '$3==d{print $4+$8, $6, $7+$11; exit}' "$PROC/diskstats" 2>/dev/null)
    if [ -n "$ds" ]; then
      read -r ios sect ioms <<<"$ds"
      if [ -n "$prev_dts" ]; then
        dread_field=$(awk -v ds=$((sect - prev_sect)) -v a="$ts" -v b="$prev_dts" \
          'BEGIN{dt=a-b; if (dt>0) printf "%.3f", ds*512/1e6/dt}')
        [ $((ios - prev_ios)) -gt 0 ] && dawait_field=$(awk -v m=$((ioms - prev_ioms)) -v n=$((ios - prev_ios)) 'BEGIN{printf "%.3f", m/n}')
      fi
      prev_dts=$ts prev_sect=$sect prev_ios=$ios prev_ioms=$ioms
    fi
  fi

  stats=""
  if command -v curl >/dev/null 2>&1; then
    stats=$(curl -s -m 0.5 "$STATS_URL" 2>/dev/null | tr -d '\n')
    case "$stats" in "{"*"}") ;; *) stats="" ;; esac
  fi

  line="{\"t\":$t,\"ts\":$ts,\"mem_available_kb\":$(num "$memavail"),\"page_cache_kb\":$(num "$cached")"
  [ -n "$busy_field" ] && line+=",\"host_cpu_busy_pct\":$busy_field"
  line+=$occ_field
  line+=",\"slice_mem_bytes\":$(num "$(file_val "$VMS_DIR/memory.current")")"
  line+=",\"slice_cpu_usec\":$(num "$(cpu_usec "$VMS_DIR")")"
  line+=",\"e15_mem_bytes\":$(num "$(file_val "$E15_DIR/memory.current")")"
  line+=",\"e15_cpu_usec\":$(num "$(cpu_usec "$E15_DIR")")"
  line+=",\"psi_cpu_some_avg10\":$(num "$(psi "$PROC/pressure/cpu" some)")"
  line+=",\"psi_mem_some_avg10\":$(num "$(psi "$PROC/pressure/memory" some)")"
  line+=",\"psi_mem_full_avg10\":$(num "$(psi "$PROC/pressure/memory" full)")"
  line+=",\"slice_psi_mem_some_avg10\":$(num "$(psi "$VMS_DIR/memory.pressure" some)")"
  mev=$(mem_events "$E15_DIR/memory.events")
  [ -n "$mev" ] && line+=",\"e15_mem_events\":$mev"
  line+=",\"disk_used_pct\":$(num "$disk_pct"),\"disk_used_kb\":$(num "$disk_kb")"
  [ -n "$dread_field" ] && line+=",\"disk_read_mbs\":$dread_field"
  [ -n "$dawait_field" ] && line+=",\"disk_await_ms\":$dawait_field"
  line+=",\"procs\":$procs_n,\"vm_mem\":{$vm_json}"
  [ "$FP_ON" = 1 ] && line+=",\"vm_fp\":{$fp_json},\"vm_dirty\":{$dirty_json}"
  [ "$HOSTCPU_ON" = 1 ] && line+=",\"host_slice_cpu_usec\":$(num "$(cpu_usec "$E15_DIR/e15-host.slice")")"
  [ -n "$stats" ] && line+=",\"worker\":$stats"
  line+="}"
  printf '%s\n' "$line" >>"$OUT"

  # Sleep to the next whole second after ORIGIN, so samples sit near integer t.
  frac=$(awk -v t="$t" 'BEGIN{f=t-int(t); s=1-f; if (s<0.05) s+=1; printf "%.3f", s}')
  sleep "$frac" &
  wait $! 2>/dev/null || true
done
