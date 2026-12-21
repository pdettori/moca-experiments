"""infolib.py -- the JSON reads of experiments/e24-density-model/rig/info.sh (the information rungs). Stdlib only.

  python3 infolib.py origin SAMPLES LAUNCH
      -> the rung's own start time, sample.sh's ORIGIN_EPOCH (the epoch rung.sh takes just before it execs the driver,
         and from which it starts perfsample.sh): the first sample's ts - t. Exit 1 while SAMPLES has no parseable first
         line, or when that sample is older than LAUNCH (info.sh's epoch just before it started rung.sh: an old rung
         dir that rung.sh has not moved aside yet).
  python3 infolib.py turbostat FILE
      -> "C6 BZY": the mean C6% and Bzy_MHz over turbostat's summary rows (CPU "-"), each "null" when no row has it.
  python3 infolib.py row DIR N
      -> info.jsonl's line for the rung in DIR: n, dir, holds and worst_tail_p95 (judge.py's e24-verdict.json), the
         window's host_cpu_mean, core_occ_lo_mean and psi_cpu_p95 (label.py's evidence: warmup_s <= t <= warmup_s +
         window_s), aperf_mperf_mean (perf.jsonl), calls_completed_per_s (in-window ok calls / window_s) and
         c6_pct_mean, bzy_mhz_mean (turbostat.txt). A missing input is null, never 0.

label.py and E15's holds.py are E24's analysis/ (beside rig/, in the repo and in the rig's staged src/e24).
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis"))

import label as label_mod  # noqa: E402
from _e15 import holds  # noqa: E402


def jsonl(path):
    """The parseable lines of a JSONL file (a cut last line is skipped); [] when it does not exist."""
    out = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def mean(values):
    return None if not values else math.fsum(values) / len(values)


def cmd_origin(samples, launch):
    try:
        with open(samples) as f:
            first = json.loads(f.readline())
        ts, t = float(first["ts"]), float(first["t"])
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit(1)
    if ts < float(launch):
        sys.exit(1)
    print(repr(round(ts - t, 3)))


def turbostat(path):
    """(c6_pct_mean, bzy_mhz_mean) over the summary rows (CPU "-") of turbostat's output; each None without data."""
    c6, bzy, cols = [], [], None
    try:
        lines = open(path).read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        f = line.split()
        if "Busy%" in f:
            cols = f
            continue
        if not cols or "CPU" not in cols or len(f) <= cols.index("CPU") or f[cols.index("CPU")] != "-":
            continue
        row = dict(zip(cols, f))
        for key, acc in (("C6%", c6), ("Bzy_MHz", bzy)):
            try:
                acc.append(float(row[key]))
            except (KeyError, ValueError):
                pass
    return mean(c6), mean(bzy)


def cmd_turbostat(path):
    print(" ".join("null" if v is None else repr(v) for v in turbostat(path)))


def cmd_row(d, n):
    verdict = load(os.path.join(d, "e24-verdict.json"))
    params = load(os.path.join(d, "params.json"))
    samples = jsonl(os.path.join(d, "samples.jsonl"))
    ev = {}
    if isinstance(params.get("warmup_s"), (int, float)) and isinstance(params.get("window_s"), (int, float)):
        ev = label_mod.label(load(os.path.join(d, "record.json")), params, samples)["evidence"]
    window_s = params.get("window_s")
    ok = holds.window_ok_calls(jsonl(os.path.join(d, "calls.jsonl")))
    perf = [r["aperf_mperf"] for r in jsonl(os.path.join(d, "perf.jsonl")) if r.get("aperf_mperf") is not None]
    c6, bzy = turbostat(os.path.join(d, "turbostat.txt"))
    row = {"n": int(n), "dir": d, "holds": verdict.get("holds"),
           "worst_tail_p95": (verdict.get("rule") or {}).get("worst_tail_p95"),
           "host_cpu_mean": ev.get("host_cpu_mean"), "core_occ_lo_mean": ev.get("core_occ_lo_mean"),
           "psi_cpu_p95": ev.get("psi_cpu_p95"), "aperf_mperf_mean": mean(perf),
           "calls_completed_per_s": len(ok) / float(window_s) if window_s else None,
           "c6_pct_mean": c6, "bzy_mhz_mean": bzy}
    print(json.dumps(row, separators=(", ", ": ")))


CMDS = {"origin": cmd_origin, "turbostat": cmd_turbostat, "row": cmd_row}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        sys.exit("usage: infolib.py %s ..." % "|".join(CMDS))
    CMDS[sys.argv[1]](*sys.argv[2:])
