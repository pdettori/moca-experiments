#!/usr/bin/env python3
"""E21 verdict on the sealed criteria, controls and predictions (predictions.json; SPEC §7, §8).

    python3 -I verdict.py --p1 PHASE1_DIR --p2 METRICS_DIR --e20-rung3 E20_METRICS_3.json [--json OUT.json]

PHASE1_DIR is the Phase 1 tree (baked/o-<order>/<mode>/<class>/readings.json); its cells are read with E20's
phase1_summary.cell_stats (warm-up session dropped, nearest-rank p95). METRICS_DIR holds metrics.py's metrics-<k>.json
for rungs 1 ship-300 o-def, 2 ship-300 o4, 3 ship-300 o0, 4 sbx o-def, 5 sbx o0. E20_METRICS_3 is E20's committed
results/phase2/metrics-3.json (the repeatability control). Missing input is 'no data', never a pass.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for c in (os.path.join(HERE, "..", "..", "e20-pmem-dax-rootfs", "analysis"), os.path.join(HERE, "..", "..", "e20", "analysis")):
    if os.path.isdir(c):
        sys.path.insert(0, c)
        break
import phase1_summary as p1s  # noqa: E402

FLOOR_MS = 2.0


def get(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def lat_ok(a, b):
    """a = o0's p95, b = o-def's p95: ok when a / b <= 1.05 or a - b <= 2 ms (SPEC §7 criterion 2)."""
    if a is None or b is None or b == 0:
        return None
    return a / b <= 1.05 or (a - b) <= FLOOR_MS


def n1_checks(p1dir):
    cells = p1s.load(p1dir) if p1dir and os.path.isdir(p1dir) else {}
    out = []
    for (fx, order, mode, cls), st in sorted(cells.items()):
        if order != "o-0":
            continue
        base = cells.get((fx, "o-def", mode, cls))
        if not base:
            continue
        for k in ("first_ms", "second_ms"):
            a, b = st[k]["p95"], base[k]["p95"]
            out.append({"mode": mode, "class": cls, "call": k[:-3], "o0": a, "def": b, "ok": lat_ok(a, b)})
    fails = sum(c["n"] - c["ok"] for c in cells.values())
    return out, fails, cells


def n128_checks(a, b, mode):
    out = []
    for cls, la in sorted((get(a, "latency") or {}).items()):
        for call in ("first", "second"):
            x, y = get(la, call, "p95"), get(b, "latency", cls, call, "p95")
            if x is not None and y:
                out.append({"mode": mode, "class": cls, "call": call, "o0": x, "def": y, "ok": lat_ok(x, y)})
    return out


def restore_ok(a, b):
    x, y = get(a, "restore_ms", "p95"), get(b, "restore_ms", "p95")
    return None if x is None or y is None else (x - y) <= max(0.05 * y, 5.0)


def judge(p1dir, rungs, e20r3):
    r = rungs.get
    v = {}
    xcs = {k: get(r(k), "crosscheck", "ratio") for k in (1, 2, 3)}
    xc_ok = None if any(x is None for x in xcs.values()) else all(0.90 <= x <= 1.10 for x in xcs.values())
    v["control_crosscheck"] = {"ratios": xcs, "ok": xc_ok}
    h = {k: get(r(k), "readings", "plus45", "host_per_vm_mib", "mean") for k in (1, 2, 3)}
    s45 = None if not h[1] or h[3] is None else 1 - h[3] / h[1]
    s15 = None
    h15 = {k: get(r(k), "readings", "plus15", "host_per_vm_mib", "mean") for k in (1, 3)}
    if h15[1] and h15[3] is not None:
        s15 = 1 - h15[3] / h15[1]
    v["criterion1"] = {"saving_plus45": s45, "saving_plus15_reported": s15, "host_per_vm_plus45": h,
                       "ok": None if xc_ok is not True or s45 is None else s45 >= 0.15}
    n1, fails1, cells = n1_checks(p1dir)
    n128 = n128_checks(r(3), r(1), "lease") + n128_checks(r(5), r(4), "sbx")
    rs = {"lease": restore_ok(r(3), r(1)), "sbx": restore_ok(r(5), r(4))}
    parts = [all(x["ok"] for x in n1) if n1 else None, all(x["ok"] for x in n128) if n128 else None, rs["lease"], rs["sbx"]]
    v["criterion2"] = {"n1_fails": [x for x in n1 if not x["ok"]], "n128_fails": [x for x in n128 if not x["ok"]],
                       "restore_ok": rs, "ok": None if None in parts else all(parts), "n1_checks": len(n1), "n128_checks": len(n128)}
    c1, c3 = get(r(1), "vmm_cpu", "per_vm_hour"), get(r(3), "vmm_cpu", "per_vm_hour")
    b1, b3 = get(r(1), "host_cpu_busy_pct_mean"), get(r(3), "host_cpu_busy_pct_mean")
    cpu_ratio = None if not c1 or c3 is None else c3 / c1
    busy_delta = None if b1 is None or b3 is None else b3 - b1
    v["criterion3"] = {"vmm_cpu_ratio": cpu_ratio, "host_busy_delta_points": busy_delta,
                       "ok": None if cpu_ratio is None or busy_delta is None else (cpu_ratio <= 1.10 and busy_delta <= 2.0)}
    fails = None
    if len(rungs) == 5 and cells:
        fails = fails1 + sum(x["calls_in_window"] - x["ok_in_window"] for x in rungs.values())
    v["criterion4"] = {"failures": fails, "ok": None if fails is None else fails == 0}
    e20 = get(e20r3, "readings", "plus45", "host_per_vm_mib", "mean")
    rep = None if not e20 or h[1] is None else abs(h[1] / e20 - 1)
    v["control_repeatability"] = {"rung1": h[1], "e20_rung3": e20, "difference": rep, "ok": None if rep is None else rep <= 0.10}
    share = None if s45 is None or h[2] is None or not h[1] or h[1] == h[3] else (h[1] - h[2]) / (h[1] - h[3])
    thp = [get(r(k), "thp_splits") for k in range(1, 6)]
    P = {1: True,
         2: None if s45 is None else 0.35 <= s45 <= 0.65,
         3: None if share is None else share >= 0.75,
         4: v["criterion2"]["ok"],
         5: None if cpu_ratio is None or busy_delta is None else (cpu_ratio <= 1.05 and busy_delta <= 1.0),
         6: None if any(x is None for x in thp) else all(x == 0 for x in thp),
         7: v["control_repeatability"]["ok"],
         8: v["criterion4"]["ok"]}
    v["predictions"] = {k: {"held": x} for k, x in P.items()}
    v["numbers"] = {"o4_share_of_o0_saving": share, "thp_splits": thp,
                    "vmm_cpu_per_vm_hour": {1: c1, 3: c3}, "host_busy_mean": {1: b1, 3: b3}}
    return v


def word(x):
    return "no data" if x is None else ("holds" if x else "fails")


def markdown(v):
    f = lambda x, d=3: "-" if x is None else ("%%.%df" % d) % x  # noqa: E731
    c1, c2, c3 = v["criterion1"], v["criterion2"], v["criterion3"]
    L = ["| check | value | verdict |", "|---|---|---|",
         "| cross-check (rungs 1-3) | %s | %s |" % (", ".join(f(x) for x in v["control_crosscheck"]["ratios"].values()), word(v["control_crosscheck"]["ok"])),
         "| criterion 1 (+45 s saving >= 0.15) | %s (+15 s %s) | %s |" % (f(c1["saving_plus45"]), f(c1["saving_plus15_reported"]), word(c1["ok"])),
         "| criterion 2 (latency, restore) | %d + %d checks, %d fails | %s |" % (c2["n1_checks"], c2["n128_checks"], len(c2["n1_fails"]) + len(c2["n128_fails"]), word(c2["ok"])),
         "| criterion 3 (VMM CPU <= 1.10, host busy <= +2) | %s, %s points | %s |" % (f(c3["vmm_cpu_ratio"]), f(c3["host_busy_delta_points"], 2), word(c3["ok"])),
         "| criterion 4 (failures) | %s | %s |" % (v["criterion4"]["failures"], word(v["criterion4"]["ok"])),
         "| control repeatability (rung 1 vs E20 rung 3) | %s | %s |" % (f(v["control_repeatability"]["difference"]), word(v["control_repeatability"]["ok"])),
         "", "| prediction | verdict |", "|---|---|"]
    L += ["| %s | %s |" % (k, word(p["held"])) for k, p in sorted(v["predictions"].items())]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--p1", required=True)
    ap.add_argument("--p2", required=True)
    ap.add_argument("--e20-rung3", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    rungs = {}
    for k in range(1, 6):
        p = os.path.join(a.p2, "metrics-%d.json" % k)
        if os.path.exists(p):
            rungs[k] = json.load(open(p))
    v = judge(a.p1, rungs, json.load(open(a.e20_rung3)))
    sys.stdout.write(markdown(v))
    if a.json:
        json.dump(v, open(a.json, "w"), indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
