#!/usr/bin/env python3
"""The N = 1 drift threshold table (SPEC §6.5) from E24's calibration seeds. Stdlib only.

  python3 make_thresholds.py RUNS OUT_JSON [--predictions PRED] [--points P,...] [--arms A,...] [--min-calls K]

RUNS is E24's rig layout runs/<point>/<arm>/ (E24's pulled raw tree; not in the repo). Per point and arm, the
calibration seeds are runs/<point>/<arm>/N1-s<k>/calls.jsonl, k = 1..5 (E24 ran 5 at default and pin2700 and 3 at
lowduty; the ones present are used). Per seed and class, the median added latency (E15's holds.added_ms) of the seed's
in-window ok calls (holds.window_ok_calls, as the N = 1 baseline reads them), when the class has at least K of them
(--min-calls, default 1: the rule names no floor for a seed). A class's threshold is the largest difference between
two of those seed medians (max - min, ms), when at least two seeds have one; else null, with why.

SPEC §6.5's other "at least 20 calls" is the check rung's: chain26.py n1check judges a class only with 20 or more ok
probe calls. The classes listed per point and arm are N1/baseline.json's class_counts (the probe classes the check
rung will report) and any class a seed has.

OUT_JSON gets the provenance: per point, arm and class the seeds, each seed's median and call count, the threshold or
why there is none, and each seed's calls.jsonl sha256. With --predictions, PRED's "n1_thresholds" is replaced by the
table ({point: {arm: {class: ms or null}}}, chain.sh's key path) and "n1_thresholds_source" names OUT_JSON and its
sha256.
"""
import argparse
import hashlib
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _e24 import holds  # noqa: E402

POINTS = ("default", "lowduty", "pin2700")
ARMS = ("e24-resident", "e24-sbx", "e24-lease")
SEEDS = (1, 2, 3, 4, 5)
RULE = ("SPEC §6.5: per class, the largest difference between E24's calibration seeds' class medians (max - min of "
        "each seed's median added latency over its in-window ok calls; a seed counts for a class with at least "
        "min_calls of them; at least two seeds needed, else null)")

SOURCE = ("E24's calibration seed runs, runs/<point>/<arm>/N1-s<k>/calls.jsonl of E24's pulled raw tree (rig "
          "output, not in the repo; each seed's calls.jsonl sha256 is listed under its point and arm)")


def _sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _read_calls(p):
    with open(p) as f:
        return [json.loads(x) for x in f if x.strip()]


def arm_table(arm_dir, min_calls=1):
    """{"seeds": {k: {"calls_sha256", "window_ok"}}, "classes": {class: {"seeds": {k: {"median_ms", "n"}},
    "threshold_ms", "why"}}} for one point and arm; None when it has no calibration seed."""
    seeds, per = {}, {}
    for k in SEEDS:
        p = os.path.join(arm_dir, "N1-s%d" % k, "calls.jsonl")
        if not os.path.isfile(p):
            continue
        ok = holds.window_ok_calls(_read_calls(p))
        seeds[k] = {"calls_sha256": _sha(p), "window_ok": len(ok)}
        by = {}
        for c in ok:
            by.setdefault(c.get("class"), []).append(holds.added_ms(c))
        for cls, v in by.items():
            if len(v) >= min_calls:
                per.setdefault(cls, {})[k] = {"median_ms": statistics.median(v), "n": len(v)}
    if not seeds:
        return None
    classes = set(per)
    try:
        with open(os.path.join(arm_dir, "N1", "baseline.json")) as f:
            classes |= set((json.load(f).get("class_counts") or {}))
    except (OSError, ValueError):
        pass
    out = {}
    for cls in sorted(classes, key=str):
        got = per.get(cls, {})
        if len(got) >= 2:
            meds = [x["median_ms"] for x in got.values()]
            out[cls] = {"seeds": got, "threshold_ms": round(max(meds) - min(meds), 3), "why": None}
        else:
            out[cls] = {"seeds": got, "threshold_ms": None,
                        "why": "%d seed(s) with %d or more in-window ok calls of the class; two are needed"
                               % (len(got), min_calls)}
    return {"seeds": seeds, "classes": out}


def build(runs, points=POINTS, arms=ARMS, min_calls=1):
    """(provenance, table): table {point: {arm: {class: ms or None}}} for every point and arm with seeds."""
    prov = {"rule": RULE, "min_calls": min_calls, "source": SOURCE, "points": {}}
    table = {}
    for p in points:
        for a in arms:
            t = arm_table(os.path.join(runs, p, a), min_calls)
            if t is None:
                continue
            prov["points"].setdefault(p, {})[a] = t
            table.setdefault(p, {})[a] = {c: x["threshold_ms"] for c, x in t["classes"].items()}
    return prov, table


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--predictions")
    ap.add_argument("--points", default=",".join(POINTS))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--min-calls", type=int, default=1)
    a = ap.parse_args(argv)
    prov, table = build(a.runs, a.points.split(","), a.arms.split(","), a.min_calls)
    if not table:
        print("make_thresholds.py: no calibration seed under %s" % a.runs, file=sys.stderr)
        return 1
    with open(a.out, "w") as f:
        json.dump(prov, f, indent=1, sort_keys=True)
        f.write("\n")
    if a.predictions:
        with open(a.predictions) as f:
            pred = json.load(f)
        pred["n1_thresholds"] = table
        rel = os.path.relpath(os.path.abspath(a.out), os.path.dirname(os.path.abspath(a.predictions)))
        pred["n1_thresholds_source"] = {"file": rel, "sha256": _sha(a.out), "rule": RULE, "min_calls": a.min_calls}
        with open(a.predictions, "w") as f:
            json.dump(pred, f, indent=1, ensure_ascii=False)
            f.write("\n")
    n = sum(1 for p in table.values() for t in p.values() for v in t.values() if v is not None)
    tot = sum(len(t) for p in table.values() for t in p.values())
    print("make_thresholds.py: %d of %d class thresholds computed (%s)" % (n, tot, a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
