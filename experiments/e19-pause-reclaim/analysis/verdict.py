#!/usr/bin/env python3
"""E19 verdicts (SPEC v0.3.1 §7, §8; PLAN step 6), from stage_a.py's per-cell summaries.

    python3 -I verdict.py gate ROOT        SPEC §8 on ROOT/{lease,lease-zram}/t35/py_import and ROOT/sbx/t0/py_import
    python3 -I verdict.py criteria ROOT    SPEC §7 on the Stage A cells under ROOT

Each prints JSON. Memory figures are MiB, latencies ms; medians and p95s are E20's (phase1_summary.py) definitions.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stage_a as A  # noqa: E402

TS = (0, 5, 35)
MEM_CLASSES = ("py_import", "py_grep")
LAT_CLASSES = ("py_short", "py_import")
ALL_CLASSES = ("py_short", "py_import", "py_grep")
P95_FLOOR_MS = 2.0
FAULT_SHARE_MAX = 0.10


def cell(S, arm, t, cls):
    return S.get(f"{arm}/t{t}/{cls}")


def m(S, arm, t, cls, key, stat="median"):
    c = cell(S, arm, t, cls)
    return None if c is None else (c.get(key) or {}).get(stat)


def gate(S):
    lease_own = m(S, "lease", 35, "py_import", "before_F_own_mib")
    zram_net = m(S, "lease-zram", 35, "py_import", "before_F_net_mib")
    zram_f = m(S, "lease-zram", 35, "py_import", "F_total_ms")
    sbx_f = m(S, "sbx", 0, "py_import", "F_ms")
    out = {"lease_own_mib": lease_own, "zram_net_mib": zram_net, "zram_F_total_ms": zram_f, "sbx_F_ms": sbx_f}
    if None in (lease_own, zram_net, zram_f, sbx_f):
        out.update(passes=None, reason="a gate cell is missing or has no good cycles")
        return out
    saving = lease_own - zram_net
    out["saving_mib"] = saving
    out["saving_share"] = saving / lease_own if lease_own else None
    out["memory"] = saving >= 15 and saving >= 0.25 * lease_own
    out["latency"] = zram_f <= sbx_f
    out["passes"] = out["memory"] and out["latency"]
    return out


def c1(S):
    rows, ok = {}, True
    for cls in MEM_CLASSES:
        lo, zn = m(S, "lease", 35, cls, "before_F_own_mib"), m(S, "lease-zram", 35, cls, "before_F_net_mib")
        if lo is None or zn is None or not lo:
            rows[cls] = {"holds": None}
            ok = None if ok is not False else ok
            continue
        r = {"lease_own_mib": lo, "zram_net_mib": zn, "ratio": zn / lo, "saving_mib": lo - zn}
        r["holds"] = r["ratio"] <= 0.50 and (cls != "py_import" or r["saving_mib"] >= 30)
        rows[cls] = r
        if not r["holds"] and ok is not None:
            ok = False
    return {"holds": ok, "classes": rows}


def c2(S):
    rows, ok = {}, True
    for cls in LAT_CLASSES:
        sbx_med, sbx_p95 = m(S, "sbx", 0, cls, "F_ms"), m(S, "sbx", 0, cls, "F_ms", "p95")
        for t in TS:
            lf = m(S, "lease", t, cls, "F_ms")
            zm, zp = m(S, "lease-zram", t, cls, "F_total_ms"), m(S, "lease-zram", t, cls, "F_total_ms", "p95")
            key = f"{cls}/t{t}"
            if None in (sbx_med, sbx_p95, lf, zm, zp):
                rows[key] = {"holds": None}
                ok = None if ok is not False else ok
                continue
            bar = (lf + sbx_med) / 2
            r = {"zram_F_total_median": zm, "zram_F_total_p95": zp, "lease_F_median": lf, "sbx_F_median": sbx_med,
                 "sbx_F_p95": sbx_p95, "median_bar": bar, "p95_bar": sbx_p95 + P95_FLOOR_MS}
            r["median_ok"] = zm <= bar
            r["p95_ok"] = zp <= sbx_p95 + P95_FLOOR_MS
            r["holds"] = r["median_ok"] and r["p95_ok"]
            rows[key] = r
            if not r["holds"] and ok is not None:
                ok = False
    return {"holds": ok, "checks": rows}


def c3(S):
    bad = {}
    for k, c in S.items():
        reasons = []
        if c.get("failed"):
            reasons.append(f"{c['failed']} failed")
        if c.get("contamination"):
            reasons.append(f"{c['contamination']} contamination flags")
        if c.get("fault_share") is not None and c["fault_share"] > FAULT_SHARE_MAX:
            reasons.append(f"fault share {c['fault_share']:.2f}")
        if reasons:
            bad[k] = reasons
    return {"holds": not bad, "cells": bad}


def controls(S):
    pause, noswap = {}, {}
    for cls in ALL_CLASSES:
        lo = m(S, "lease", 35, cls, "before_F_own_mib")
        po = m(S, "lease-pause", 35, cls, "before_F_own_mib")
        no = m(S, "lease-reclaim-noswap", 35, cls, "before_F_own_mib")
        pause[cls] = None if None in (lo, po) else {"returned_mib": lo - po, "holds": lo - po < 5}
        noswap[cls] = None if None in (lo, no) or not lo else {"change": (no - lo) / lo, "holds": abs(no - lo) / lo < 0.10}

    def all_hold(d):
        vs = [v["holds"] for v in d.values() if v]
        return None if len(vs) < len(d) else all(vs)

    return {"pause": {"holds": all_hold(pause), "classes": pause}, "noswap": {"holds": all_hold(noswap), "classes": noswap}}


def reported(S):
    out = {"dax": {}, "S_vs_lease": {}, "early_T_ratio": {}, "full_reclaim": {}}
    for cls in ALL_CLASSES:
        out["full_reclaim"][cls] = {
            "full_net_mib": m(S, "lease-zram-full", 35, cls, "before_F_net_mib"),
            "zram_net_mib": m(S, "lease-zram", 35, cls, "before_F_net_mib"),
            "full_F_total_median": m(S, "lease-zram-full", 35, cls, "F_total_ms"),
            "zram_F_total_median": m(S, "lease-zram", 35, cls, "F_total_ms")}
        zd, ld, z = (m(S, "lease-zram-dax", 35, cls, "before_F_net_mib"), m(S, "lease-dax", 35, cls, "before_F_own_mib"),
                     m(S, "lease-zram", 35, cls, "before_F_net_mib"))
        out["dax"][cls] = {"zram_dax_net_mib": zd, "lease_dax_own_mib": ld, "zram_net_mib": z,
                           "ratio_vs_lease_dax": (zd / ld) if zd is not None and ld else None,
                           "net_less_than_zram_mib": (z - zd) if None not in (z, zd) else None,
                           "zram_dax_F_total_median": m(S, "lease-zram-dax", 35, cls, "F_total_ms"),
                           "zram_F_total_median": m(S, "lease-zram", 35, cls, "F_total_ms")}
        for t in TS:
            out["S_vs_lease"][f"{cls}/t{t}"] = {
                "zram_S_median": m(S, "lease-zram", t, cls, "S_ms"), "zram_S_p95": m(S, "lease-zram", t, cls, "S_ms", "p95"),
                "lease_S_median": m(S, "lease", t, cls, "S_ms"), "lease_S_p95": m(S, "lease", t, cls, "S_ms", "p95")}
            if t != 35:
                lo, zn = m(S, "lease", t, cls, "before_F_own_mib"), m(S, "lease-zram", t, cls, "before_F_net_mib")
                out["early_T_ratio"][f"{cls}/t{t}"] = (zn / lo) if None not in (lo, zn) and lo else None
    return out


def decision(r1, r2, r3):
    if r3 is not True or r1 is None or r2["holds"] is None:
        return "incomplete or correctness failed: report, no decision row applies"
    if not r1:
        return "1 fails: stop; order 0 already took what reclaim would win"
    if r2["holds"]:
        return "1, 2 and 3 hold: Stage B under load, then a worker patch design"
    failed_t = {k.split("/t")[1] for k, v in r2["checks"].items() if v.get("holds") is False}
    if failed_t <= {"0", "5"}:
        return "1 holds and 2 fails only at T = 0 or 5 s: Stage B, limited to long idle"
    return "1 holds and 2 fails at T = 35 s: report the trade; Stage B only if the experimenter chooses it"


def criteria(S):
    r1, r2, r3 = c1(S), c2(S), c3(S)
    out = {"c1": r1, "c2": r2, "c3": r3, "controls": controls(S), "reported": reported(S),
           "decision": decision(r1["holds"], r2, r3["holds"])}
    out["predictions"] = predictions(S, out)
    return out


def _in(x, lo, hi):
    return None if x is None else lo <= x <= hi


def _all(vs):
    vs = list(vs)
    return None if any(v is None for v in vs) or not vs else all(vs)


def predictions(S, r):
    """The sealed predictions (predictions.json, sealed 2026-12-13T23:00:13Z), each with its measured figures."""
    out = {}
    out["P1"] = {"holds": r["controls"]["pause"]["holds"], "measured": r["controls"]["pause"]["classes"]}
    out["P2"] = {"holds": r["controls"]["noswap"]["holds"], "measured": r["controls"]["noswap"]["classes"]}
    c1c = r["c1"]["classes"]
    ratios = {k: c1c[k].get("ratio") for k in MEM_CLASSES}
    sav = c1c["py_import"].get("saving_mib")
    out["P3"] = {"holds": _all([r["c1"]["holds"]] + [_in(v, 0.40, 0.55) for v in ratios.values()] + [_in(sav, 30, 50)]),
                 "measured": {"ratios": ratios, "py_import_saving_mib": sav}}
    early = r["reported"]["early_T_ratio"]
    out["P4"] = {"holds": _all(_in(v, 0.30, 0.50) for v in early.values()), "measured": early}
    z35 = m(S, "lease-zram", 35, "py_import", "F_total_ms")
    out["P5a"] = {"holds": _in(z35, 690, 730), "measured": {"py_import_t35_F_total_median": z35}}
    miss = {}
    for t in (0, 5):
        ch = r["c2"]["checks"].get(f"py_import/t{t}", {})
        miss[t] = None if ch.get("median_bar") is None else ch["zram_F_total_median"] - ch["median_bar"]
    out["P5b"] = {"holds": _all([r["c2"]["holds"] is False] + [None if v is None else v > 50 for v in miss.values()]),
                  "measured": {"py_import_miss_ms": miss, "c2_holds": r["c2"]["holds"]}}
    zs = m(S, "lease-zram", 35, "py_short", "F_total_ms")
    out["P5c"] = {"holds": _in(zs, 20, 80), "measured": {"py_short_t35_F_total_median": zs}}
    dax = r["reported"]["dax"]
    d6 = {k: (None if v["net_less_than_zram_mib"] is None else -v["net_less_than_zram_mib"]) for k, v in dax.items()}
    out["P6"] = {"holds": _all(None if v is None else abs(v) <= 10 for v in d6.values()),
                 "measured": {"zram_dax_net_minus_zram_net_mib": d6}}
    out["P7"] = {"holds": r["c3"]["holds"], "measured": r["c3"]["cells"]}
    zd = dax["py_import"]["zram_dax_F_total_median"]
    out["P8"] = {"holds": None if None in (zd, z35) else zd < z35,
                 "measured": {"zram_dax": zd, "zram": z35}}
    fr = r["reported"]["full_reclaim"]["py_import"]
    df = None if None in (fr["full_F_total_median"], fr["zram_F_total_median"]) else fr["full_F_total_median"] - fr["zram_F_total_median"]
    dn = None if None in (fr["full_net_mib"], fr["zram_net_mib"]) else fr["full_net_mib"] - fr["zram_net_mib"]
    out["P9"] = {"holds": _all([_in(df, 15, 50), None if dn is None else abs(dn) <= 5]),
                 "measured": {"F_total_diff_ms": df, "net_diff_mib": dn}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("gate", "criteria"))
    ap.add_argument("root")
    a = ap.parse_args(argv)
    S = A.summary(a.root)
    json.dump(gate(S) if a.cmd == "gate" else criteria(S), sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
