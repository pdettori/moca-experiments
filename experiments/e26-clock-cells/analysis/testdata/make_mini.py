#!/usr/bin/env python3
"""Writes testdata/e26-mini/, the synthetic E26 rig output that test_check_predictions.py and test_results.py read.

  python3 make_mini.py      (rewrites e26-mini/ beside this file)

Every value is made up: no hostnames, addresses or tokens. The tree:

  runs/<point>/<arm>/N<n>[-TAG][-s<seed>]/   E26's rung dirs (verdict.py's layout, chain.sh's tags), with only the
                                             files the report reads: params, the rung's baseline copy, record, calls,
                                             samples, perf, E24's verdict, and for X2 the cpuidle snapshots
  runs/default/e24-resident/N128|N192|N256/  E24's cell A rungs, copied from E24's analysis/testdata/results-mini (the
                                             anchor's information reading re-judges them)
  runs/anchor/e24-resident/N1/baseline.json  the all-core anchor's N = 1 calibration (information only, SPEC §11)
  predictions-M.json                         a mini model M: cells D, Cp, H, X1off, and T, X2base, X1on cells that the
                                             checker must never score (SPEC §7)
  e24-cal/runs/...                           a live calibration's baseline.json and probe dirs for make_thresholds.py's test

Each rung: per seed, TRACES traces (the session clusters); each trace 5 long `test` calls (planned 2000 ms) at the
trace's slowdown and 1 short `read` call (planned 500 ms) with SHORT_ADDED ms added. A rung's traces sit at slowdown
slow + spread x (-1, -1/3, 1/3, 1), so spread sets the session-cluster interval's width. The baseline copy has no added
latency at N = 1 (slowdown = observed / planned).
"""
import hashlib
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "e26-mini")
E24_MINI = os.path.normpath(os.path.join(HERE, "..", "..", "..", "e24-density-model", "analysis", "testdata",
                                         "results-mini"))
T0 = 1_800_000_000.0
WARMUP, WINDOW = 100, 100
TRACES = 4
OFFS = (-1.0, -1.0 / 3, 1.0 / 3, 1.0)
LONG_PLANNED, SHORT_PLANNED, LONG_PER_TRACE = 2000, 500, 5
LIB_DEFAULT = "/srv/e15/src/e15/commands/library.json"
LIB_PIN = "/srv/e15/src/e24/library/library-pin2700.json"
_EXP = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
LIB_SHA = {p: hashlib.sha256(open(os.path.join(_EXP, rel), "rb").read()).hexdigest() for p, rel in (
    (LIB_DEFAULT, os.path.join("e15-session-density", "results", "metal", "library.json")),
    (LIB_PIN, os.path.join("e24-density-model", "library", "library-pin2700.json")))}  # the files the rig replays
HOST = "e26-host"
ARM_CPU_PER = {"e24-resident": 100.0, "e24-sbx": 50.0, "e24-lease": 80.0, HOST: 1000.0}  # sessions per worker-slice core


def HOST_SLICE_USEC(n, t):
    """e15-host.slice's usage_usec at sample t: n / 200 cores, the counter restarting at t = 150 (the slice removed
    and recreated); in the window [100, 200] (samples 120, 150, 180) its CPU is (30 + 30) s x n / 200."""
    return int(n / 200.0 * (t if t < 150 else t - 150 + 30) * 1e6)


LATENCY_US = {"POLL": 0, "C1": 2, "C1E": 10, "C6": 170}  # each CPU's cpuidle exit latencies: sum 182 us


def jdump(obj, *parts):
    p = os.path.join(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")


def jlines(rows, *parts):
    p = os.path.join(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.writelines(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)


def dname(n, tag, seed):
    return "N%d%s%s" % (n, "-" + tag if tag else "", "" if seed == 1 else "-s%d" % seed)


def cpuidle(shares):
    """cpuidle-start.json and -end.json for 2 CPUs whose idle time splits as shares {state: share} (1 s of idle per
    CPU between the snapshots)."""
    names = ("POLL", "C1", "C1E", "C6")

    def snap(scale):
        return {"cpus": {"cpu%d" % c: {"online": 1, "states": {
            "state%d" % i: {"name": nm, "usage": int(1000 * scale), "time": int(1_000_000 * shares.get(nm, 0) * scale),
                            "disable": 0, "latency": LATENCY_US[nm], "residency": 0}
            for i, nm in enumerate(names)}} for c in range(2)}}
    return snap(1), snap(2)


def rung(point, arm, n, tag, seed, slow, spread=0.01, label=None, cpu=20.0, occ=(0.40, 0.50), avail_gib=300.0,
         psi=0.1, mhz=3300.0, llc=2.0e6, dram=1100.0, short_added=20.0, shares=None):
    d = os.path.join(OUT, "runs", point, arm, dname(n, tag, seed))
    lib = LIB_PIN if "pin2700" in point else LIB_DEFAULT
    jdump({"n": n, "arm": arm, "point": point, "seed": seed, "warmup_s": WARMUP, "window_s": WINDOW, "floor_mb": 1536,
           "library": lib, "library_sha256": LIB_SHA[lib], "baseline_path": "/srv/e15/runs/%s/%s/N1/baseline.json" % (point, arm)}, d, "params.json")
    jdump({"global_median_ms": 0.0, "class_medians": {}}, d, "baseline.json")
    jdump({"n": n, "conditions": {"no_failures": True, "no_refusals": True, "pace": True}, "repeat_required": False,
           "distinct_trace_share": 0.9, "replayed_duty": {"median": 0.04}, "refusals_by_reason": {}}, d, "record.json")
    calls, worst = [], 0.0
    for k, off in enumerate(OFFS[:TRACES]):
        s = round(slow + spread * off, 4)
        worst = max(worst, s)
        sess, tr = "s%d-%d" % (seed, k), "t%d-%d" % (seed, k)
        calls += [{"session": sess, "trace": tr, "class": "test", "planned_dur_ms": LONG_PLANNED, "tail_ms": 0,
                   "observed_ms": round(LONG_PLANNED * s, 3), "status": "ok", "in_window": True}] * LONG_PER_TRACE
        calls.append({"session": sess, "trace": tr, "class": "read", "planned_dur_ms": SHORT_PLANNED, "tail_ms": 0,
                      "observed_ms": SHORT_PLANNED + short_added, "status": "ok", "in_window": True})
    jlines(calls, d, "calls.jsonl")
    samples = []
    for t in (0.0, 120.0, 150.0, 180.0):
        x = {"t": t, "ts": T0 + t, "host_cpu_busy_pct": cpu, "core_occ_lo": occ[0], "core_occ_hi": occ[1],
             "psi_cpu_some_avg10": psi, "mem_available_kb": int(avail_gib * 1048576), "vm_mem": {}, "worker": {},
             # the worker slice's cumulative CPU (SPEC §9): n / ARM_CPU_PER cores
             "slice_cpu_usec": int(n / ARM_CPU_PER[arm] * t * 1e6)}
        if arm == HOST:  # e26-host's commands (e15-host.slice): n / 200 cores; the slice is recreated at t = 150
            x["host_slice_cpu_usec"] = HOST_SLICE_USEC(n, t)
        samples.append(x)
    jlines(samples, d, "samples.jsonl")
    if arm != HOST:  # threadcpu.sh's sample: 2 VMs, guest (fc_vcpu) 3 s and VMM 1 s each (guest share 0.75)
        vms = [{"pid": 100 + k, "start": 5, "threads": [
            {"tid": 1000 + k, "comm": "firecracker", "utime": 60, "stime": 40},
            {"tid": 2000 + k, "comm": "fc_vcpu 0", "utime": 250, "stime": 50}]} for k in range(2)]
        jlines([{"t": 150.0, "clk_tck": 100, "vms": vms, "sampler": {"self_s": 0.5, "children_s": 0.25}}], d,
               "threadcpu.jsonl")
    jlines([{"t0": int(T0) + t0, "secs": 60, "aperf_mperf": mhz / 2400.0, "llc_misses_per_s": llc,
             "mem_read_mib_s": dram} for t0 in (110, 130)], d, "perf.jsonl")
    holds = worst <= 1.25
    rules = {"no_failures": True, "no_refusals": True, "pace": True, "short_added": True, "tail_slowdown": holds}
    jdump({"holds": holds, "rig_error": None, "rule": {"worst_tail_p95": worst, "holds": holds, "rules": rules},
           "label": None if holds else {"label": label or "none", "evidence": {"host_cpu_mean": cpu}},
           "guard": {"ok": True, "lease_ends": {}, "budget_evictions_delta": 0}}, d, "e24-verdict.json")
    if shares is not None:
        a, b = cpuidle(shares)
        jdump(a, d, "cpuidle-start.json")
        jdump(b, d, "cpuidle-end.json")
    return d


# T's A rungs (default, tag ta, seeds 7-9): 192 ties; at 256 e24-sbx is 0.10 behind and fails, so its 320 is not run
TA = {"e24-resident": {160: 1.05, 192: 1.12, 256: 1.20, 320: 1.32},
      "e24-sbx": {160: 1.06, 192: 1.125, 256: 1.30},
      "e24-lease": {160: 1.05, 192: 1.12, 256: 1.21, 320: 1.35}}
TA_SPREAD = {"e24-resident": 0.01, "e24-sbx": 0.01, "e24-lease": 0.01}
# T's C rungs (lowduty, tag tc): every pair equivalent at 768 and 1024; 1024 fails, so 1280 is not run
TC = {a: {512: 1.15, 768: 1.22, 1024: 1.28} for a in ("e24-resident", "e24-sbx", "e24-lease")}
# H (default, tag h, e26-host): its N* (304) is above e24-sbx's (about 238)
H = {192: 1.05, 224: 1.08, 256: 1.12, 288: 1.20, 320: 1.30}
# D (midduty, tag d)
D = {"e24-resident": ({320: 1.10, 384: 1.20, 448: 1.30}, "cpu"),
     "e24-sbx": ({320: 1.15, 384: 1.27}, "none"),
     "e24-lease": ({320: 1.10, 384: 1.18, 448: 1.24}, None)}  # 448 is the top run: censored
# C′ (lowduty-pin2700, tag cp)
CP = {"e24-resident": ({1024: 1.10, 1280: 1.30}, "memory_host"),
      "e24-sbx": ({2048: 1.15, 2560: 1.22, 3072: 1.24}, None),
      "e24-lease": ({1536: 1.10, 1792: 1.30}, "none")}


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    for arm, by in TA.items():
        for n, s in by.items():
            for seed in (7, 8, 9):
                rung("default", arm, n, "ta", seed, s, TA_SPREAD[arm], label="cpu", cpu=n / 10.0,
                     occ=(n / 400.0, n / 350.0))
    for arm, by in TC.items():
        for n, s in by.items():
            for seed in (7, 8, 9):
                rung("lowduty", arm, n, "tc", seed, s + (0.004 if arm == "e24-sbx" else 0.0), label="cpu")
    for n, s in H.items():
        rung("default", "e26-host", n, "h", 1, s, label="none", cpu=n / 12.0)
    for seed in (2, 3):  # the range's bottom gets seeds 2 and 3 (SPEC §4.1)
        rung("default", "e26-host", 288, "h", seed, H[288], label="none", cpu=288 / 12.0)
    for arm, (by, lab) in D.items():
        for n, s in by.items():
            rung("midduty", arm, n, "d", 1, s, label=lab, avail_gib=150.0 - n / 10.0)
    for arm, (by, lab) in CP.items():
        for n, s in by.items():
            rung("lowduty-pin2700", arm, n, "cp", 1, s, label=lab, mhz=2690.0,
                 avail_gib=2.0 if lab == "memory_host" and s > 1.25 else 60.0)
    # X1: SMT off at 384, 448 (seeds 1-3), 512; SMT on (pinned, same week) at 448 (seeds 1-3) and 512
    for n, seeds, s, psi in ((384, (1,), 1.05, 0.0), (448, (1, 2, 3), 1.08, 0.1), (512, (1,), 1.20, 1.5)):
        for seed in seeds:
            rung("pin2700-smtoff", "e24-resident", n, "x1off", seed, s, psi=psi, mhz=2695.0, llc=2.0e6, dram=1100.0)
    for n, seeds, s in ((448, (1, 2, 3), 1.16), (512, (1,), 1.24)):
        for seed in seeds:
            rung("pin2700", "e24-resident", n, "x1on", seed, s, psi=0.01, mhz=2695.0, llc=2.1e6, dram=1150.0)
    # X2 (lowduty, N = 1024, seeds 1-2): deep passes its manipulation check, shallow does not (C6 still 30%)
    x2 = {"base": (1.27, 3300.0, 20.0, {"POLL": 0.05, "C1": 0.25, "C1E": 0.20, "C6": 0.50}),
          "deep": (1.20, 3400.0, 20.2, {"POLL": 0.005, "C1": 0.005, "C1E": 0.01, "C6": 0.98}),
          "shallow": (1.33, 3250.0, 20.0, {"POLL": 0.10, "C1": 0.30, "C1E": 0.30, "C6": 0.30})}
    for arm in ("e24-sbx", "e24-resident"):
        for setting, (s, mhz, short, shares) in x2.items():
            for seed in (1, 2):
                rung("lowduty", arm, 1024, "x2" + setting, seed, s, label="none", mhz=mhz, short_added=short,
                     shares=shares)
    # E24's cell A rungs, copied as E24's mini has them
    for name in ("N128", "N192", "N256"):
        shutil.copytree(os.path.join(E24_MINI, "runs", "default", "e24-resident", name),
                        os.path.join(OUT, "runs", "default", "e24-resident", name))
    # the anchor: an N = 1 calibration with every other core busy (300 ms higher long-call class medians)
    jdump({"global_median_ms": 0.0, "class_medians": {"build": 300.0, "test": 300.0, "read": 0.0}}, OUT, "runs",
          "anchor", "e24-resident", "N1", "baseline.json")
    # a mini M: what predictions-M.json holds, and cells the checker must never score (T, X2base, X1on)
    m = lambda rng, ns, lab: {"range": rng, "n_star": ns, "censored": None, "label": lab}  # noqa: E731
    jdump({"experiment": "E26", "model": "M", "sealed": True, "cells": {
        "D": {"resident-inf": m([384, 448], 400.0, "cpu"), "sbx": m([256, 320], 300.0, "cpu"),
              "lease": m([384, 448], 420.0, "cpu")},
        "Cp": {"resident-inf": m([1024, 1280], 1200.0, "memory_host"), "sbx": m([2560, 3072], 2900.0, "none"),
               "lease": {"range": [3072, 3072], "n_star": None, "censored": ">=3072", "label": None}},
        "H": {"host": m([160, 192], 180.0, "none")},
        "X1off": {"resident-inf": {"rungs": {"384": {"p95": 1.04}, "448": {"p95": 1.10}, "512": {"p95": 1.30}}}},
        "T": {"resident-inf": m([192, 256], 240.0, "cpu")},
        "X2base": {"sbx": {"rungs": {"1024": {"p95": 1.27}}}},
        "X1on": {"resident-inf": {"rungs": {"448": {"p95": 1.16}}}}}}, OUT, "predictions-M.json")
    # A live calibration's probe runs for make_thresholds.py (the 2026-12-31 rule): N1/baseline.json and per-class
    # probe dirs, some renamed by later calibrations. build: the unsuffixed dir reproduces the median (20 ms), its
    # .prev one does not; B = 9 ms, so the 50 ms floor binds. test: the .prev dir is the generation (7 ms), B = 36,
    # threshold 108. read: reproduces but has 10 calls (< 20). write: no dir reproduces 99 ms.
    cal = os.path.join(OUT, "e24-cal", "runs", "default", "e24-resident")
    devs = [-k for k in range(1, 10)] + [0, 0] + list(range(1, 10))  # median 0; |dev| nearest-rank p95 = 9

    def probe(name, cls, med, scale=1, ds=devs):
        rows = [{"class": cls, "planned_dur_ms": 2000, "tail_ms": 0, "observed_ms": 2000 + med + scale * d,
                 "status": "ok", "in_window": True} for d in ds]
        rows.append({"class": cls, "planned_dur_ms": 2000, "tail_ms": 0, "observed_ms": 9000.0, "status": "ok",
                     "in_window": False})  # outside the window: not counted
        jlines(rows, cal, name, "calls.jsonl")
    probe("N1-probe-build", "build", 20.0)
    probe("N1-probe-build.prev-20260101T000000Z", "build", 40.0)
    probe("N1-probe-test", "test", 8.0, scale=4)
    probe("N1-probe-test.prev-20260102T000000Z", "test", 7.0, scale=4)
    probe("N1-probe-read", "read", 5.0, ds=[-4, -3, -2, -1, 0, 0, 1, 2, 3, 4])
    probe("N1-probe-write", "write", 50.0)
    jdump({"class_counts": {"build": 20, "read": 10, "test": 20, "write": 20},
           "class_medians": {"build": 20.0, "read": 5.0, "test": 7.0, "write": 99.0}}, cal, "N1", "baseline.json")


if __name__ == "__main__":
    main()
