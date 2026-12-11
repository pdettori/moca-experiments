#!/usr/bin/env python3
"""E20 Phase 1 summary (SPEC §7, sealed deviation D1): per cell, the ten samples' latency and memory.

    python3 -I phase1_summary.py PHASE1_DIR [--json OUT.json]

For every cell FIXTURE/ROOTFS/MODE/CLASS/readings.json under PHASE1_DIR: the sessions in send order, the first
(the warm-up) dropped, the rest the samples. Per cell: n, ok, the first and second calls' median and p95
(nearest rank: the ceil(0.95 n)-th smallest, so with n = 10 the largest), and the median own memory (MiB) at each
reading. Then the sealed checks Phase 1 answers:

  criterion 2 at N = 1   per mode and class, pmem-dax-pin / blk p95 of the first and of the second call (<= 1.05)
  control_nodax          per class and reading, pmem-nodax / blk median own memory (0.90-1.10)
  prediction 6           orig py_import +15 s: 1 - pmem-dax-pin / blk median own (0.05-0.12)

Markdown to stdout; --json writes the same numbers.
"""
import argparse
import json
import math
import os
import statistics
import sys

MIB = 1 << 20
READINGS = ("peak", "plus15", "plus45", "tail")


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def med(xs):
    return statistics.median(xs) if xs else None


def cell_stats(doc, mode=None):
    """mode 'sbx': only the peak reading exists (SPEC §5: a per-Exec VM ends with its call)."""
    ss = sorted(doc["sessions"], key=lambda s: s.get("first_send") or 0)[1:]
    out = {"n": len(ss), "ok": sum(1 for s in ss if s["ok"])}
    for k in ("first_ms", "second_ms"):
        v = [s[k] for s in ss if s["ok"]]
        out[k] = {"median": med(v), "p95": p95(v)}
    out["own_mib"], out["own_n"] = {}, {}
    for r in READINGS:
        if mode == "sbx" and r != "peak":
            out["own_mib"][r], out["own_n"][r] = None, 0
            continue
        v = [s["readings"][r]["own"] / MIB for s in ss if s["readings"].get(r) and s["readings"][r].get("own") is not None]
        out["own_mib"][r], out["own_n"][r] = med(v), len(v)
    return out


def load(root):
    cells = {}
    for d, _, files in sorted(os.walk(root)):
        if "readings.json" not in files:
            continue
        rel = tuple(os.path.relpath(d, root).split(os.sep))
        if any(".superseded" in part for part in rel):
            continue  # a cell rerun under a recorded deviation (D4): the rerun counts, the original is reported
        if len(rel) == 4:
            cells[rel] = cell_stats(json.load(open(os.path.join(d, "readings.json"))), rel[2])
    return cells


def ratio(a, b):
    return None if a is None or b in (None, 0) else a / b


def checks(cells):
    c2, ctl, p6, unmeasured = [], [], None, []
    for (fx, rf, md, cl), st in sorted(cells.items()):
        if fx != "baked" or rf != "pmem-dax-pin":
            continue
        blk = cells.get((fx, "blk", md, cl))
        if not blk:
            continue
        for k in ("first_ms", "second_ms"):
            r = ratio(st[k]["p95"], blk[k]["p95"])
            c2.append({"mode": md, "class": cl, "call": k[:-3], "ratio": r, "ok": r is not None and r <= 1.05})
    for (fx, rf, md, cl), st in sorted(cells.items()):
        if fx != "baked" or rf != "pmem-nodax":
            continue
        blk = cells.get((fx, "blk", md, cl))
        if not blk:
            continue
        for r in READINGS:
            if md == "sbx" and r != "peak":
                continue  # SPEC §5: a per-Exec VM has only the peak reading
            x = ratio(st["own_mib"][r], blk["own_mib"][r])
            if x is not None:
                ctl.append({"mode": md, "class": cl, "reading": r, "ratio": x, "ok": 0.90 <= x <= 1.10})
            else:
                unmeasured.append({"mode": md, "class": cl, "reading": r,
                                   "n_nodax": st["own_n"][r], "n_blk": blk["own_n"][r]})
    b, p = cells.get(("orig", "blk", "ship-300", "py_import")), cells.get(("orig", "pmem-dax-pin", "ship-300", "py_import"))
    if b and p and b["own_mib"]["plus15"] and p["own_mib"]["plus15"] is not None:
        s = 1 - p["own_mib"]["plus15"] / b["own_mib"]["plus15"]
        p6 = {"saving": s, "ok": 0.05 <= s <= 0.12}
    return {"criterion2_n1": c2, "control_nodax": ctl, "control_nodax_unmeasured": unmeasured, "prediction6": p6}


def fmt(x, d=0):
    return "-" if x is None else ("%%.%df" % d) % x


def markdown(cells, ck):
    out = ["| fixture | rootfs | mode | class | n | ok | first median | first p95 | second median | second p95 | "
           "own peak | own +15 s | own +45 s | own tail |", "|" + "---|" * 14]
    for (fx, rf, md, cl), st in sorted(cells.items()):
        o = st["own_mib"]
        out.append("| %s | %s | %s | %s | %d | %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            fx, rf, md, cl, st["n"], st["ok"], fmt(st["first_ms"]["median"]), fmt(st["first_ms"]["p95"]),
            fmt(st["second_ms"]["median"]), fmt(st["second_ms"]["p95"]),
            fmt(o["peak"]), fmt(o["plus15"]), fmt(o["plus45"]), fmt(o["tail"])))
    out += ["", "Criterion 2 at N = 1: pmem-dax-pin / blk p95 (bar 1.05)", "",
            "| mode | class | call | ratio | ok |", "|---|---|---|---|---|"]
    out += ["| %s | %s | %s | %s | %s |" % (r["mode"], r["class"], r["call"], fmt(r["ratio"], 3), r["ok"]) for r in ck["criterion2_n1"]]
    out += ["", "control_nodax: pmem-nodax / blk median own memory (0.90-1.10)", "",
            "| mode | class | reading | ratio | ok |", "|---|---|---|---|---|"]
    out += ["| %s | %s | %s | %s | %s |" % (r["mode"], r["class"], r["reading"], fmt(r["ratio"], 3), r["ok"]) for r in ck["control_nodax"]]
    if ck["control_nodax_unmeasured"]:
        out += ["", "Not measured (the 1 Hz sampler saw no sample of the session's VM): " + ", ".join(
            "%s %s %s" % (u["mode"], u["class"], u["reading"]) for u in ck["control_nodax_unmeasured"])]
    p6 = ck["prediction6"]
    out += ["", "Prediction 6 (orig py_import +15 s saving, 0.05-0.12): " + ("-" if not p6 else "%.3f, %s" % (p6["saving"], p6["ok"]))]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    cells = load(a.root)
    ck = checks(cells)
    sys.stdout.write(markdown(cells, ck))
    if a.json:
        json.dump({"cells": {"/".join(k): v for k, v in cells.items()}, "checks": ck}, open(a.json, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
