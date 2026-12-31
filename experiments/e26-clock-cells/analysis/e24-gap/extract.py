#!/usr/bin/env python3
"""Per-rung extraction for the E24 gap analysis (experiments/e26-clock-cells/analysis/e24-gap/NOTE.md). Stdlib only.

  python3 extract.py RAW_DIR OUT_JSON

RAW_DIR is E24's pulled raw tree (runs/<point>/<arm>/N<n>[-tag]/ and chain/, e.g. /tmp/kagenti/e24v2/raw). Reads every
rung the sealed verdicts counted (chain/<CELL>-<ARM>-seeds.json) plus E24's information rungs (resident N256-512-info,
the two power-test rungs), and writes one JSON list, one entry per rung record, with what analyze.py needs. Reuses
E24's analysis code (experiments/e24-density-model/analysis: judge, rule, results_tables) by path.
"""
import glob
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
E24 = os.path.normpath(os.path.join(HERE, "..", "..", "..", "e24-density-model"))
sys.path.insert(0, os.path.join(E24, "analysis"))
import judge  # noqa: E402
import results_tables as T  # noqa: E402
import rule  # noqa: E402
from _e15 import holds  # noqa: E402

BASE_KHZ = 2400000  # cpu0 base_frequency on the rig (E24 REPORT, Terms: aperf/mperf x 2400 MHz)
LIB_E15 = os.path.normpath(os.path.join(E24, "..", "e15-session-density", "commands", "library.json"))
LIB_PIN = os.path.join(E24, "library", "library-pin2700.json")
INFO = [("A", "e24-resident", n, "default/e24-resident/N%d-info" % n) for n in (256, 320, 384, 448, 512)] + [
    ("B", "e24-resident", 256, "default/e24-resident/N256-pwr"), ("C", "e24-sbx", 1024, "lowduty/e24-sbx/N1024-pwr")]
PWR_TSV = {"default/e24-resident/N256-pwr": "A-resident-256", "lowduty/e24-sbx/N1024-pwr": "C-sbx-1024"}


def cpu_share(lib_path):
    """{class: sum cpu_ms / sum run_ms} over the class's invocations (unweighted): the CPU share of a planned ms."""
    with open(lib_path) as fh:
        lib = json.load(fh)
    out = {}
    for cls, invs in lib["classes"].items():
        run = sum(i.get("run_ms", 0) for i in invs)
        cpu = sum(i.get("cpu_ms", 0) for i in invs)
        out[cls] = min(1.0, cpu / run) if run else 0.0
    return out


SHARES = {"e15": cpu_share(LIB_E15), "pin": cpu_share(LIB_PIN)}


def window_samples(samples, params):
    lo, hi = params["warmup_s"], params["warmup_s"] + params["window_s"]
    return [s for s in samples if lo <= s.get("t", -1e9) <= hi]


def rate(ws, key):
    xs = [s for s in ws if key in s]
    if len(xs) < 2:
        return None
    return (xs[-1][key] - xs[0][key]) / 1e6 / (xs[-1]["t"] - xs[0]["t"])


def mean(ws, key):
    v = [s[key] for s in ws if s.get(key) is not None]
    return statistics.fmean(v) if v else None


def info_turbostat(d):
    """Mean of turbostat's '-' summary rows (Busy%, Bzy_MHz, C1%, C1E%, C6%): the whole file, no time filter."""
    p = os.path.join(d, "turbostat.txt")
    if not os.path.exists(p):
        return None
    rows, hdr = [], None
    for line in open(p):
        f = line.split()
        if f and f[0] == "Core":
            hdr = f
        elif hdr and len(f) >= 7 and f[0] == "-":
            rows.append(dict(zip(hdr, f)))
    if not rows:
        return None
    g = lambda k: statistics.fmean(float(r[k]) for r in rows if k in r)  # noqa: E731
    return {"src": "turbostat.txt (all snapshots)", "busy_pct": g("Busy%"), "bzy_mhz": g("Bzy_MHz"),
            "c1_pct": g("C1%"), "c1e_pct": g("C1E%"), "c6_pct": g("C6%"), "snapshots": len(rows)}


def pwr_turbostat(raw, rel, samples, params):
    p = os.path.join(raw, "chain", "pwr", PWR_TSV[rel] + ".turbostat.tsv")
    s0 = next(s for s in samples if "ts" in s and "t" in s)
    lo = s0["ts"] - s0["t"] + params["warmup_s"]
    hi = lo + params["window_s"]
    rows = []
    with open(p) as fh:
        hdr = fh.readline().split()
        for line in fh:
            f = line.split()
            if len(f) == len(hdr) and f[0] != "Time_Of_Day_Seconds" and lo <= float(f[0]) <= hi:
                rows.append(dict(zip(hdr, map(float, f))))
    g = lambda k: statistics.fmean(r[k] for r in rows)  # noqa: E731
    return {"src": "chain/pwr/%s.turbostat.tsv (window rows)" % PWR_TSV[rel], "busy_pct": g("Busy%"),
            "bzy_mhz": g("Bzy_MHz"), "c1_pct": g("CPU%c1"), "c1e_pct": None, "c6_pct": g("CPU%c6"),
            "pkg_watt": g("PkgWatt"), "irq_per_s": g("IRQ") / 5.0, "snapshots": len(rows)}


def rung(raw, cell, arm, n, seed, rel, counted, holds_v):
    runs = os.path.join(raw, "runs")
    d = os.path.join(runs, rel)
    params = judge._read_json(os.path.join(d, "params.json"))
    base = judge._read_json(judge._baseline_path(d, params))
    calls = judge._read_jsonl(os.path.join(d, "calls.jsonl"))
    samples = judge._read_jsonl(judge._samples_path(d))
    record = judge._read_json(os.path.join(d, "record.json"))
    vpath = os.path.join(d, judge.VERDICT)
    verdict = judge._read_json(vpath) if os.path.exists(vpath) else {}
    shares = SHARES["pin" if "pin2700" in params.get("library", "") else "e15"]
    win = [c for c in calls if c.get("in_window")]
    ok = holds.window_ok_calls(calls)
    longs = [(c.get("class"), round(rule.slowdown(c, base), 5),
              round(holds.added_ms(c) - rule._m_class(c, base), 1)) for c in rule.long_calls_of(calls)]
    short = [holds.added_ms(c) - rule._m_class(c, base) for c in ok if c["planned_dur_ms"] < rule.LONG_MS]
    ws = window_samples(samples, params)
    clk = T.window_clock(d, BASE_KHZ)
    rules = (verdict.get("rule") or {}).get("rules") or {}
    out = {
        "cell": cell, "arm": arm, "n": n, "seed": seed, "dir": "runs/" + rel, "counted": counted, "holds": holds_v,
        "nontail_fail": [r for r in T.NONTAIL_RULES if rules.get(r) is False],
        "window_s": params["window_s"], "calls_window": len(win), "calls_ok": len(ok),
        "slice_cores": rate(ws, "slice_cpu_usec"), "e15_cores": rate(ws, "e15_cpu_usec"),
        "planned_work_core_s": sum(c["planned_dur_ms"] * shares.get(c.get("class"), 0.0) for c in ok) / 1000.0,
        "planned_ms": sum(c["planned_dur_ms"] for c in ok) / 1000.0,
        "traces": sorted({c.get("trace") for c in win}),
        "longs": longs, "short_p95_ms": holds.percentile(short, 95),
        "busy_mhz": clk["mhz"] if clk else None, "host_cpu": mean(ws, "host_cpu_busy_pct"),
        "occ_lo": mean(ws, "core_occ_lo"), "occ_hi": mean(ws, "core_occ_hi"),
        "psi": mean(ws, "psi_cpu_some_avg10"), "distinct_trace_share": record.get("distinct_trace_share"),
        "replayed_duty_median": (record.get("replayed_duty") or {}).get("median"),
    }
    out["turbostat"] = pwr_turbostat(raw, rel, samples, params) if rel in PWR_TSV else info_turbostat(d)
    return out


def main(raw, out_path):
    jobs = []
    for p in sorted(glob.glob(os.path.join(raw, "chain", "*-seeds.json"))):
        cell, arm = os.path.basename(p)[:-len("-seeds.json")].split("-", 1)
        s = json.load(open(p))
        for r in s["rungs"]:
            for sd in r["seeds"]:
                rel = sd["dir"].split("/srv/e15/runs/", 1)[1]
                jobs.append((cell, arm, r["n"], sd["seed"], rel, True, sd["holds"]))
    jobs += [(c, a, n, 1, rel, False, None) for c, a, n, rel in INFO]
    out = []
    for j in jobs:
        print("extract", j[4], file=sys.stderr)
        out.append(rung(raw, *j))
    with open(out_path, "w") as fh:
        json.dump(out, fh)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
