#!/usr/bin/env python3
"""E20 verdict on the sealed criteria and predictions (predictions.json; SPEC §8).

    python3 -I verdict.py --p1 phase1.json --p2 METRICS_DIR [--json OUT.json]

--p1 is phase1_summary.py --json's output. METRICS_DIR holds phase2.py's metrics-<k>.json for the six rungs:
1 sbx blk, 2 sbx pmem-dax-pin, 3 ship-300 blk, 4 ship-300 pmem-dax-pin, 5 ship-300-nd pmem-dax-pin, 6 ship-300 pmem-dax.
A check with missing input is 'no data', never a pass. Markdown to stdout.
"""
import argparse
import json
import os
import statistics
import sys


def load_rungs(d):
    out = {}
    for k in range(1, 7):
        p = os.path.join(d, "metrics-%d.json" % k)
        if os.path.exists(p):
            out[k] = json.load(open(p))
    return out


def get(d, *path):
    for k in path:
        if d is None:
            return None
        d = d.get(k) if isinstance(d, dict) else None
    return d


def saving(r, base, reading):
    a = get(r, "readings", reading, "host_per_vm_mib", "mean")
    b = get(base, "readings", reading, "host_per_vm_mib", "mean")
    return None if a is None or not b else 1 - a / b


def within(x, lo, hi):
    return None if x is None else lo <= x <= hi


def crosscheck_ok(*rs):
    vals = [get(r, "crosscheck", "ratio") for r in rs]
    return None if any(v is None for v in vals) else all(0.90 <= v <= 1.10 for v in vals)


def p95_ratios(a, b):
    """[(class, call, a/b p95)] for classes both rungs have."""
    out = []
    for cls, la in sorted((get(a, "latency") or {}).items()):
        lb = get(b, "latency", cls)
        for call in ("first", "second"):
            x, y = get(la, call, "p95"), get(lb, call, "p95")
            if x is not None and y:
                out.append((cls, call, x / y))
    return out


def restore_ok(a, b):
    x, y = get(a, "restore_ms", "p95"), get(b, "restore_ms", "p95")
    return None if x is None or y is None else (x - y) <= max(0.05 * y, 5.0)


def failures(p1, rungs):
    n = 0
    for c in (get(p1, "cells") or {}).values():
        n += c["n"] - c["ok"]
    for r in rungs.values():
        n += r["calls_in_window"] - r["ok_in_window"]
    return n


def judge(p1, rungs):
    r = rungs.get
    v = {}
    xc = crosscheck_ok(r(3), r(4))
    s15, s45 = saving(r(4), r(3), "plus15"), saving(r(4), r(3), "plus45")
    v["crosscheck"] = {"rung3": get(r(3), "crosscheck", "ratio"), "rung4": get(r(4), "crosscheck", "ratio"), "ok": xc}
    v["criterion1"] = {"saving": s15, "ok": None if xc is not True or s15 is None else s15 >= 0.25,
                       "note": None if xc is not False else "no verdict: the cross-check failed"}
    v["criterion1b"] = {"saving": s45, "ok": None if xc is not True or s45 is None else s45 >= 0.15,
                        "note": None if xc is not False else "no verdict: the cross-check failed"}
    n1 = get(p1, "checks", "criterion2_n1") or []
    n128 = [("sbx",) + t for t in p95_ratios(r(2), r(1))] + [("lease",) + t for t in p95_ratios(r(4), r(3))]
    rs_sbx, rs_lease = restore_ok(r(2), r(1)), restore_ok(r(4), r(3))
    lat_ok = (all(x["ok"] for x in n1) if n1 else None)
    lat128_ok = (all(t[3] <= 1.05 for t in n128) if n128 else None)
    c2 = None if None in (lat_ok, lat128_ok, rs_sbx, rs_lease) else (lat_ok and lat128_ok and rs_sbx and rs_lease)
    v["criterion2"] = {"n1_ok": lat_ok, "n128_ok": lat128_ok, "n128_worst": max(n128, key=lambda t: t[3]) if n128 else None,
                       "restore_sbx_ok": rs_sbx, "restore_lease_ok": rs_lease, "ok": c2,
                       "n1_fails": [x for x in n1 if not x["ok"]], "n128_fails": [t for t in n128 if t[3] > 1.05]}
    nf = failures(p1, rungs) if p1 and len(rungs) == 6 else None
    v["criterion3"] = {"failures": nf, "ok": None if nf is None else nf == 0}
    ctl = get(p1, "checks", "control_nodax") or []
    v["control_nodax"] = {"ok": (all(x["ok"] for x in ctl) if ctl else None), "misses": [x for x in ctl if not x["ok"]]}
    ht4, ht6 = get(r(4), "host_total_mib"), get(r(6), "host_total_mib")
    v["control_pin"] = {"rung4_mib": ht4, "rung6_mib": ht6,
                        "ok": None if ht4 is None or not ht6 else abs(ht4 / ht6 - 1) <= 0.05}
    # predictions
    P = {}
    P[1] = within(s15, 0.25, 0.45)
    P[2] = within(s45, 0.15, 0.40)
    P[3] = c2
    def gain(cls):
        a, b = get(r(2), "latency", cls, "all", "median"), get(r(1), "latency", cls, "all", "median")
        return None if a is None or not b else 1 - a / b
    gi, gg = gain("py_import"), gain("py_grep")
    P[4] = None if gi is None or gg is None else (0.10 <= gi <= 0.30 and 0.25 <= gg <= 0.45)
    P[5] = None if rs_sbx is None or rs_lease is None else (rs_sbx and rs_lease)
    P[6] = get(p1, "checks", "prediction6", "ok")
    m4, m5 = get(r(4), "readings", "plus45", "host_per_vm_mib", "mean"), get(r(5), "readings", "plus45", "host_per_vm_mib", "mean")
    def pif(x):
        v_ = [get(c, "post_idle_first", "median") for c in (get(x, "latency") or {}).values()]
        v_ = [y for y in v_ if y is not None]
        return statistics.median(v_) if v_ else None
    q4, q5 = pif(r(4)), pif(r(5))
    P[7] = None if None in (m4, m5, q4, q5) else (abs(m5 / m4 - 1) <= 0.10 and q5 <= 1.05 * q4)
    sk = get(r(6), "readings", "plus15", "skew_over_100mib")
    h6, h4 = get(r(6), "readings", "plus15", "host_per_vm_mib", "mean"), get(r(4), "readings", "plus15", "host_per_vm_mib", "mean")
    P[8] = None if sk is None or h6 is None or not h4 else (sk > 0 and abs(h6 / h4 - 1) <= 0.05)
    P[9] = v["criterion3"]["ok"]
    P[10] = v["control_nodax"]["ok"]
    v["predictions"] = {k: {"held": x} for k, x in P.items()}
    v["numbers"] = {"gain_py_import_sbx": gi, "gain_py_grep_sbx": gg, "plus45_rung4": m4, "plus45_rung5": m5,
                    "post_idle_first_rung4": q4, "post_idle_first_rung5": q5, "skew_rung6": sk,
                    "host_per_vm_rung6": h6, "host_per_vm_rung4": h4}
    return v


def word(x):
    return "no data" if x is None else ("holds" if x else "fails")


def markdown(v):
    f = lambda x, d=3: "-" if x is None else ("%%.%df" % d) % x  # noqa: E731
    L = ["| check | value | verdict |", "|---|---|---|",
         "| cross-check (rungs 3, 4) | %s, %s | %s |" % (f(v["crosscheck"]["rung3"]), f(v["crosscheck"]["rung4"]), word(v["crosscheck"]["ok"])),
         "| criterion 1 (+15 s saving >= 0.25) | %s | %s |" % (f(v["criterion1"]["saving"]), word(v["criterion1"]["ok"])),
         "| criterion 1b (+45 s saving >= 0.15) | %s | %s |" % (f(v["criterion1b"]["saving"]), word(v["criterion1b"]["ok"])),
         "| criterion 2 (latency, restore) | worst N=128 %s | %s |" % (v["criterion2"]["n128_worst"], word(v["criterion2"]["ok"])),
         "| criterion 3 (failures) | %s | %s |" % (v["criterion3"]["failures"], word(v["criterion3"]["ok"])),
         "| control_nodax | %d misses | %s |" % (len(v["control_nodax"]["misses"]), word(v["control_nodax"]["ok"])),
         "| control_pin (rungs 4, 6 host totals) | %s, %s MiB | %s |" % (f(v["control_pin"]["rung4_mib"], 0), f(v["control_pin"]["rung6_mib"], 0), word(v["control_pin"]["ok"])),
         "", "| prediction | verdict |", "|---|---|"]
    L += ["| %s | %s |" % (k, word(p["held"])) for k, p in sorted(v["predictions"].items())]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--p1", required=True)
    ap.add_argument("--p2", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    v = judge(json.load(open(a.p1)), load_rungs(a.p2))
    sys.stdout.write(markdown(v))
    if a.json:
        json.dump(v, open(a.json, "w"), indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
