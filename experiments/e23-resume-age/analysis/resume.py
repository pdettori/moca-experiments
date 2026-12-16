#!/usr/bin/env python3
"""E23 analysis (SPEC §2.2, §4; PLAN step 3): the resume cost against idle age.

    python3 -I resume.py cycles --dir CELL --arm kept|paused > CELL/cycles.json
    python3 -I resume.py summary ROOT > ROOT/summary.json         (ROOT/<arm>/<class>/a<age>/cycles.json)

A cell holds calls.jsonl, worker.log, samples.jsonl and pauser.jsonl. One cycle per session but the warm-up (the
first session sent). F is call 2, S call 3. A counted cycle:
  - F ran on the session's first lease VM, with one 'lease start' (E22's ship-300 check);
  - under paused, the pauser paused and resumed the VM, and F was not sent before the resume finished;
  - every call succeeded, and E19's contamination audit flags nothing in the cycle's span.
F_total is F plus the pauser's resume time (0 under kept). Per class and age, the resume cost is paused's median
F_total less kept's median F. A cell with more than one of its five samples excluded is reported and not used.
"""
import argparse
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in (("..", "..", "e22-restart-cost", "analysis"), ("..", "..", "e22", "analysis")):
    if os.path.isdir(os.path.join(HERE, *sub)):
        sys.path.insert(0, os.path.join(HERE, *sub))
        break
for sub in (("..", "..", "e19-pause-reclaim", "analysis"), ("..", "..", "e19", "analysis")):
    if os.path.isdir(os.path.join(HERE, *sub)):
        sys.path.insert(0, os.path.join(HERE, *sub))
        break
import restart as R  # noqa: E402
import stage_a as A  # noqa: E402

MAX_EXCLUDED = 1


def cycles(cell, arm):
    calls = []
    for line in open(os.path.join(cell, "calls.jsonl")):
        r = json.loads(line)
        if "session" in r and "call" in r and "ts" in r:
            r["send_epoch"] = R.ts_epoch(r["ts"])
            r["end_epoch"] = r["send_epoch"] + r["observed_ms"] / 1000.0
            calls.append(r)
    ev = R.worker_events(os.path.join(cell, "worker.log"))
    pauser = A.load_jsonl(os.path.join(cell, "pauser.jsonl"))
    samples = A.R.load_samples(os.path.join(cell, "samples.jsonl")) if os.path.exists(os.path.join(cell, "samples.jsonl")) else []
    flags = A.contamination(samples, A.windows(pauser))
    prow = {}
    for r in pauser:
        if r.get("session"):
            prow.setdefault(r["session"], {}).setdefault(r["event"], r)
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    first = min(by, key=lambda k: min(c["send_epoch"] for c in by[k])) if by else None
    out = []
    for sess, cs in sorted(by.items()):
        cs.sort(key=lambda c: c["call"])
        ok = len(cs) == 4 and all(c.get("status") == "ok" for c in cs)
        fault = None if ok else "failed_or_short"
        fault = fault or R.check("ship-300", ev.get(sess, {}))
        pr = prow.get(sess, {})
        resume_ms = 0.0
        if arm == "paused" and fault is None:
            if "act" not in pr or "resume" not in pr or "F" not in pr:
                fault = "no_pause"
            elif pr["F"].get("fault"):
                fault = pr["F"]["fault"]
            elif pr["act"].get("error") or pr["resume"].get("error"):
                fault = "pauser_error"
            else:
                resume_ms = pr["resume"].get("resume_ms") or 0.0
        if fault is None and len(cs) == 4:
            span = (cs[0]["send_epoch"], cs[-1]["end_epoch"])
            hit = [f for f in flags if span[0] <= f[0] <= span[1]]
            if hit:
                fault = hit[0][1]
        rec = {"session": sess, "warmup": sess == first, "ok": ok, "fault": fault}
        if len(cs) == 4:
            rec.update({"F_ms": cs[2]["observed_ms"], "S_ms": cs[3]["observed_ms"], "resume_ms": resume_ms,
                        "F_total_ms": cs[2]["observed_ms"] + resume_ms,
                        "idle_s": cs[2]["send_epoch"] - cs[1]["end_epoch"]})
        out.append(rec)
    return {"arm": arm, "cycles": out, "contamination": len(flags)}


def cell_summary(doc):
    cs = [c for c in doc["cycles"] if not c["warmup"]]
    good = [c for c in cs if c["ok"] and c["fault"] is None]
    s = {"arm": doc["arm"], "cycles": len(cs), "good": len(good), "faults": sorted({c["fault"] for c in cs if c["fault"]}),
         "usable": bool(cs) and len(cs) - len(good) <= MAX_EXCLUDED}
    for k in ("F_ms", "F_total_ms", "S_ms", "idle_s", "resume_ms"):
        xs = [c[k] for c in good if c.get(k) is not None]
        s[k] = {"median": statistics.median(xs) if xs else None, "p95": R.p95(xs), "n": len(xs)}
    return s


def summary(root):
    cells = {}
    for d, _, files in sorted(os.walk(root)):
        if "cycles.json" in files:
            cells[os.path.relpath(d, root)] = cell_summary(json.load(open(os.path.join(d, "cycles.json"))))
    cost = {}
    for k, c in cells.items():
        arm, cls, age = k.split("/")
        if arm != "paused":
            continue
        kept = cells.get(f"kept/{cls}/{age}")
        if not kept:
            continue
        usable = c["usable"] and kept["usable"]
        cost.setdefault(cls, {})[age[1:]] = {
            "resume_cost_ms": (c["F_total_ms"]["median"] - kept["F_ms"]["median"]) if usable else None,
            "paused_F_total_median": c["F_total_ms"]["median"], "kept_F_median": kept["F_ms"]["median"],
            "paused_idle_s": c["idle_s"]["median"], "kept_idle_s": kept["idle_s"]["median"],
            "S_diff_ms": (c["S_ms"]["median"] - kept["S_ms"]["median"]) if usable else None, "usable": usable}
    return {"cells": cells, "resume_cost": cost}


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cycles")
    c.add_argument("--dir", required=True)
    c.add_argument("--arm", required=True, choices=("kept", "paused"))
    s = sub.add_parser("summary")
    s.add_argument("root")
    a = ap.parse_args(argv)
    json.dump(cycles(a.dir, a.arm) if a.cmd == "cycles" else summary(a.root), sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
