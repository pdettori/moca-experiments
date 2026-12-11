#!/usr/bin/env python3
"""E21 Phase 2 metrics for one N = 128 rung (SPEC §5, §7): E20's analysis/phase2.py metrics, plus the CPU and THP
measures criterion 3 and prediction 6 need.

    python3 -I metrics.py RUNG_DIR [--n 128] [--clk-tck 100] > metrics.json

RUNG_DIR is a phase2.sh rung directory: calls.jsonl, samples.jsonl (vm_sampler.py, 5 s), host-samples.jsonl (the
rung's E15 sampler), worker.log, params.json. Added to E20's metrics:

  vmm_cpu_s_per_vm_hour   over the window (the in-window calls' first send to last end): for each lease VM (a VM a
                          'lease start' line names) seen in at least two samples, the change in its Firecracker
                          cpu_ticks (utime + stime) between its first and last sample in the window, summed over the
                          VMs, in seconds (clk_tck ticks a second), divided by the summed time between those samples
                          (VM-hours). Lease rungs only.
  host_cpu_busy_pct_mean  the mean of the E15 sampler's host_cpu_busy_pct over the window (its ts field).
  thp_splits              the change in thp_split_page + thp_split_pmd over the rung's samples.
"""
import argparse
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for c in (os.path.join(HERE, "..", "..", "e20-pmem-dax-rootfs", "analysis"), os.path.join(HERE, "..", "..", "e20", "analysis")):
    if os.path.isdir(c):
        sys.path.insert(0, c)
        break
import phase0_readings as p0  # noqa: E402
import phase2  # noqa: E402


def window(calls):
    win = [c for c in calls if c.get("in_window")]
    if not win:
        return None, None
    return min(c["send_epoch"] for c in win), max(c["end_epoch"] for c in win)


def vmm_cpu(samples, lease_ids, t0, t1, clk_tck=100):
    first, last = {}, {}
    for s in samples:
        if not (t0 <= s["t"] <= t1):
            continue
        for v in s.get("vms", []):
            vid, ticks = v.get("vm_id"), v.get("cpu_ticks")
            if vid not in lease_ids or ticks is None:
                continue
            first.setdefault(vid, (s["t"], ticks))
            last[vid] = (s["t"], ticks)
    cpu_s = hours = 0.0
    n = 0
    for vid, (ta, ka) in first.items():
        tb, kb = last[vid]
        if tb <= ta:
            continue
        cpu_s += (kb - ka) / clk_tck
        hours += (tb - ta) / 3600.0
        n += 1
    return {"vms": n, "cpu_s": cpu_s, "vm_hours": hours, "per_vm_hour": (cpu_s / hours) if hours else None}


def host_busy(host_samples, t0, t1):
    v = [s["host_cpu_busy_pct"] for s in host_samples
         if s.get("host_cpu_busy_pct") is not None and t0 <= s.get("ts", -1) <= t1]
    return statistics.fmean(v) if v else None


def thp_splits(samples):
    v = [sum((s.get("vmstat") or {}).values()) for s in samples if s.get("vmstat")]
    return (max(v) - min(v)) if v else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("rung")
    ap.add_argument("--n", type=int, default=128)
    ap.add_argument("--clk-tck", type=int, default=100)
    a = ap.parse_args(argv)
    d = a.rung
    params = json.load(open(os.path.join(d, "params.json")))
    lease = params.get("arm", "").startswith("ship")
    wl = os.path.join(d, "worker.log")
    calls = p0.load_calls(os.path.join(d, "calls.jsonl"))
    samples = p0.load_samples(os.path.join(d, "samples.jsonl"))
    starts = phase2.lease_starts(wl)
    m = phase2.metrics(calls, samples, starts, phase2.restores_ms(wl), a.n, lease)
    t0, t1 = window(calls)
    lease_ids = {vm for v in starts.values() for (_, vm) in v}
    m["vmm_cpu"] = vmm_cpu(samples, lease_ids, t0, t1, a.clk_tck) if lease and t0 is not None else None
    hp = os.path.join(d, "host-samples.jsonl")
    m["host_cpu_busy_pct_mean"] = host_busy(p0.load_samples(hp), t0, t1) if os.path.exists(hp) and t0 is not None else None
    m["thp_splits"] = thp_splits(samples)
    m.update({"arm": params.get("arm"), "e20_fpr_order": params.get("e20_fpr_order"), "e20_leaf": params.get("e20_leaf")})
    json.dump(m, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
