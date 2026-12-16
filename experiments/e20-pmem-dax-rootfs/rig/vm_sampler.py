#!/usr/bin/env python3
"""E20's per-VM sampler (SPEC §5, PLAN Task 4): one JSON line per tick, while a rung runs.

    sudo python3 -I vm_sampler.py --vmcg /sys/fs/cgroup/e15.slice/e15-vms.slice --out FILE \
        [--interval 1] [--file NAME=PATH ...] [--pin-cg /sys/fs/cgroup/e20-pin] [--pin-bin BIN] [--stop FILE]

Each line holds:
  t        epoch seconds of the tick
  host     /proc/meminfo: MemTotal, MemAvailable, Cached, Mlocked, AnonPages, Mapped, Shmem (bytes)
  pin      the pin cgroup's memory.current (bytes), or null when there is no pin
  vmstat   E21: the host's thp_split_page and thp_split_pmd counters (/proc/vmstat)
  zram     E19: --zram's mm_stat (orig_data_size, compr_data_size, mem_used_total, mem_limit, mem_used_max,
           same_pages, pages_compacted, huge_pages), or null when there is no such device
  psi      E19: /proc/pressure/memory, {"some": {avg10, avg60, avg300, total}, "full": {...}}, or null
  files    {NAME: resident bytes} for each --file, from `e20-pin-file resident` (mincore)
  vms      one entry per VM cgroup under --vmcg that holds a firecracker process:
             cg, vm_id (Firecracker's --id, the worker's VM id), memory_current, stat (anon, file, file_mapped, shmem, file_dirty, file_writeback,
             pgmajfault), swap_current and swap_max (E19: memory.swap.current, and memory.swap.max as
             written: "max" or a number), pid, majflt, cpu_ticks (E21: utime + stime, in clock ticks), rollup (smaps_rollup: Rss, Pss, Pss_Anon, Pss_File,
             Shared_Clean, Shared_Dirty, Private_Clean, Private_Dirty, Swap, Locked) and pmem (the
             same fields summed over the VMAs that map a file named rootfs: the pmem device)
All sizes are bytes. The loop ends when --stop names a file that exists, or on SIGTERM.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

MEMINFO = ("MemTotal", "MemAvailable", "Cached", "Mlocked", "AnonPages", "Mapped", "Shmem", "SwapTotal", "SwapFree")
STAT = ("anon", "file", "file_mapped", "shmem", "file_dirty", "file_writeback", "pgmajfault")
SMAPS = ("Rss", "Pss", "Pss_Anon", "Pss_File", "Shared_Clean", "Shared_Dirty", "Private_Clean",
         "Private_Dirty", "Swap", "Locked")


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def meminfo(proc="/proc"):
    out = {}
    for line in (read(os.path.join(proc, "meminfo")) or "").splitlines():
        k, _, v = line.partition(":")
        if k in MEMINFO:
            out[k] = int(v.split()[0]) * 1024
    return out


def memstat(cg):
    out = {}
    for line in (read(os.path.join(cg, "memory.stat")) or "").splitlines():
        k, _, v = line.partition(" ")
        if k in STAT:
            out[k] = int(v)
    return out


def smaps_fields(text, keep=None):
    """Sum SMAPS fields over smaps text. keep(pathname) selects VMAs; None keeps every line (rollup)."""
    out = {k: 0 for k in SMAPS}
    take = keep is None
    for line in text.splitlines():
        head = line.split(None, 1)
        if not head:
            continue
        if keep is not None and "-" in head[0] and not head[0].endswith(":"):
            parts = line.split()
            take = keep(parts[5] if len(parts) > 5 else "")
            continue
        if take and head[0].endswith(":") and head[0][:-1] in out:
            out[head[0][:-1]] += int(line.split()[1]) * 1024
    return out


def is_rootfs(path):
    return os.path.basename(path.replace(" (deleted)", "")) == "rootfs"


def majflt(stat_text):
    # /proc/PID/stat: comm may hold spaces; fields after the last ')' start at field 3 (state).
    rest = stat_text.rsplit(")", 1)[1].split()
    return int(rest[9])  # field 12, majflt


def cpu_ticks(stat_text):
    """utime + stime (fields 14 and 15 of /proc/PID/stat), in clock ticks."""
    rest = stat_text.rsplit(")", 1)[1].split()
    return int(rest[11]) + int(rest[12])


VMSTAT = ("thp_split_page", "thp_split_pmd")
ZRAM = ("orig_data_size", "compr_data_size", "mem_used_total", "mem_limit", "mem_used_max", "same_pages",
        "pages_compacted", "huge_pages")


def zram(dev):
    """E19: a zram device's mm_stat as named fields (bytes, or pages for the page counts), or None."""
    text = read(os.path.join(dev, "mm_stat")) if dev else None
    if not text:
        return None
    return dict(zip(ZRAM, (int(x) for x in text.split())))


def psi(proc="/proc"):
    text = read(os.path.join(proc, "pressure", "memory"))
    if not text:
        return None
    out = {}
    for line in text.splitlines():
        kind, *kv = line.split()
        out[kind] = {k: (float(v) if "." in v else int(v)) for k, v in (x.split("=", 1) for x in kv)}
    return out


def vmstat(proc="/proc"):
    out = {}
    for line in (read(os.path.join(proc, "vmstat")) or "").splitlines():
        k, _, v = line.partition(" ")
        if k in VMSTAT:
            out[k] = int(v)
    return out


def fc_pids(cg, proc="/proc"):
    pids = []
    for p in (read(os.path.join(cg, "cgroup.procs")) or "").split():
        comm = (read(os.path.join(proc, p, "comm")) or "").strip()
        if comm.startswith("firecracker"):
            pids.append(int(p))
    return pids


def vm_id(pid, proc="/proc"):
    """Firecracker's --id argument (the worker's VM id, as its lease log names it), or None."""
    try:
        with open(os.path.join(proc, str(pid), "cmdline"), "rb") as f:
            args = f.read().split(b"\0")
    except OSError:
        return None
    for i, a in enumerate(args[:-1]):
        if a == b"--id":
            return args[i + 1].decode(errors="replace")
    return None


def vm_entry(cg, proc="/proc", full=True):
    pids = fc_pids(cg, proc)
    if not pids:
        return None
    pid = pids[0]
    cur = read(os.path.join(cg, "memory.current"))
    sw = read(os.path.join(cg, "memory.swap.current"))
    swmax = read(os.path.join(cg, "memory.swap.max"))
    e = {"cg": os.path.basename(cg), "vm_id": vm_id(pid, proc), "memory_current": int(cur) if cur else None,
         "stat": memstat(cg), "swap_current": int(sw) if sw else None,
         "swap_max": None if swmax is None else (swmax.strip() if swmax.strip() == "max" else int(swmax)),
         "pid": pid, "majflt": None, "rollup": None, "pmem": None}
    st = read(os.path.join(proc, str(pid), "stat"))
    if st:
        e["majflt"] = majflt(st)
        e["cpu_ticks"] = cpu_ticks(st)
    roll = read(os.path.join(proc, str(pid), "smaps_rollup"))
    if roll:
        e["rollup"] = smaps_fields(roll)
    sm = read(os.path.join(proc, str(pid), "smaps")) if full else None
    if sm:
        e["pmem"] = smaps_fields(sm, is_rootfs)
    return e


def vm_cgroups(vmcg):
    out = []
    for name in sorted(os.listdir(vmcg)):
        p = os.path.join(vmcg, name)
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "cgroup.procs")):
            out.append(p)
    return out


def resident(pin_bin, files):
    if not files or not pin_bin:
        return {}
    r = subprocess.run([pin_bin, "resident"] + [p for _, p in files], capture_output=True, text=True)
    by_path = {}
    for line in r.stdout.splitlines():
        row = json.loads(line)
        by_path[row["file"]] = row.get("resident_bytes")
    return {n: by_path.get(p) for n, p in files}


def tick(args, files, proc="/proc"):
    pin = read(os.path.join(args.pin_cg, "memory.current")) if args.pin_cg else None
    vms = [e for e in (vm_entry(c, proc) for c in vm_cgroups(args.vmcg)) if e]
    return {"t": round(time.time(), 3), "host": meminfo(proc), "vmstat": vmstat(proc), "pin": int(pin) if pin else None,
            "zram": zram(getattr(args, "zram", None)), "psi": psi(proc),
            "files": resident(args.pin_bin, files), "vms": vms}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--vmcg", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--file", action="append", default=[], help="NAME=PATH, resident bytes per tick")
    ap.add_argument("--pin-cg", default="/sys/fs/cgroup/e20-pin")
    ap.add_argument("--pin-bin", default="/srv/e15/bin/e20-pin-file")
    ap.add_argument("--stop", default=None)
    ap.add_argument("--zram", default="/sys/block/zram0", help="E19: the zram device to sample (absent: null)")
    ap.add_argument("--ticks", type=int, default=0, help="stop after this many ticks (0: no limit)")
    args = ap.parse_args(argv)
    files = [tuple(f.split("=", 1)) for f in args.file]
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    n = 0
    with open(args.out, "a", buffering=1) as out:
        while not stopping and not (args.stop and os.path.exists(args.stop)):
            t0 = time.monotonic()
            out.write(json.dumps(tick(args, files), separators=(",", ":")) + "\n")
            n += 1
            if args.ticks and n >= args.ticks:
                break
            time.sleep(max(0.0, args.interval - (time.monotonic() - t0)))  # timing: the sampler's own period
    return 0


if __name__ == "__main__":
    sys.exit(main())
