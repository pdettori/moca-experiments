#!/usr/bin/env python3
"""E22 part 1 analysis (SPEC §4.2, §7; PLAN step 3): the restart cost per class.

    python3 -I restart.py cycles --dir CELL --arm ship-30|ship-300 > CELL/cycles.json
    python3 -I restart.py summary ROOT > ROOT/summary.json      (ROOT/<arm>/<class>/cycles.json)

A cell holds calls.jsonl and worker.log. One cycle per session but the warm-up, the first session sent (as in E20).
F is call 2 and S call 3. The lease check, from the worker log:
  ship-30   F ran on a new lease: the session has a second 'lease start', and F's exec line names that VM
  ship-300  F ran on the session's first lease VM, and the session has one 'lease start'
A cycle that fails its check, or has a failed call, is excluded and counted. The restart cost of a class is the
median F of ship-30 less the median F of ship-300; S is reported the same way, as a check that only F differs.
"""
import argparse
import json
import math
import os
import re
import statistics
import sys

LEASE_RE = re.compile(r'vmpool: lease start workspace_key="([^"]+)" vm=(\S+)')
EXEC_RE = re.compile(r'vmpool: exec req=(\d+) workspace_key="([^"]+)" .*?\bvm=(\S+) .*?\bstart_ms=(\d+) dur_ms=([0-9.]+)')
FAULT_SHARE_MAX = 0.10


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def med(xs):
    return statistics.median(xs) if xs else None


def ts_epoch(ts):
    import datetime
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z$", ts)
    base = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    return base.timestamp() + (float("0." + m.group(2)) if m.group(2) else 0.0)


def worker_events(path):
    """{session: {"leases": [vm, ...], "execs": [vm, ...]}} in log order; exec lines deduplicated by req id."""
    out, seen = {}, set()
    for line in open(path, errors="replace"):
        m = LEASE_RE.search(line)
        if m:
            key = ("lease", m.group(1), m.group(2), len(out.get(m.group(1), {}).get("execs", [])))
            if key not in seen:
                seen.add(key)
                out.setdefault(m.group(1), {"leases": [], "execs": []})["leases"].append(m.group(2))
            continue
        m = EXEC_RE.search(line)
        if m and ("exec", m.group(1)) not in seen:
            seen.add(("exec", m.group(1)))
            out.setdefault(m.group(2), {"leases": [], "execs": []})["execs"].append(m.group(3))
    return out


def check(arm, ev):
    """None when the cycle's lease history is the arm's, else the reason."""
    leases, execs = ev.get("leases", []), ev.get("execs", [])
    if len(execs) < 3:
        return "no_f_exec"
    f_vm = execs[2]
    if arm == "ship-300":
        if len(leases) != 1:
            return f"{len(leases)}_leases"
        return None if f_vm == leases[0] else "f_not_on_first_vm"
    if arm == "ship-30":
        if len(leases) < 2:
            return "no_new_lease"
        return None if f_vm == leases[-1] and f_vm != leases[0] else "f_not_on_new_vm"
    raise ValueError(arm)


def cycles(cell, arm):
    calls = []
    for line in open(os.path.join(cell, "calls.jsonl")):
        r = json.loads(line)
        if "session" in r and "call" in r and "ts" in r:
            r["send_epoch"] = ts_epoch(r["ts"])
            calls.append(r)
    ev = worker_events(os.path.join(cell, "worker.log"))
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    first = min(by, key=lambda k: min(c["send_epoch"] for c in by[k])) if by else None
    out = []
    for sess, cs in sorted(by.items()):
        cs.sort(key=lambda c: c["call"])
        ok = len(cs) == 4 and all(c.get("status") == "ok" for c in cs)
        fault = None if ok else "failed_or_short"
        if fault is None:
            fault = check(arm, ev.get(sess, {}))
        rec = {"session": sess, "warmup": sess == first, "ok": ok, "fault": fault,
               "leases": ev.get(sess, {}).get("leases", []), "exec_vms": ev.get(sess, {}).get("execs", [])}
        if len(cs) == 4:
            rec.update({"F_ms": cs[2]["observed_ms"], "S_ms": cs[3]["observed_ms"],
                        "idle_s": cs[2]["send_epoch"] - (cs[1]["send_epoch"] + cs[1]["observed_ms"] / 1000.0)})
        out.append(rec)
    return {"arm": arm, "cycles": out}


def cell_summary(doc):
    cs = [c for c in doc["cycles"] if not c["warmup"]]
    good = [c for c in cs if c["ok"] and c["fault"] is None]
    s = {"arm": doc["arm"], "cycles": len(cs), "good": len(good), "failed": sum(1 for c in cs if not c["ok"]),
         "faults": sorted({c["fault"] for c in cs if c["fault"]}),
         "excluded_share": (1 - len(good) / len(cs)) if cs else None}
    for k in ("F_ms", "S_ms", "idle_s"):
        xs = [c[k] for c in good if c.get(k) is not None]
        s[k] = {"median": med(xs), "p95": p95(xs), "n": len(xs)}
    s["usable"] = bool(cs) and s["excluded_share"] <= FAULT_SHARE_MAX
    return s


def summary(root):
    cells = {}
    for d, _, files in sorted(os.walk(root)):
        if "cycles.json" in files:
            cells[os.path.relpath(d, root)] = cell_summary(json.load(open(os.path.join(d, "cycles.json"))))
    restart = {}
    for k, c in cells.items():
        arm, cls = k.split("/")
        if arm != "ship-30":
            continue
        kept = cells.get(f"ship-300/{cls}")
        if not kept:
            continue
        usable = c["usable"] and kept["usable"]
        restart[cls] = {
            "restart_ms": (c["F_ms"]["median"] - kept["F_ms"]["median"]) if usable else None,
            "F_ship30_median": c["F_ms"]["median"], "F_ship300_median": kept["F_ms"]["median"],
            "F_ship30_p95": c["F_ms"]["p95"], "F_ship300_p95": kept["F_ms"]["p95"],
            "S_diff_ms": (c["S_ms"]["median"] - kept["S_ms"]["median"]) if usable else None,
            "usable": usable}
    return {"cells": cells, "restart": restart}


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cycles")
    c.add_argument("--dir", required=True)
    c.add_argument("--arm", required=True, choices=("ship-30", "ship-300"))
    s = sub.add_parser("summary")
    s.add_argument("root")
    a = ap.parse_args(argv)
    doc = cycles(a.dir, a.arm) if a.cmd == "cycles" else summary(a.root)
    json.dump(doc, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
