"""infolib.py -- the JSON reads of experiments/e24-density-model/rig/info.sh (the information rungs), and chain.sh's
cell A′ clock check. Stdlib only.

  python3 infolib.py origin SAMPLES LAUNCH
      -> the rung's own start time, sample.sh's ORIGIN_EPOCH (the epoch rung.sh takes just before it execs the driver,
         and from which it starts perfsample.sh): the first sample's ts - t (ts - t_launch once rung.sh has re-based t
         onto the driver's t0 at the rung's end: t_launch is the t from ORIGIN_EPOCH). Exit 1 while SAMPLES has no
         parseable first line, or when that sample is older than LAUNCH (info.sh's epoch just before it started
         rung.sh: an old rung dir that rung.sh has not moved aside yet).
  python3 infolib.py clock DIR BASE_KHZ PIN_KHZ OUT
      -> chain.sh's clock check on one cell A′ rung (SPEC §6, revised 2026-12-22): the busy clock in MHz is the mean
         aperf_mperf of DIR's perf.jsonl rows inside the measured window x BASE_KHZ (cpu0's base_frequency) / 1000. The
         window is [origin + warmup_s, origin + warmup_s + window_s] (origin as above, warmup_s and window_s from DIR's
         params.json: a drift repeat's doubled warm-up is its own); a row is inside when its whole sample, [t0, t0 +
         secs], is (t0 is perfsample.sh's whole-second date +%s, so the start is compared floored). Writes OUT
         (clock_mhz, pin_mhz, floor_mhz, below, rows, aperf_mperf_mean, base_khz, origin, window, dir) and prints
         "CLOCK_MHZ ok" or "CLOCK_MHZ low" (below 0.98 x PIN_KHZ / 1000). Exit 1, with no OUT, when DIR has no
         samples.jsonl first line, no warmup_s or window_s, or no perf.jsonl row with an aperf_mperf inside the window
         (fails closed).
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


def origin(samples):
    """sample.sh's ORIGIN_EPOCH from SAMPLES' first line (ts - t_launch when rung.sh re-based it, else ts - t), and that
    line's ts; None without a parseable first line."""
    try:
        with open(samples) as f:
            first = json.loads(f.readline())
        ts = float(first["ts"])
        t = float(first["t_launch"] if first.get("t_launch") is not None else first["t"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return round(ts - t, 3), ts


def cmd_origin(samples, launch):
    o = origin(samples)
    if o is None or o[1] < float(launch):
        sys.exit(1)
    print(repr(o[0]))


CLOCK_FLOOR = 0.98  # SPEC §6: below 98% of the pin, the cell halts


def cmd_clock(d, base_khz, pin_khz, out):
    o = origin(os.path.join(d, "samples.jsonl"))
    if o is None:
        sys.exit("infolib: no samples.jsonl first line in %s: no window origin" % d)
    params = load(os.path.join(d, "params.json"))
    wu, win = params.get("warmup_s"), params.get("window_s")
    if not isinstance(wu, (int, float)) or not isinstance(win, (int, float)):
        sys.exit("infolib: no warmup_s or window_s in %s/params.json: no window" % d)
    start, end = o[0] + wu, o[0] + wu + win
    ratios = []
    for r in jsonl(os.path.join(d, "perf.jsonl")):
        try:
            t0, secs, am = float(r["t0"]), float(r["secs"]), r.get("aperf_mperf")
        except (KeyError, TypeError, ValueError):
            continue
        if am is not None and t0 >= math.floor(start) and t0 + secs <= end:
            ratios.append(float(am))
    if not ratios:
        sys.exit("infolib: no perf.jsonl row with an aperf_mperf inside the window [%.3f, %.3f] in %s"
                 % (start, end, d))
    am = mean(ratios)
    mhz, pin_mhz = am * float(base_khz) / 1000.0, float(pin_khz) / 1000.0
    floor_mhz = CLOCK_FLOOR * pin_mhz
    res = {"dir": d, "clock_mhz": mhz, "pin_mhz": pin_mhz, "floor_mhz": floor_mhz, "below": mhz < floor_mhz,
           "rows": len(ratios), "aperf_mperf_mean": am, "base_khz": int(base_khz), "origin": o[0],
           "window": [start, end]}
    with open(out, "w") as f:
        json.dump(res, f, indent=2)
        f.write("\n")
    print("%.1f %s" % (mhz, "low" if res["below"] else "ok"))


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


CMDS = {"origin": cmd_origin, "clock": cmd_clock, "turbostat": cmd_turbostat, "row": cmd_row}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        sys.exit("usage: infolib.py %s ..." % "|".join(CMDS))
    CMDS[sys.argv[1]](*sys.argv[2:])
