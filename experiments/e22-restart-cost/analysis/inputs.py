#!/usr/bin/env python3
"""E22's inputs to the idle-policy model (SPEC §7): restart costs from part 1, resume costs and the order-4 paused
figure from part 3, part 2's figures as notes.

    python3 -I inputs.py RESULTS_DIR > RESULTS_DIR/model-inputs.json

RESULTS_DIR holds part1/summary.json (analysis/restart.py), part3/summary.json (E19's stage_a.py) and
part2/<arm>/cycles.json. Per class:
  restart_post  part 1's restart cost (median F under ship-30 less median F under ship-300)
  resume        part 3's lease-zram median F_total less lease median F, at order 4 (pycache classes); the trace
                classes, which no cell paused, take py_short's (SPEC §7, deviation D2)
  restart_pre   used only by the model's per-Exec reference: E19's per-Exec figures for the pycache classes
                (per-Exec F less lease F at 0 s), restart_post for the trace classes
The paused VM at order 4 holds the rootfs share (E21's order-0 per-VM 97.7 MiB less E19's order-0 own 81.7 MiB) plus
part 3's mean net ratio times the rest of E21's order-4 per-VM figure (140.7 MiB).
"""
import json
import os
import statistics as st
import sys

PYCACHE = ("py_short", "py_import", "py_grep")
E19_RESTART_PRE = {"py_short": 63.3 - 12.4, "py_import": 746.3 - 541.6, "py_grep": 362.3 - 122.4}
ROOTFS_SHARE = 97.7 - 81.7
E21_ORDER4_POST = 140.7


def build(root):
    p1 = json.load(open(os.path.join(root, "part1", "summary.json")))["restart"]
    s3 = json.load(open(os.path.join(root, "part3", "summary.json")))

    def m(k, key):
        return s3[k][key]["median"]

    resume = {c: m(f"lease-zram/t35/{c}", "F_total_ms") - m(f"lease/t35/{c}", "F_ms") for c in PYCACHE}
    ratio = {c: m(f"lease-zram/t35/{c}", "before_F_net_mib") / m(f"lease/t35/{c}", "before_F_own_mib") for c in PYCACHE}
    mr = st.mean(ratio.values())
    p2 = {}
    for a in ("ship-300", "ship-1800"):
        d = json.load(open(os.path.join(root, "part2", a, "cycles.json")))
        p2[a] = st.median(c["F_total_ms"] for c in d["cycles"] if c.get("ok") and not c.get("fault"))
    prof = {}
    for c, r in p1.items():
        prof[c] = {"resume": round(resume.get(c, resume["py_short"]), 2), "restart_post": round(r["restart_ms"], 2),
                   "restart_pre": round(E19_RESTART_PRE.get(c, r["restart_ms"]), 2)}
    return {"source": "E22 results/part1/summary.json, results/part3/summary.json (SPEC §7)",
            "profiles": prof, "paused_mib": {"4": round(ROOTFS_SHARE + mr * (E21_ORDER4_POST - ROOTFS_SHARE), 2)},
            "notes": {"resume_trace_classes": "py_short's measured resume (no trace-class pause cell)",
                      "order4_zram_ratio": {k: round(v, 3) for k, v in ratio.items()},
                      "order4_zram_ratio_mean": round(mr, 3), "rootfs_share_mib": ROOTFS_SHARE,
                      "part2_F_total_median_ms": p2,
                      "part3_py_import_lease_zram_F_total_ms": m("lease-zram/t35/py_import", "F_total_ms"),
                      "e19_35s_py_import_F_total_ms": 715.3}}


if __name__ == "__main__":
    json.dump(build(sys.argv[1]), sys.stdout, indent=1)
