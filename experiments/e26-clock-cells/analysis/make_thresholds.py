#!/usr/bin/env python3
"""The N = 1 drift threshold table (SPEC §6.5, the user's ruling of 2026-12-31) from E24's live calibrations' probe
runs. Stdlib only.

  python3 make_thresholds.py RUNS OUT_JSON [--predictions PRED] [--points P,...] [--arms A,...]

The rule (RULE): per class, threshold = min(CAP_MS, max(FLOOR_MS, K_B x B_class)) (the cap: the user's ruling of
2026-12-31, after the first package showed 20-call p95s of bimodal classes near their maximum). B_class is the class's N = 1 jitter: the p95
(nearest rank, E15's holds.percentile) of |added latency - the class median| over the class's in-window ok calls in
the probe runs that produced the live calibration's class median, all of them pooled. chain26.py n1check uses the
table as before: a check rung halts when a class median with at least 20 calls differs from the live calibration's by
more than the threshold.

RUNS is the rig layout runs/<point>/<arm>/ (a read-only copy; not in the repo). The live calibration is
N1/baseline.json; its class_medians came from per-class probe runs, N1-probe-<class>/calls.jsonl, 20 calls each
(E15's classprobe.sh). Later calibrations renamed those dirs with a suffix (".prev-<ts>", ".ap-stopped-<ts>"), so a
point and arm may hold several generations of each class's probe. The generation is identified per class: each
candidate dir N1-probe-<class>[.<suffix>]'s class median is recomputed on E15's baseline.py code path (the dir's
in_window calls, then holds.class_medians at its default floor), and the dir whose median equals baseline.json's
(within MATCH_MS) is the one. No match, or two matching dirs with different calls, gives a null threshold with why.
A class needs at least MIN_CALLS (20) pooled calls, the check rung's own floor, else null with why.

OUT_JSON gets the provenance: per point and arm, baseline.json's sha256, and per class every candidate dir with its
recomputed median, the matching dir and its calls.jsonl sha256, the call count, B, the threshold or why there is none;
and per arm the matched generations (suffixes) with a check that baseline.json's global_median_ms and excess_p95_ms
are reproduced from the matched dirs. With --predictions, PRED's "n1_thresholds" is replaced by the table ({point:
{arm: {class: ms or null}}}, chain.sh's key path) and "n1_thresholds_source" names OUT_JSON, its sha256 and the rule.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _e24 import holds  # noqa: E402

POINTS = ("default", "lowduty", "pin2700")
ARMS = ("e24-resident", "e24-sbx", "e24-lease")
FLOOR_MS = 50.0
CAP_MS = 1000.0
K_B = 3.0
MIN_CALLS = 20  # chain26.py MIN_CLASS_CALLS: SPEC §6.5's "a class median with at least 20 calls"
MATCH_MS = 1e-6
RULE = ("user ruling 2026-12-31 (SPEC §6.5): per class, threshold = min(1000 ms, max(50 ms, 3 x B_class)); B_class "
        "is the class's "
        "N = 1 jitter, the p95 (nearest rank) of |added latency - the class median| over the class's in-window ok "
        "calls in the probe runs that produced the live calibration's class median (N1/baseline.json class_medians), "
        "all of them pooled; the probe generation is the one whose class median, recomputed on baseline.py's code "
        "path, reproduces baseline.json's; a class with fewer than 20 such calls, or no reproducing generation, is "
        "null")
SOURCE = ("the live E24 calibrations on the rig, runs/<point>/<arm>/N1/baseline.json, and their per-class probe runs "
          "N1-probe-<class>[.<suffix>]/calls.jsonl (rig output, copied read-only; not in the repo; every file's sha256 "
          "is listed)")
_PROBE = re.compile(r"^N1-probe-([A-Za-z0-9_]+)(\..+)?$")


def _sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _read_calls(p):
    with open(p) as f:
        return [json.loads(x) for x in f if x.strip()]


def probe_calls(path):
    """A probe dir's calls as baseline.py pools them: its in_window calls, then the in-window ok ones."""
    return holds.window_ok_calls([c for c in _read_calls(path) if c.get("in_window")])


def jitter(calls, median):
    """B: the p95 (nearest rank) of |added latency - median| over calls (in-window ok)."""
    return holds.percentile([abs(holds.added_ms(c) - median) for c in calls], 95)


def threshold(b):
    return round(min(CAP_MS, max(FLOOR_MS, K_B * b)), 3)


def _candidates(arm_dir):
    """{class: [(suffix, dir), ...]} for every N1-probe-<class>[.<suffix>] dir with a calls.jsonl."""
    out = {}
    for d in sorted(glob.glob(os.path.join(arm_dir, "N1-probe-*"))):
        m = _PROBE.match(os.path.basename(d))
        if m and os.path.isfile(os.path.join(d, "calls.jsonl")):
            out.setdefault(m.group(1), []).append((m.group(2) or "", d))
    return out


def arm_table(arm_dir):
    """The provenance of one point and arm ({"baseline", "generations", "check", "classes": {class: {...}}}); None
    when it has no N1/baseline.json."""
    bp = os.path.join(arm_dir, "N1", "baseline.json")
    if not os.path.isfile(bp):
        return None
    with open(bp) as f:
        base = json.load(f)
    bmed = base.get("class_medians") or {}
    cands = _candidates(arm_dir)
    classes, matched = {}, []
    for cls in sorted(set(bmed) | set(cands) | set(base.get("class_counts") or {}), key=str):
        rows = []
        for suf, d in cands.get(cls, []):
            calls = probe_calls(os.path.join(d, "calls.jsonl"))
            med = holds.class_medians(calls)[0].get(cls)
            rows.append({"dir": os.path.basename(d), "suffix": suf, "median_ms": med, "ok_calls": len(calls),
                         "calls_sha256": _sha(os.path.join(d, "calls.jsonl")), "_calls": calls})
        want = bmed.get(cls)
        hits = [r for r in rows if want is not None and r["median_ms"] is not None
                and abs(r["median_ms"] - want) <= MATCH_MS]
        entry = {"baseline_median_ms": want,
                 "candidates": [{k: v for k, v in r.items() if k != "_calls"} for r in rows],
                 "matched": None, "n": None, "b_ms": None, "threshold_ms": None, "why": None}
        if want is None:
            entry["why"] = "no class median in baseline.json (fewer than 5 ok probe calls when it was written)"
        elif not hits:
            entry["why"] = "no probe dir's recomputed median reproduces baseline.json's (%d candidates)" % len(rows)
        elif len({r["calls_sha256"] for r in hits}) > 1:
            entry["why"] = "ambiguous: %s all reproduce baseline.json's median" % ", ".join(r["dir"] for r in hits)
        else:
            h = hits[0]
            pooled = h["_calls"]
            entry.update(matched=h["dir"], suffix=h["suffix"], n=len(pooled))
            matched.append((cls, h))
            if len(pooled) < MIN_CALLS:
                entry["why"] = "%d pooled probe calls, fewer than %d" % (len(pooled), MIN_CALLS)
            else:
                b = jitter(pooled, want)
                entry.update(b_ms=round(b, 3), threshold_ms=threshold(b))
        classes[cls] = entry
    # evidence that the matched dirs are the calibration's probe set: baseline.py's other probe-derived fields
    allc = [c for _, h in matched for c in h["_calls"]]
    meds = {cls: bmed[cls] for cls, _ in matched}
    gmed = holds.median([holds.added_ms(c) for c in allc]) if allc else None
    exc, _ = holds.excess_ms([c for c in allc if c.get("class") in meds], meds, gmed)
    exc_p95 = holds.percentile(exc, 95)
    check = {"classes_matched": len(matched), "classes_in_baseline": len(bmed),
             "global_median_ms": {"baseline": base.get("global_median_ms"), "recomputed": gmed},
             "excess_p95_ms": {"baseline": base.get("excess_p95_ms"), "recomputed": exc_p95}}
    check["reproduced"] = (len(matched) == len(bmed) and gmed is not None and exc_p95 is not None
                           and abs(gmed - (base.get("global_median_ms") or 0)) <= MATCH_MS
                           and abs(exc_p95 - (base.get("excess_p95_ms") or 0)) <= MATCH_MS)
    return {"baseline": {"file": "N1/baseline.json", "sha256": _sha(bp)},
            "generations": sorted({h["suffix"] or "(unsuffixed)" for _, h in matched}),
            "check": check, "classes": classes}


def build(runs, points=POINTS, arms=ARMS):
    """(provenance, table): table {point: {arm: {class: ms or None}}} for every point and arm with a baseline."""
    prov = {"rule": RULE, "floor_ms": FLOOR_MS, "cap_ms": CAP_MS, "k_b": K_B, "min_calls": MIN_CALLS, "source": SOURCE, "points": {}}
    table = {}
    for p in points:
        for a in arms:
            t = arm_table(os.path.join(runs, p, a))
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
    a = ap.parse_args(argv)
    prov, table = build(a.runs, a.points.split(","), a.arms.split(","))
    if not table:
        print("make_thresholds.py: no N1/baseline.json under %s" % a.runs, file=sys.stderr)
        return 1
    with open(a.out, "w") as f:
        json.dump(prov, f, indent=1, sort_keys=True)
        f.write("\n")
    if a.predictions:
        with open(a.predictions) as f:
            pred = json.load(f)
        pred["n1_thresholds"] = table
        rel = os.path.relpath(os.path.abspath(a.out), os.path.dirname(os.path.abspath(a.predictions)))
        pred["n1_thresholds_source"] = {"file": rel, "sha256": _sha(a.out), "rule": RULE, "floor_ms": FLOOR_MS,
                                        "cap_ms": CAP_MS, "k_b": K_B, "min_calls": MIN_CALLS}
        with open(a.predictions, "w") as f:
            json.dump(pred, f, indent=1, ensure_ascii=False)
            f.write("\n")
    n = sum(1 for p in table.values() for t in p.values() for v in t.values() if v is not None)
    tot = sum(len(t) for p in table.values() for t in p.values())
    print("make_thresholds.py: %d of %d class thresholds computed (%s)" % (n, tot, a.out))
    for p, arms in prov["points"].items():
        for arm, t in arms.items():
            if not t["check"]["reproduced"]:
                print("make_thresholds.py: %s/%s: the matched probe dirs do not reproduce baseline.json's global "
                      "median and B (%s)" % (p, arm, json.dumps(t["check"])), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
