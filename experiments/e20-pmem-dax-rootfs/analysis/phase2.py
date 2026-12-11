#!/usr/bin/env python3
"""E20 Phase 2 metrics for one N = 128 rung (SPEC §7-§8, sealed deviation D3 for the definitions below).

    python3 -I phase2.py RUNG_DIR [--n 128] > metrics.json

RUNG_DIR holds phase2.sh's copies: calls.jsonl, samples.jsonl (5 s), worker.log, params.json.

Definitions (D3, fixed before any Phase 2 run):
  window        the rung's in-window calls (the driver's in_window); ticks from the first in-window send to the last
                in-window end
  session VM    a lease session's VM for a call is the latest 'lease start' of its workspace key at or before the
                call's send (worker.log, 1 s resolution)
  readings      for each ok in-window call of a lease rung whose session's next call is sent later than end + 15 s
                (+45 s): the first sample in [end + 15, end + 21] s ([end + 45, end + 51]) that holds the session VM
  host memory   per reading: the VM's own memory + max(the rootfs file's resident bytes, the pin's charge) / N
                (deviation D5: D3 summed the two, which counts the pinned file twice)
  per VM        pooled over the rung's readings: their mean (and median)
  cross-check   over the window's ticks: mean of (MemTotal - MemAvailable - base) / N, against the mean of
                (sum of every VM's own memory + max(rootfs resident, pin)) / N (D5); base is the last sample before the first
                call of the rung (the worker is up, no session has run). Their ratio must be within 0.90-1.10.
  host total    mean over the window's ticks of MemTotal - MemAvailable - base (control_pin)
  latency       per class, ok in-window calls: 'first' = a session's first call (call 0), 'second' = every later
                call; median and nearest-rank p95. 'post-idle first' = a call whose session's previous call ended
                more than 30 s before it was sent.
  restore       the worker's 'restore phases ... total_us', every restore in worker.log
  skew          per reading, the worker's charge (memory.current less unmapped clean cache) minus own memory
"""
import argparse
import datetime
import json
import math
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(__file__))
import phase0_readings as p0  # noqa: E402

MIB = 1 << 20


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def med(xs):
    return statistics.median(xs) if xs else None


def mean(xs):
    return statistics.fmean(xs) if xs else None


LOG_TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z ")


def log_epoch(line):
    m = LOG_TS.match(line)
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()


def lease_starts(worker_log):
    """{workspace key: [(epoch, vm id), ...]} in log order."""
    out = {}
    for line in open(worker_log, errors="replace"):
        m = re.search(r'lease start workspace_key="([^"]+)" vm=(\S+)', line)
        t = log_epoch(line)
        if m and t is not None:
            out.setdefault(m.group(1), []).append((t, m.group(2)))
    return out


def restores_ms(worker_log):
    v = []
    for line in open(worker_log, errors="replace"):
        m = re.search(r"restore phases .* total_us=(\d+)", line)
        if m:
            v.append(int(m.group(1)) / 1000.0)
    return v


def vm_at(starts, key, t):
    best = None
    for (ts, vm) in starts.get(key, []):
        if ts <= t + 1.0:  # the log has 1 s resolution
            best = vm
    return best


class Ticks:
    """Samples indexed by time (bisect) and each sample's VMs by id."""

    def __init__(self, samples):
        import bisect
        self._bisect = bisect
        self.samples = sorted(samples, key=lambda s: s["t"])
        self.ts = [s["t"] for s in self.samples]
        self.byid = [{v.get("vm_id"): v for v in s.get("vms", [])} for s in self.samples]

    def with_vm(self, lo, hi, vm_id):
        i = self._bisect.bisect_left(self.ts, lo)
        while i < len(self.ts) and self.ts[i] <= hi:
            v = self.byid[i].get(vm_id)
            if v is not None:
                return self.samples[i], v
            i += 1
        return None, None


def tick_with(samples, lo, hi, vm_id):
    return Ticks(samples).with_vm(lo, hi, vm_id)


def shared(tick):
    """The host's once-per-host rootfs cost at a tick (deviation D5): the rootfs file's resident bytes, or with a pin
    the pin's charge when larger. The pin faults the file in from its own cgroup, so its charge IS those resident
    pages (plus its page tables); adding the two would count the file twice."""
    f = tick.get("files") or {}
    res, pin = f.get("rootfs") or 0, tick.get("pin") or 0
    return max(res, pin)


def host_used(tick):
    h = tick.get("host") or {}
    return h.get("MemTotal", 0) - h.get("MemAvailable", 0)


def metrics(calls, samples, starts, restores, n=128, lease=True):
    win = [c for c in calls if c.get("in_window")]
    out = {"n": n, "calls_in_window": len(win), "ok_in_window": sum(1 for c in win if c.get("status") == "ok")}
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    for cs in by.values():
        cs.sort(key=lambda c: c["call"])
    nxt, prev = {}, {}
    for cs in by.values():
        for a, b in zip(cs, cs[1:]):
            nxt[id(a)] = b
            prev[id(b)] = a
    # latency
    lat = {}
    for c in win:
        if c.get("status") != "ok":
            continue
        d = lat.setdefault(c["class"], {"first": [], "second": [], "all": [], "post_idle_first": []})
        d["first" if c["call"] == 0 else "second"].append(c["observed_ms"])
        d["all"].append(c["observed_ms"])
        p = prev.get(id(c))
        if p is not None and c["send_epoch"] - p["end_epoch"] > 30:
            d["post_idle_first"].append(c["observed_ms"])
    out["latency"] = {k: {kk: {"n": len(vv), "median": med(vv), "p95": p95(vv)} for kk, vv in d.items()}
                      for k, d in sorted(lat.items())}
    out["restore_ms"] = {"n": len(restores), "median": med(restores), "p95": p95(restores)}
    t0 = min((c["send_epoch"] for c in win), default=None)
    t1 = max((c["end_epoch"] for c in win), default=None)
    base = None
    first_send = min((c["send_epoch"] for c in calls), default=None)
    for s in samples:
        if t0 is not None and s["t"] < first_send:
            base = s
    ticks = [s for s in samples if t0 is not None and t0 <= s["t"] <= t1]
    if base is not None and ticks:
        hm = [(host_used(s) - host_used(base)) / n for s in ticks]
        vm = [(sum(p0.own(v) for v in s.get("vms", [])) + shared(s)) / n for s in ticks]
        out["crosscheck"] = {"host_measured_per_vm_mib": mean(hm) / MIB, "vms_plus_shared_per_vm_mib": mean(vm) / MIB,
                             "ratio": (mean(hm) / mean(vm)) if mean(vm) else None, "ticks": len(ticks)}
        out["host_total_mib"] = mean([host_used(s) - host_used(base) for s in ticks]) / MIB
    else:
        out["crosscheck"] = None
        out["host_total_mib"] = None
    if not lease:
        return out
    idx = Ticks(samples)
    reads = {"plus15": [], "plus45": []}
    for c in win:
        if c.get("status") != "ok":
            continue
        b = nxt.get(id(c))
        vid = vm_at(starts, c["session"], c["send_epoch"])
        if vid is None:
            continue
        for k, off in (("plus15", 15), ("plus45", 45)):
            if b is not None and b["send_epoch"] <= c["end_epoch"] + off:
                continue
            s, v = idx.with_vm(c["end_epoch"] + off, c["end_epoch"] + off + 6, vid)
            if v is None:
                continue
            own = p0.own(v)
            reads[k].append({"own": own, "host_per_vm": own + shared(s) / n, "charge": p0.charge(v),
                             "class": c["class"]})
    out["readings"] = {}
    for k, rs in reads.items():
        out["readings"][k] = {
            "n": len(rs),
            "host_per_vm_mib": {"mean": (mean([r["host_per_vm"] for r in rs]) or 0) / MIB if rs else None,
                                "median": (med([r["host_per_vm"] for r in rs]) or 0) / MIB if rs else None},
            "own_mib": {"mean": mean([r["own"] for r in rs]) / MIB if rs else None},
            "skew_max_mib": max([(r["charge"] - r["own"]) for r in rs], default=0) / MIB if rs else None,
            "skew_over_100mib": sum(1 for r in rs if r["charge"] - r["own"] > 100 * MIB),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("rung")
    ap.add_argument("--n", type=int, default=128)
    a = ap.parse_args(argv)
    d = a.rung
    params = json.load(open(os.path.join(d, "params.json")))
    lease = params.get("arm", "").startswith("ship")
    wl = os.path.join(d, "worker.log")
    m = metrics(p0.load_calls(os.path.join(d, "calls.jsonl")), p0.load_samples(os.path.join(d, "samples.jsonl")),
                lease_starts(wl), restores_ms(wl), a.n, lease)
    m.update({"arm": params.get("arm"), "e20_rootfs": params.get("e20_rootfs"), "e20_pinned": params.get("e20_pinned")})
    json.dump(m, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
