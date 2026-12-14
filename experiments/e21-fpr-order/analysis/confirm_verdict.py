#!/usr/bin/env python3
"""The E21 confirmation verdict (CONFIRM.md §3): three rungs' metrics.py output against E21 Phase 2's lease rungs.

    python3 -I confirm_verdict.py --kernel M1 --def M2 --zero M3 --e21-phase2 results/phase2 [--json OUT]

M1, M2, M3 are metrics.py's output for confirm.sh's rungs 1 (wkernel), 2 (wdef: the worker's default, 4) and 3 (w0).
--e21-phase2 holds E21's metrics-1.json (o-def), metrics-2.json (o4) and metrics-3.json (o0). A saving is
1 - (host memory per idle lease VM at +45 s) / (the same rung set's kernel-order figure). Criteria, stated before the run:

  control  the wkernel rung's +45 s figure is within 10% of E21's o-def: otherwise the two runs are not comparable
  c1       the worker's default (4) saves within 10% (relative) of E21's o4 saving
  c2       order 0 saves within 10% (relative) of E21's o0 saving
  c3       VMM CPU per lease VM-hour at wdef and at w0 is at most 1.10 x the wkernel rung's
  calls    every in-window call in every rung is ok

The run holds when all five hold. Prints a markdown table; exits 0 whatever the verdict (a rig error is not a verdict).
"""
import argparse
import json
import os
import sys

TOL = 0.10
CPU_MAX = 1.10


def plus45(m):
    return m["readings"]["plus45"]["host_per_vm_mib"]["mean"]


def saving(m, kernel):
    return 1 - plus45(m) / plus45(kernel)


def verdict(run, e21):
    """run and e21: {"kernel", "def", "zero"} -> metrics.py dicts. Returns the criteria and the overall verdict."""
    crit = []
    ctl = plus45(run["kernel"]) / plus45(e21["kernel"]) - 1
    crit.append({"id": "control", "holds": abs(ctl) <= TOL, "mib": plus45(run["kernel"]),
                 "e21_mib": plus45(e21["kernel"]), "rel": ctl})
    for cid, arm in (("c1", "def"), ("c2", "zero")):
        s, e = saving(run[arm], run["kernel"]), saving(e21[arm], e21["kernel"])
        crit.append({"id": cid, "holds": abs(s / e - 1) <= TOL, "saving": s, "e21_saving": e, "rel": s / e - 1,
                     "mib": plus45(run[arm]), "e21_mib": plus45(e21[arm])})
    cpu = {a: run[a]["vmm_cpu"]["per_vm_hour"] for a in ("kernel", "def", "zero")}
    rd, rz = cpu["def"] / cpu["kernel"], cpu["zero"] / cpu["kernel"]
    crit.append({"id": "c3", "holds": rd <= CPU_MAX and rz <= CPU_MAX, "def_ratio": rd, "zero_ratio": rz, "cpu": cpu})
    calls = {a: [run[a]["ok_in_window"], run[a]["calls_in_window"]] for a in ("kernel", "def", "zero")}
    crit.append({"id": "calls", "holds": all(ok == n and n > 0 for ok, n in calls.values()), "ok_of": calls})
    return {"criteria": crit, "holds": all(c["holds"] for c in crit)}


def table(v):
    rows = ["| criterion | measured | E21 | bar | holds |", "|---|---|---|---|---|"]
    for c in v["criteria"]:
        if c["id"] == "control":
            m, e, bar = "%.1f MiB" % c["mib"], "%.1f MiB" % c["e21_mib"], "within 10%% (%+.1f%%)" % (100 * c["rel"])
        elif c["id"] in ("c1", "c2"):
            m = "%.1f%% (%.1f MiB)" % (100 * c["saving"], c["mib"])
            e = "%.1f%% (%.1f MiB)" % (100 * c["e21_saving"], c["e21_mib"])
            bar = "within 10%% relative (%+.1f%%)" % (100 * c["rel"])
        elif c["id"] == "c3":
            m, e, bar = "def x%.3f, 0 x%.3f" % (c["def_ratio"], c["zero_ratio"]), "-", "at most x1.10"
        else:
            m, e, bar = ", ".join("%s %d/%d" % (a, ok, n) for a, (ok, n) in c["ok_of"].items()), "-", "all ok"
        rows.append("| %s | %s | %s | %s | %s |" % (c["id"], m, e, bar, "yes" if c["holds"] else "**no**"))
    rows.append("")
    rows.append("Overall: **%s**" % ("holds" if v["holds"] else "fails"))
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--def", dest="dflt", required=True)
    ap.add_argument("--zero", required=True)
    ap.add_argument("--e21-phase2", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    load = lambda p: json.load(open(p))  # noqa: E731
    run = {"kernel": load(a.kernel), "def": load(a.dflt), "zero": load(a.zero)}
    e21 = {n: load(os.path.join(a.e21_phase2, "metrics-%d.json" % k)) for n, k in (("kernel", 1), ("def", 2), ("zero", 3))}
    v = verdict(run, e21)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(v, f, indent=2)
    print(table(v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
