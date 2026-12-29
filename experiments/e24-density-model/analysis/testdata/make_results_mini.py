#!/usr/bin/env python3
"""Writes testdata/results-mini/, the synthetic rig output test_results.py reads (runs/, chain/, predictions.json).

  python3 make_results_mini.py      (rewrites results-mini/ beside this file)

Every value is made up: no hostnames, addresses or tokens. Rung dirs are E15's rig layout <runs>/<point>/<arm>/N<n>[-tag]/
with only the fields results.py reads; the chain's seeds.json files name them by their rig path (/srv/e15/runs/...), as
chainlib.py assemble writes them.
"""
import datetime
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "results-mini")
T0 = 1_800_000_000.0
MiB = 1 << 20
WARMUP, WINDOW = 100, 100
LADDER_AB = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]
LADDER_C = [512, 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072]

# (stage, point, arm, n, tag, holds, label, host cpu %, occ lo, occ hi, MemAvailable GiB, worst tail p95, distinct-trace
#  share, replayed duty, budget evictions, long-call slowdown)
RUNGS = [
    ("A", "default", "e24-resident", 128, "", True, None, 10.0, 0.20, 0.30, 350.0, 1.04, 0.95, 0.094, 0, 1.02),
    ("A", "default", "e24-resident", 192, "", True, None, 18.0, 0.36, 0.50, 345.0, 1.12, 0.93, 0.095, 0, 1.05),
    ("A", "default", "e24-resident", 256, "", False, "cpu", 30.0, 0.85, 0.95, 340.0, 1.31, 0.92, 0.095, 0, 1.12),
    ("A", "default", "e24-sbx", 128, "", True, None, 17.0, 0.34, 0.48, 355.0, 1.10, 0.95, 0.094, 0, 1.10),
    ("A", "default", "e24-sbx", 192, "", False, "cpu", 29.0, 0.82, 0.93, 352.0, 1.40, 0.93, 0.095, 0, 1.25),
    ("A", "default", "e24-lease", 896, "", True, None, 40.0, 0.70, 0.85, 300.0, 1.20, 0.80, 0.096, 3, 1.08),
    ("A", "default", "e24-lease", 1024, "", True, None, 45.0, 0.75, 0.90, 290.0, 1.22, 0.78, 0.096, 5, 1.09),
    ("B", "default", "e24-resident", 128, "b", True, None, 11.0, 0.21, 0.31, 160.0, 1.05, 0.95, 0.094, 0, 1.02),
    ("B", "default", "e24-resident", 192, "b", False, "cpu", 19.0, 0.81, 0.90, 150.0, 1.30, 0.93, 0.095, 0, 1.06),
    ("C", "lowduty", "e24-resident", 512, "", True, None, 8.0, 0.15, 0.22, 60.0, 1.03, 0.60, 0.015, 0, 1.01),
    ("C", "lowduty", "e24-resident", 768, "", False, "memory_host", 11.0, 0.20, 0.30, 3.0, 1.10, 0.45, 0.015, 0, 1.02),
    ("C", "lowduty", "e24-sbx", 2560, "", True, None, 30.0, 0.60, 0.75, 120.0, 1.15, 0.18, 0.015, 0, 1.05),
    ("C", "lowduty", "e24-sbx", 3072, "", True, None, 36.0, 0.70, 0.84, 110.0, 1.18, 0.15, 0.015, 0, 1.06),
    ("C", "lowduty", "e24-lease", 1024, "", True, None, 12.0, 0.25, 0.35, 80.0, 1.08, 0.40, 0.015, 2, 1.03),
    ("C", "lowduty", "e24-lease", 1280, "", False, "cpu", 25.0, 0.81, 0.90, 40.0, 1.27, 0.33, 0.015, 7, 1.08),
    # cell A′ (the clock pinned at 2.7 GHz): its own point pin2700 (the library re-measured at the pin), tag prefix p
    ("Ap", "pin2700", "e24-resident", 256, "p", True, None, 33.0, 0.66, 0.80, 338.0, 1.08, 0.92, 0.095, 0, 1.03),
    ("Ap", "pin2700", "e24-resident", 320, "p", True, None, 41.0, 0.82, 0.92, 334.0, 1.18, 0.91, 0.095, 0, 1.06),
    ("Ap", "pin2700", "e24-resident", 384, "p", False, "cpu", 49.0, 0.97, 0.99, 330.0, 1.34, 0.90, 0.095, 0, 1.15),
    ("Ap", "pin2700", "e24-sbx", 128, "p", True, None, 18.0, 0.36, 0.50, 354.0, 1.09, 0.95, 0.094, 0, 1.09),
    ("Ap", "pin2700", "e24-sbx", 192, "p", True, None, 26.0, 0.52, 0.66, 351.0, 1.21, 0.93, 0.095, 0, 1.18),
    ("Ap", "pin2700", "e24-sbx", 256, "p", False, "none", 31.0, 0.62, 0.75, 348.0, 1.29, 0.92, 0.095, 0, 1.26),
    ("Ap", "pin2700", "e24-lease", 256, "p", True, None, 34.0, 0.68, 0.82, 320.0, 1.10, 0.92, 0.095, 1, 1.04),
    ("Ap", "pin2700", "e24-lease", 320, "p", False, "cpu", 47.0, 0.95, 0.99, 312.0, 1.30, 0.91, 0.095, 2, 1.12),
]
START = {("A", "e24-resident"): 128, ("A", "e24-sbx"): 128, ("A", "e24-lease"): 896, ("B", "e24-resident"): 128,
         ("C", "e24-resident"): 512, ("C", "e24-sbx"): 2560, ("C", "e24-lease"): 1024,
         ("Ap", "e24-resident"): 256, ("Ap", "e24-sbx"): 128, ("Ap", "e24-lease"): 256}


def stamp(t):
    return datetime.datetime.fromtimestamp(T0 + t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jdump(obj, *parts):
    p = os.path.join(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")


def jlines(rows, *parts):
    p = os.path.join(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.writelines(json.dumps(r, sort_keys=True) + "\n" for r in rows)


def log(lines, *parts):
    with open(os.path.join(*parts), "w") as f:
        f.write("microvm-worker: attached, serving execs\n")
        f.writelines("%s vmpool: %s\n" % (stamp(t), msg) for t, msg in lines)


def restore(t, vm):
    return (t, "restore phases id=%s prep_us=1 wsimg_us=1 spawn_us=1" % vm)


def lease_start(t, vm, key):
    return (t, 'lease start workspace_key="%s" vm=%s mode=lease' % (key, vm))


def exec_line(t, vm, key, start_t):
    return (t, 'exec req=1 workspace_key="%s" kind=command vm=%s cold="" exit=0 err=<nil> start_ms=%d dur_ms=1000.0'
            % (key, vm, int((T0 + start_t) * 1000)))


def samples(cpu, lo, hi, avail_gib, vm_mem, ends, evictions, in_flight=None):
    """in_flight: the worker's /stats inFlight (e24-sbx's in-Exec count, SPEC §11), written only when given."""
    rows = []
    for i, t in enumerate((50.0, 100.0, 150.0, 200.0, 260.0)):
        worker = {"leaseEnds": {"reset": ends * i // 4}, "budgetEvictions": evictions * i // 4}
        if in_flight is not None:
            worker["inFlight"] = in_flight
        rows.append({"t": t, "ts": T0 + t, "host_cpu_busy_pct": cpu, "core_occ_lo": lo, "core_occ_hi": hi,
                     "psi_cpu_some_avg10": 0.1, "mem_available_kb": int(avail_gib * 1048576),
                     "vm_mem": vm_mem, "worker": worker})
    return rows


def calls(slow, planned=40000):
    out = []
    for i in range(3):
        out.append({"session": "s%d" % i, "trace": "t%d" % i, "class": "build", "planned_dur_ms": planned,
                    "tail_ms": 0, "observed_ms": planned * slow, "status": "ok", "in_window": True})
    out.append({"session": "s0", "trace": "t0", "class": "read", "planned_dur_ms": 2000, "tail_ms": 0,
                "observed_ms": 2000 * slow, "status": "ok", "in_window": True})
    return out


def rung(point, arm, n, tag, holds, lab, cpu, lo, hi, avail, tail, dts, duty, evictions, slow):
    name = "N%d%s" % (n, "-" + tag if tag else "")
    d = os.path.join(OUT, "runs", point, arm, name)
    os.makedirs(d, exist_ok=True)
    jdump({"n": n, "arm": arm, "point": point, "warmup_s": WARMUP, "window_s": WINDOW, "floor_mb": 1536,
           "baseline_path": "/srv/e15/runs/%s/%s/N1/baseline.json" % (point, arm)}, d, "params.json")
    # rung.sh's copy of the N = 1 baseline the rung was judged on (E24=1), which rule.py's slowdown reads (the
    # robustness reading, SPEC §11): no added latency at N = 1, so a call's slowdown is observed ÷ planned
    jdump({"global_median_ms": 0.0, "class_medians": {}}, d, "baseline.json")
    jdump({"n": n, "replayed_duty": {"median": duty, "mean": duty, "sessions": n}, "distinct_trace_share": dts,
           "refusals_by_reason": {}}, d, "record.json")
    ends = 0 if arm == "e24-sbx" else n // 8
    vm_mem = {"pool-0": 150 * MiB, "pool-1": 150 * MiB, "pool-2": 40 * MiB}  # two session VMs, one standby
    jlines(samples(cpu, lo, hi, avail, vm_mem, ends, evictions, 2 if arm == "e24-sbx" else None), d,
           "samples.jsonl")
    jlines(calls(slow), d, "calls.jsonl")
    ev = [restore(-30, "vm-1"), restore(-30, "vm-2"), restore(-30, "vm-3")]
    if arm == "e24-sbx":
        ev += [exec_line(-20, "vm-1", "k1", -25), exec_line(-20, "vm-2", "k2", -25)]
    else:
        ev += [lease_start(-25, "vm-1", "k1"), lease_start(-25, "vm-2", "k2")]
    log(ev, d, "worker.log")
    # rule.py's per-rule results: conditions 1-3 and 5 pass (the robustness reading reads them), condition 4 by tail
    rule = {"worst_tail_p95": tail, "holds": holds,
            "e15_condition4": {"p95_excess_ms": 300.0 + 100 * tail, "limit_ms": 379.0, "pass": tail < 1.1},
            "rules": {"no_failures": True, "no_refusals": True, "pace": True, "tail_slowdown": tail <= 1.25,
                      "short_added": True}}
    verdict = {"holds": holds, "rule": rule, "rig_error": None,
               "label": None if holds else {"label": lab, "evidence": {"host_cpu_mean": cpu}},
               "guard": {"ok": True, "lease_ends": {"reset": ends}, "budget_evictions_delta": evictions,
                         "resets_failed": 0}}
    jdump(verdict, d, "e24-verdict.json")
    return "/srv/e15/runs/%s/%s/%s" % (point, arm, name)


def mem_rung():
    """runs/default/e24-resident/N2-mem: two session VMs of 100 MiB and one standby of 50 MiB at N = 2. vm-1's lease
    ends before the window, so its cgroup (pool-0) is retired, not reused: vm-3 gets pool-2 and vm-4 pool-3. A LIFO
    replay would put vm-3 on pool-0 and the standby vm-4 on pool-2."""
    d = os.path.join(OUT, "runs", "default", "e24-resident", "N2-mem")
    os.makedirs(d, exist_ok=True)
    jdump({"n": 2, "arm": "e24-resident", "point": "default", "warmup_s": WARMUP, "window_s": WINDOW}, d,
          "params.json")
    vm_mem = {"pool-1": 100 * MiB, "pool-2": 100 * MiB, "pool-3": 50 * MiB}
    rows = [{"t": t, "ts": T0 + t, "vm_mem": vm_mem} for t in (100.0, 150.0, 200.0)]
    rows.append({"t": 50.0, "ts": T0 + 50.0, "vm_mem": {"pool-1": 900 * MiB}})  # warm-up: not counted
    jlines(rows, d, "samples.jsonl")
    log([restore(-40, "vm-1"), restore(-40, "vm-2"), lease_start(-39, "vm-1", "k1"), lease_start(-39, "vm-2", "k2"),
         (-35, "destroy phases id=vm-1 kill_us=1"), restore(-30, "vm-3"), restore(-30, "vm-4"),
         lease_start(-29, "vm-3", "k3")], d, "worker.log")


def swap_rung(arm):
    """runs/lowduty/<arm>/N1-swap: two restores in the same second logged in swapped order (E17B-R53). The allocator
    gave vm-2 the freed pool-0 and vm-3 a new pool-1, but vm-3's restore line comes first. vm-3 serves one Exec and is
    destroyed at +130 s; the standby vm-2 lives on, so after +130 s pool-0 is sampled with, per the unswapped replay,
    no live VM. Window [100, 125]: the session VM (vm-3) holds 100 MiB, the standby (vm-2) 50 MiB. Written for
    e24-lease, whose E17 replay reorders the two, and for e24-sbx, whose E16 replay does not (F3): there the two samples
    after +130 s stay unattributed and the mapping is not valid."""
    d = os.path.join(OUT, "runs", "lowduty", arm, "N1-swap")
    os.makedirs(d, exist_ok=True)
    jdump({"n": 1, "arm": arm, "point": "lowduty", "warmup_s": 100, "window_s": 25}, d, "params.json")
    both = {"pool-0": 50 * MiB, "pool-1": 100 * MiB}
    jlines([{"t": 100.0, "ts": T0 + 100, "vm_mem": both}, {"t": 120.0, "ts": T0 + 120, "vm_mem": both},
            {"t": 150.0, "ts": T0 + 150, "vm_mem": {"pool-0": 50 * MiB}},
            {"t": 200.0, "ts": T0 + 200, "vm_mem": {"pool-0": 50 * MiB}}], d, "samples.jsonl")
    log([restore(-40, "vm-1"), (-38, "destroy phases id=vm-1 kill_us=1"), restore(-30, "vm-3"), restore(-30, "vm-2"),
         exec_line(130, "vm-3", "k3", 90), (130, "destroy phases id=vm-3 kill_us=1")], d, "worker.log")


FREQ_PROBES = {"build": 20000, "test": 30000}  # the turbo-off calibration's class probes: class, long call planned ms
FREQ_JUDGED = ".prev-20261225T093420Z"  # the rename of the probes the noturbo rungs were judged against
FREQ_BASE_KHZ = 2400000


def freq_probes():
    """The turbo-off N = 1 class probes, as later calibrations leave them: the ones the noturbo rungs' baseline was
    built from, renamed N1-probe-<class>.prev-20261225T093420Z (rung.sh moved them aside), between an older and a newer
    renamed calibration and under a live one with the plain name, none of which matches the baseline. Each probe: 4
    calls planned 1 s with no added latency (the class median, 0 ms, as the baseline has it) and one long call at 1.5 x
    (N = 1 median 1.5 over the two long calls); the others' long call at 1.0 x, 1.2 x and 1.3 x."""
    def probe(cls, name, short_obs, slow):
        d = os.path.join(OUT, "runs", "default", "e24-resident", name)
        p = FREQ_PROBES[cls]
        jlines([{"class": cls, "planned_dur_ms": 1000, "tail_ms": 0, "observed_ms": short_obs, "status": "ok",
                 "in_window": True} for _ in range(4)] +
               [{"class": cls, "planned_dur_ms": p, "tail_ms": 0, "observed_ms": p * slow, "status": "ok",
                 "in_window": True}], d, "calls.jsonl")
    for cls in FREQ_PROBES:
        base = "N1-probe-" + cls
        probe(cls, base + FREQ_JUDGED, 1000, 1.5)
        probe(cls, base + ".prev-20261220T172204Z", 1000 - 20, 1.3)  # an older calibration: median -20 ms
        probe(cls, base + ".prev-20261226T080000Z", 1000 + 30, 1.2)  # a newer one, moved aside too: +30 ms
        probe(cls, base, 1000 + 50, 1.0)  # the live calibration, turbo on: +50 ms


def freq_rung(n, slow):
    d = os.path.join(OUT, "runs", "default", "e24-resident", "N%d-noturbo" % n)
    os.makedirs(d, exist_ok=True)
    # baseline_path is the rig's live N = 1 path, as rung.sh records it: absent off the rig (and overwritten there by
    # later calibrations). The rung dir's baseline.json is rung.sh's copy of the one it was judged on (E24=1); its
    # probe_runs name the class probes by their rig path, which later calibrations reused (freq_probes).
    jdump({"n": n, "arm": "e24-resident", "point": "default", "warmup_s": WARMUP, "window_s": WINDOW,
           "baseline_path": "/srv/e15/runs/default/e24-resident/N1/baseline.json"}, d, "params.json")
    jdump({"global_median_ms": 0.0, "class_medians": {"build": 0.0, "test": 0.0, "wait": 0.0},
           "probe_runs": [{"dir": "/srv/e15/runs/default/e24-resident/N1-probe-%s" % c, "ok": 5, "calls": 5}
                          for c in FREQ_PROBES]}, d, "baseline.json")
    # the busy clock: the window is [T0 + 100, T0 + 200] (origin T0); the rows at 100 and 140 are inside, the one at
    # 40 (warm-up) and the one ending past 200 are not
    jlines([{"t": 50.0, "ts": T0 + 50}], d, "samples.jsonl")
    jlines([{"t0": int(T0) + t0, "secs": 60, "aperf_mperf": am}
            for t0, am in ((40, 0.5), (100, 0.99), (140, 1.0), (160, 0.5))], d, "perf.jsonl")
    rows = [{"class": c, "planned_dur_ms": p, "tail_ms": 0, "observed_ms": p * s, "status": "ok", "in_window": True}
            for c, p, s in (("build", 20000, slow), ("test", 30000, slow), ("vcs", 15000, slow),
                            ("wait", 20000, 2.0),  # no CPU: not counted
                            ("build", 5000, 2.0),  # under 10 s: not counted
                            ("build", 90000, 2.0))]  # over 60 s: not counted
    jlines(rows, d, "calls.jsonl")


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    by = {}
    for stage, point, arm, n, tag, holds, lab, *rest in RUNGS:
        p = rung(point, arm, n, tag, holds, lab, *rest)
        by.setdefault((stage, point, arm), []).append({"n": n, "holds": holds, "label": lab, "dir": p})
    for (stage, point, arm), rows in by.items():
        lad = LADDER_C if stage == "C" else LADDER_AB
        fail = [r for r in rows if not r["holds"]]
        hold = [r["n"] for r in rows if r["holds"]]
        stop = fail[0]["n"] if fail else None
        jdump({"stage": stage, "point": point, "arm": arm, "ladder": lad, "start_n": START[(stage, arm)],
               "sealed_start_n": START[(stage, arm)], "stepped_down": False,
               "n_max": max(hold) if hold else None, "stopped_at": stop,
               "stopped_by": "fail" if fail else "top_of_ladder", "censored": not fail, "below_ladder": not hold,
               "label": fail[0]["label"] if fail else None,
               "rungs": [{"n": r["n"], "holds": r["holds"], "label": r["label"],
                          "seeds": [{"seed": 1, "holds": r["holds"], "label": r["label"], "dir": r["dir"],
                                     "grace_rerun": False, "first_dir": None}]} for r in rows]},
              OUT, "chain", "%s-%s-seeds.json" % (stage, arm))
    mem_rung()
    swap_rung("e24-sbx")
    swap_rung("e24-lease")
    freq_rung(160, 1.005)
    freq_rung(256, 1.05)
    freq_probes()
    # A′'s clock check record (rig/infolib.py clock), where the report reads cpu0's base_frequency
    jdump({"base_khz": FREQ_BASE_KHZ, "clock_mhz": 2699.0, "pin_mhz": 2700.0}, OUT, "chain", "Ap-e24-resident",
          "N256-s1.clock.json")
    rng = lambda lo, hi, lab: {"range": [lo, hi], "label": lab}  # noqa: E731
    jdump({"sealed": True, "capped_sealed": True, "ap_sealed": True,
           "cells": {"A": {"e24-resident": rng(256, 320, "cpu"), "e24-sbx": rng(128, 192, "cpu"),
                           "e24-lease": rng(896, 1024, "cpu")},
                     "B": {"e24-resident": rng(128, 192, "cpu")},
                     "C": {"e24-resident": rng(512, 768, "memory_host"), "e24-sbx": rng(2048, 2560, "cpu"),
                           "e24-lease": rng(1024, 1280, "cpu")},
                     "Ap": {"e24-resident": rng(320, 384, "cpu"), "e24-sbx": rng(256, 320, "none"),
                            "e24-lease": rng(384, 448, "cpu")}},
           "freq": {"n160_max": 1.01, "n256_max": 1.03},
           "claims": {"c_resident_memory": True, "c_others_plus2": True, "b_within_one_of_a": True,
                      "a_resident_lease_cpu": True},
           "model": {"cells": {"A": {"e24-resident": rng(128, 192, "cpu"), "e24-sbx": rng(448, 512, "cpu"),
                                     "e24-lease": rng(1024, 1024, "cpu")},
                               "C": {"e24-resident": rng(1024, 1280, "memory_host"),
                                     "e24-sbx": rng(3072, 3072, "cpu"), "e24-lease": rng(1280, 1536, "cpu")}},
                     "crossover_duty": 0.0369}}, OUT, "predictions.json")


if __name__ == "__main__":
    main()
