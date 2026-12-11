#!/usr/bin/env python3
"""E20 Phase 0 readings and gate (SPEC §6, PLAN Tasks 5 and 8).

    python3 -I phase0_readings.py readings --calls RUN/calls.jsonl --samples RUN/e20-samples.jsonl --arm ARM
    python3 -I phase0_readings.py gate --blk BLK.json --dax PIN.json [--class py_import] [--reading plus15]
    python3 -I phase0_readings.py pair --calls RUN/calls.jsonl --samples RUN/e20-samples.jsonl
    python3 -I phase0_readings.py summary PHASE0_DIR      (a Markdown table of every cell's readings.json)

`readings` writes one JSON object to stdout: per session, the class, the first and second calls'
observed_ms, and the VM's memory at four readings, all relative to the END of the session's second
call (the driver's ts, its send time, plus observed_ms):

  peak     the tick with the highest private memory while the session's calls ran
  plus15   the first tick at or after end + 15 s (within 3 s)
  plus45   the first tick at or after end + 45 s (within 3 s)
  tail     the last tick at least 1 s before the session's next call was sent

The VM at a tick is the one with the largest memory.current (Phase 0 runs one session at a time; the
worker's paused standbys hold a few MiB). Per reading: private (Firecracker Private_Clean +
Private_Dirty, the per-VM cost a further VM adds), pss, rss, pmem_rss (the rootfs VMA), memory_current,
charge (the worker's LeaseBytes formula from memory.stat), host_used (MemTotal - MemAvailable), pin
(the pin cgroup's memory.current) and the image files' resident bytes.

`pair` is SPEC §6 step 5: at the last session's plus15 tick, every VM holding more than 32 MiB of private
memory (the leases; standbys hold a few MiB), with its pmem VMA's Rss and Pss and its cgroup's file_mapped,
beside the rootfs file's resident bytes and the pin's charge. One host copy shows as rootfs_resident close to
the largest pmem Rss rather than their sum, and as each VM's pmem Pss below its Rss.

`gate` judges SPEC §6's gate on two `readings` outputs: saving = blk own - dax own (see own()) at the
reading, for the class's sessions (median when several). Pass when saving >= 32 MiB and >= 10% of blk.
"""
import argparse
import json
import statistics
import sys

MIB = 1 << 20
WINDOW_S = 3.0


def ts_epoch(ts):
    """The driver's ts (RFC 3339, UTC, up to nanoseconds, the call's send time) as epoch seconds."""
    import datetime
    import re
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z$", ts)
    if not m:
        raise ValueError(f"not an RFC 3339 UTC time: {ts!r}")
    base = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    frac = float("0." + m.group(2)) if m.group(2) else 0.0
    return base.timestamp() + frac


def load_calls(path):
    """calls.jsonl's call rows, each with send_epoch (from ts) and end_epoch (send + observed_ms)."""
    calls = []
    for line in open(path):
        row = json.loads(line)
        if "session" in row and "call" in row and "ts" in row:
            calls.append(row)
    for c in calls:
        c["send_epoch"] = ts_epoch(c["ts"])
        c["end_epoch"] = c["send_epoch"] + c["observed_ms"] / 1000.0
    return calls


def load_samples(path):
    return [json.loads(l) for l in open(path) if l.strip()]


def private(vm):
    r = vm.get("rollup") or {}
    return r.get("Private_Clean", 0) + r.get("Private_Dirty", 0)


def pmem_private(vm):
    m = vm.get("pmem") or {}
    return m.get("Private_Clean", 0) + m.get("Private_Dirty", 0)


def own(vm):
    """The VM's own memory, the gate figure (SPEC v0.4): Firecracker's private pages less those of the pmem VMA.
    smaps counts a page as private when one process maps it, so with one unpinned DAX VM the rootfs file's pages
    read as private though the next VM shares them; they are the once-per-host file cost, not the VM's."""
    return private(vm) - pmem_private(vm)


def charge(vm):
    s = vm.get("stat") or {}
    cur = vm.get("memory_current") or 0
    excl = s.get("file", 0) - s.get("file_mapped", 0) - s.get("shmem", 0) - s.get("file_dirty", 0) - s.get("file_writeback", 0)
    return cur - max(excl, 0)


def the_vm(tick, vm_id=None):
    """The session's VM at a tick: the one with vm_id (a VM id, or a set of them: a per-Exec session's VMs) when the
    worker log named it, else the one with the most memory (Phase 0's single sessions)."""
    vms = [v for v in tick.get("vms", []) if v.get("memory_current") is not None]
    if vm_id is not None:
        ids = vm_id if isinstance(vm_id, (set, frozenset)) else {vm_id}
        for v in vms:
            if v.get("vm_id") in ids:
                return v
        return None
    return max(vms, key=lambda v: v["memory_current"]) if vms else None


def lease_vms(worker_log):
    """{workspace_key: vm id} from the worker's 'lease start' lines (the session id is the workspace key)."""
    import re
    out = {}
    for line in open(worker_log, errors="replace"):
        m = re.search(r'lease start workspace_key="([^"]+)" vm=(\S+)', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def exec_vms(worker_log):
    """{workspace_key: frozenset of vm ids} from the worker's 'exec req=... workspace_key=... vm=' lines: a per-Exec
    session's VMs, one per call."""
    import re
    out = {}
    for line in open(worker_log, errors="replace"):
        m = re.search(r'exec req=\S+ workspace_key="([^"]+)" .*?\bvm=(\S+)', line)
        if m:
            out.setdefault(m.group(1), set()).add(m.group(2))
    return {k: frozenset(v) for k, v in out.items()}


def reading(tick, vm_id=None):
    if tick is None:
        return None
    vm = the_vm(tick, vm_id)
    h = tick.get("host", {})
    out = {"t": tick["t"], "host_used": h.get("MemTotal", 0) - h.get("MemAvailable", 0), "pin": tick.get("pin"),
           "files": tick.get("files", {})}
    if vm:
        r = vm.get("rollup") or {}
        out.update({"cg": vm["cg"], "own": own(vm), "private": private(vm), "pmem_private": pmem_private(vm),
                    "pss": r.get("Pss"), "rss": r.get("Rss"),
                    "pmem_rss": (vm.get("pmem") or {}).get("Rss"), "memory_current": vm["memory_current"],
                    "charge": charge(vm), "majflt": vm.get("majflt")})
    return out


def first_at(samples, t, window=WINDOW_S):
    for s in samples:
        if t <= s["t"] <= t + window:
            return s
    return None


def last_before(samples, t, after):
    best = None
    for s in samples:
        if after <= s["t"] <= t:
            best = s
    return best


def readings(calls, samples, arm, vmmap=None):
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    out = []
    for sess, cs in sorted(by.items()):
        cs.sort(key=lambda c: c["call"])
        if len(cs) < 2:
            continue
        first, second = cs[0], cs[1]
        nxt = cs[2] if len(cs) > 2 else None
        end = second["end_epoch"]
        vid = (vmmap or {}).get(sess)
        during = [s for s in samples if first["send_epoch"] <= s["t"] <= end and the_vm(s, vid)]
        peak = max(during, key=lambda s: own(the_vm(s, vid)), default=None)
        tail_t = (nxt["send_epoch"] - 1.0) if nxt else (samples[-1]["t"] if samples else end)
        out.append({
            "session": sess, "class": second["class"], "arm": arm,
            "vm_id": sorted(vid) if isinstance(vid, (set, frozenset)) else vid,
            "first_send": first["send_epoch"],
            "ok": all(c.get("status") == "ok" for c in cs[:2]),
            "first_ms": first["observed_ms"], "second_ms": second["observed_ms"],
            "readings": {
                "peak": reading(peak, vid),
                "plus15": reading(first_at(samples, end + 15), vid),
                "plus45": reading(first_at(samples, end + 45), vid) if nxt is None or nxt["send_epoch"] > end + 45 else None,
                "tail": reading(last_before(samples, tail_t, end + 1), vid) if nxt is not None else None,
            },
        })
    return {"arm": arm, "sessions": out}


def gate(blk, dax, cls="py_import", which="plus15", key="own"):
    def vals(doc):
        v = [s["readings"][which][key] for s in doc["sessions"]
             if s["class"] == cls and s["readings"].get(which) and s["readings"][which].get(key) is not None]
        if not v:
            raise SystemExit(f"{doc['arm']}: no {cls} session with a {which} reading")
        return statistics.median(v)
    b, d = vals(blk), vals(dax)
    saving = b - d
    ok = saving >= 32 * MIB and saving >= 0.10 * b
    return {"class": cls, "reading": which, "figure": key, "blk_mib": round(b / MIB, 1), "dax_mib": round(d / MIB, 1),
            "saving_mib": round(saving / MIB, 1), "saving_share": round(saving / b, 3) if b else None,
            "rule": "saving >= 32 MiB and >= 10% of blk", "pass": ok}


def pair(calls, samples, min_private=32 * MIB):
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    last = max(by.values(), key=lambda cs: min(c["send_epoch"] for c in cs))
    last.sort(key=lambda c: c["call"])
    if len(last) < 2:
        raise SystemExit("pair: the last session has fewer than two calls")
    t = first_at(samples, last[1]["end_epoch"] + 15)
    if t is None:
        raise SystemExit("pair: no tick at the last session's plus15")
    vms = []
    for v in t.get("vms", []):
        if private(v) < min_private:
            continue
        pm = v.get("pmem") or {}
        vms.append({"cg": v["cg"], "private": private(v), "pmem_rss": pm.get("Rss"), "pmem_pss": pm.get("Pss"),
                    "file_mapped": (v.get("stat") or {}).get("file_mapped")})
    rss = [v["pmem_rss"] or 0 for v in vms]
    res = (t.get("files") or {}).get("rootfs")
    return {"t": t["t"], "vms": vms, "rootfs_resident": res, "pin": t.get("pin"),
            "max_pmem_rss": max(rss, default=0), "sum_pmem_rss": sum(rss),
            # One host copy: without a pin, the file's resident bytes are below the VMs' summed pmem Rss; with one,
            # the pin holds the file once (its charge covers the resident bytes) and the VMs' pmem Pss is shared.
            "one_copy": bool(len(vms) >= 2 and res is not None and (
                res < sum(rss) if not t.get("pin") else res <= t["pin"] and all(
                    (v["pmem_pss"] or 0) < (v["pmem_rss"] or 0) for v in vms)))}


def summary(root):
    """One Markdown row per cell (FIXTURE/ROOTFS/MODE/CLASS/readings.json under root), first session only:
    first and second call ms, then private memory in MiB at each reading, and the rootfs file's resident MiB
    at plus15. A missing reading is '-'."""
    import os
    rows = []
    for d, _, files in sorted(os.walk(root)):
        if "readings.json" not in files:
            continue
        rel = os.path.relpath(d, root).split(os.sep)
        if len(rel) != 4:
            continue
        doc = json.load(open(os.path.join(d, "readings.json")))
        if not doc["sessions"]:
            continue
        s = doc["sessions"][0]
        r = s["readings"]
        def mib(x, k="own"):
            return "-" if not x or x.get(k) is None else "%.0f" % (x[k] / MIB)
        res = (r.get("plus15") or {}).get("files", {}).get("rootfs")
        rows.append("| " + " | ".join(rel + ["yes" if s["ok"] else "NO", "%.0f" % s["first_ms"], "%.0f" % s["second_ms"],
                                              mib(r.get("peak")), mib(r.get("plus15")), mib(r.get("plus45")),
                                              mib(r.get("tail")), "-" if res is None else "%.0f" % (res / MIB)]) + " |")
    head = ("| fixture | rootfs | mode | class | ok | first ms | second ms | own peak MiB | own +15 s MiB | own +45 s MiB | "
            "own tail MiB | rootfs resident MiB |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
    return head + "\n" + "\n".join(rows) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("readings")
    r.add_argument("--calls", required=True)
    r.add_argument("--samples", required=True)
    r.add_argument("--arm", required=True)
    r.add_argument("--worker-log", default=None, help="map lease sessions to their VM by the lease start lines")
    r.add_argument("--exec-log", default=None, help="map per-Exec sessions to their VMs by the exec lines")
    g = sub.add_parser("gate")
    g.add_argument("--blk", required=True)
    g.add_argument("--dax", required=True)
    g.add_argument("--class", dest="cls", default="py_import")
    g.add_argument("--reading", default="plus15")
    sm = sub.add_parser("summary")
    sm.add_argument("root")
    q = sub.add_parser("pair")
    q.add_argument("--calls", required=True)
    q.add_argument("--samples", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "summary":
        sys.stdout.write(summary(a.root))
        return 0
    if a.cmd == "readings":
        vmmap = lease_vms(a.worker_log) if a.worker_log else (exec_vms(a.exec_log) if a.exec_log else None)
        doc = readings(load_calls(a.calls), load_samples(a.samples), a.arm, vmmap)
    elif a.cmd == "pair":
        doc = pair(load_calls(a.calls), load_samples(a.samples))
    else:
        doc = gate(json.load(open(a.blk)), json.load(open(a.dax)), a.cls, a.reading)
    json.dump(doc, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
