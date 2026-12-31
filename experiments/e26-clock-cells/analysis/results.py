#!/usr/bin/env python3
"""E26's results report (SPEC §9, §11): RESULTS.md and one figure per ladder part, from the rung dirs.

  python3 results.py RUNS OUT_DIR [--predictions PRED] [--base-khz KHZ]

RUNS is E15's rig layout <point>/<arm>/N<n>[-TAG][-w2|-repeat][-s<seed>]/ (verdict.py's, chain.sh's tags). Every reading
is SPEC §4.1's session-cluster reading through Task 1's and Task 2's code (verdict.collect, cluster.n_star_interval,
cluster.equivalence, verdict.ladder_range); the per-rung host figures are E24's (results_tables.rung_row,
window_clock), the C-state shares Task 5's (cstates.residency). E24's code is loaded by path (_e24.py), not copied.

measure(RUNS) gives the measured dict that check_predictions.score_part scores; main() writes OUT_DIR/RESULTS.md:

  Sealed figures      the lead table, sealed parts only (SPEC §11): per part and arm the N_max range with its rule,
                      clock and host shape, N* with its interval, the labelled rung and label, and at the boundary
                      (the labelled rung, else the top rung run) busy clock, core occupancy, host CPU, MemAvailable;
                      for X1 and X2 (fixed rungs, never an N_max: SPEC §2) the reading per rung
  Unsealed readings   the same table for the parts whose seal flag is false, every row marked UNSEALED
  Scorecard           M, the hand-written set, T, H, X1, X2 (check_predictions.scorecard: unsealed units refused)
  Capacity            calls/s and work-core-seconds per second at each N_max end and at N* (SPEC §9)
  CPU                 per rung: the arm's cgroup CPU per completed call and per session-second, the e26-host
                      commands' (e15-host.slice), the guest share of the VM processes' CPU (a ratio, ruling R18) and
                      the per-thread sampler's own CPU (SPEC §9)
  p95 added latency per class, ms; Rungs (every rung, with E24's per-seed verdict and the call bootstrap as
  information); Information: the all-core anchor's re-judging of cell A's and D's resident rungs (SPEC §11)
  Figures             fig-<PART>.png (matplotlib, figures only: skipped with a note when it is not installed)

Every table with an e24-resident row is followed by RESIDENT_NOTE (SPEC §2).
"""
import argparse
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_predictions as CP  # noqa: E402
import cluster  # noqa: E402
import cstates  # noqa: E402
import verdict as V  # noqa: E402
from _e24 import holds, judge, results_tables as T, rule  # noqa: E402

sys.path.insert(0, os.path.join(HERE, "..", "rig"))
import chain26  # noqa: E402  (the manipulation check's states and limit, as the chain applies them)

BASE_KHZ = 2400000  # cpu0's base_frequency on the rig (E24's REPORT: aperf/mperf x 2400 MHz)
E24_A_LADDER = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]  # E24's cell A ladder (untagged dirs)
ANCHOR_BASELINE = os.path.join("anchor", "e24-resident", "N1", "baseline.json")
# the libraries the rig replays: E24's sync.sh stages E15's results/metal/library.json as the rig's
# src/e15/commands/library.json (the repo's commands/library.json is a different file), and planned.py uses it too
LIB = {"e15": os.path.normpath(os.path.join(HERE, "..", "..", "e15-session-density", "results", "metal",
                                            "library.json")),
       "pin": os.path.normpath(os.path.join(HERE, "..", "..", "e24-density-model", "library", "library-pin2700.json"))}
ANCHOR_SETS = {"TA": CP.PARTS["TA"], "D": CP.PARTS["D"],
               "E24 A": {"clock": "shipped", "host": "full", "ladder": E24_A_LADDER}}
RESIDENT = "e24-resident"
RESIDENT_NOTE = ("e24-resident is E24's `resident-inf` arm: lease level 1, every process killed after each command "
                 "(SPEC §2); its figures are not those of a sandbox that keeps its processes.")
SEALED_TITLE = "Sealed figures"
UNSEALED_TITLE = "Unsealed readings (labelled UNSEALED: not results)"
SCORE_TITLE = "Scorecard"
CAPACITY_TITLE = "Capacity at N_max and N* (SPEC §9)"
CLASS_TITLE = "p95 added latency per class, ms (SPEC §9)"
CPU_TITLE = "CPU per completed call and per session-second (SPEC §9)"
RUNGS_TITLE = "Rungs"
METHOD_TITLE = "How to read this report"
INFO_PREFIX = "Information (not sealed): "
ANCHOR_TITLE = INFO_PREFIX + "cell A's and D's rungs re-judged against the all-core anchor"
FIG_TITLE = "Figures"
FIG_PARTS = ("TA", "TC", "H", "D", "Cp")
ARM_COLOR = {"e24-resident": "#2a78d6", "e24-sbx": "#eb6834", "e24-lease": "#1baf7a", "e26-host": "#8a5cd1"}
INK2, MUTED, GRID, SURFACE = "#52514e", "#898781", "#e1e0d9", "#fcfcfb"


def f(x, spec="%.2f"):
    return "-" if x is None else spec % x


def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


# --- the measured readings -------------------------------------------------------------------------------------------

def cpu_shares(params):
    """{class: sum cpu_ms / sum run_ms} over the library's invocations: the CPU share of a planned ms (the E24 gap
    analysis's method, e24-gap/extract.py cpu_share). params: the rung's params.json; the repo's copy of the library
    it names is read (the pinned library when the path names pin2700, else E15's metal one), and its sha256 must be
    params.json's library_sha256 (ValueError otherwise: the capacity would be read from another library)."""
    path = LIB["pin" if "pin2700" in (params.get("library") or "") else "e15"]
    want = params.get("library_sha256")
    got = CP.sha256(path)
    if want != got:
        raise ValueError("params.json library_sha256 %r is not %s's %s: the work-core-seconds need the library the "
                         "rung replayed" % (want, os.path.relpath(path, os.path.join(HERE, "..", "..")), got))
    with open(path) as fh:
        lib = json.load(fh)
    out = {}
    for cls, invs in lib["classes"].items():
        run = sum(i.get("run_ms", 0) for i in invs)
        out[cls] = min(1.0, sum(i.get("cpu_ms", 0) for i in invs) / run) if run else 0.0
    return out


def _perf_window(d):
    """perf.jsonl's rows whose whole sample lies in the window (results_tables.window_clock's rule)."""
    try:
        params = judge._read_json(os.path.join(d, "params.json"))
        samples = judge._read_jsonl(judge._samples_path(d))
        first = samples[0]
        origin = float(first["ts"]) - float(first["t_launch"] if first.get("t_launch") is not None else first["t"])
        start = origin + params["warmup_s"]
        end = start + params["window_s"]
        rows = judge._read_jsonl(os.path.join(d, "perf.jsonl"))
    except (judge.RigError, OSError, ValueError, KeyError, TypeError, IndexError):
        return []
    out = []
    for r in rows:
        try:
            if float(r["t0"]) >= math.floor(start) and float(r["t0"]) + float(r["secs"]) <= end:
                out.append(r)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _perf_mean(rows, key):
    v = [float(r[key]) for r in rows if r.get(key) is not None]
    return sum(v) / len(v) if v else None


def _capacity(calls, params, shares):
    """(calls/s, work-core-seconds per second) of one seed: the window's completed (in-window ok) calls, and the
    library's CPU of their planned time (SPEC §9)."""
    ok = holds.window_ok_calls(calls)
    win = float(params.get("window_s") or 0)
    if not win:
        return None, None
    work = sum(c["planned_dur_ms"] * shares.get(c.get("class"), 0.0) for c in ok) / 1000.0
    return len(ok) / win, work / win


CPU_KEYS = ("cores", "per_call_s", "per_session_s", "cmd_cores", "cmd_per_call_s", "guest_share", "sampler_s")


def counter_s(rows, key):
    """Seconds of CPU from a cumulative cgroup usage_usec column over rows (in order): the first number is the
    baseline, each later step adds its rise; a drop, or a number after a gap (null or missing: the cgroup was not
    there), is the counter restarting (systemd removed and recreated the cgroup), so it adds the new value. None when
    no row has a number."""
    tot, prev, started, seen = 0.0, None, False, False
    for r in rows:
        v = r.get(key)
        num = isinstance(v, (int, float)) and not isinstance(v, bool)
        seen = seen or num
        if not started:
            started, prev = True, v if num else None
            continue
        if not num:
            prev = None
            continue
        tot += v - prev if prev is not None and v >= prev else v
        prev = v
    return tot / 1e6 if seen else None


def _cpu_split(d, n, params, calls):
    """SPEC §9's CPU figures of one seed: the arm's cgroup CPU over the window (the worker slice, e15-vms.slice:
    the worker and its VMs; for e26-host also e15-host.slice, its commands' scopes) as cores, per completed call and
    per session-second; the commands' share alone (e26-host); the guest share of the VM processes' CPU
    (cstates.thread_split: a ratio only, ruling R18); the sampler's own CPU (threadcpu.sh, cumulative)."""
    out = dict.fromkeys(CPU_KEYS)
    try:
        samples = judge._read_jsonl(judge._samples_path(d))
        lo, hi = params["warmup_s"], params["warmup_s"] + params["window_s"]
        rows = [x for x in samples if x.get("t") is not None and lo <= float(x["t"]) <= hi]
    except (judge.RigError, OSError, ValueError, KeyError, TypeError):
        rows = []
    span = float(rows[-1]["t"]) - float(rows[0]["t"]) if len(rows) >= 2 else 0.0
    ok = len(holds.window_ok_calls(calls))
    win = float(params.get("window_s") or 0)
    if span > 0:
        arm, cmd = counter_s(rows, "slice_cpu_usec"), counter_s(rows, "host_slice_cpu_usec")
        if arm is not None or cmd is not None:
            out["cores"] = ((arm or 0.0) + (cmd or 0.0)) / span
            out["per_session_s"] = out["cores"] / n if n else None
            out["per_call_s"] = out["cores"] * win / ok if ok else None
        if cmd is not None:
            out["cmd_cores"] = cmd / span
            out["cmd_per_call_s"] = out["cmd_cores"] * win / ok if ok else None
    tc = os.path.join(d, "threadcpu.jsonl")
    if os.path.isfile(tc):
        try:
            ts = cstates.thread_split(tc)
        except (OSError, ValueError, KeyError, TypeError):
            ts = {}
        g, v = ts.get("guest_s"), ts.get("vmm_s")
        out["guest_share"] = g / (g + v) if g is not None and v is not None and g + v > 0 else None
        out["sampler_s"] = ts.get("sampler_s")
    return out


def rung_summary(runs, n, rd, base_khz):
    """One rung's figures from verdict.collect's reading rd (its counted dirs pooled)."""
    dirs = rd.get("dirs") or []
    seed_calls, _, _ = V.rung_inputs(dirs)
    cl = rd.get("cluster") or {}
    rows, e24, clocks, perf, caps, cpus = [], [], [], [], [], []
    for d in dirs:
        v = judge._read_json(os.path.join(d, judge.VERDICT))
        lab = v.get("label")
        lab = lab.get("label") if isinstance(lab, dict) else lab
        seed = V._seed_of(d)
        e24.append({"seed": seed, "holds": v.get("holds"), "label": None if v.get("holds") else lab})
        rows.append(T.rung_row(runs, n, {"dir": d, "seed": seed, "holds": v.get("holds"), "label": lab}))
        c = T.window_clock(d, base_khz)
        clocks.append(c["mhz"] if c else None)
        perf.append(_perf_window(d))
        params = judge._read_json(os.path.join(d, "params.json"))
        caps.append(_capacity(seed_calls[seed], params, cpu_shares(params)))
        cpus.append(_cpu_split(d, n, params, seed_calls[seed]))
    ok = [c for s in sorted(seed_calls) for c in holds.window_ok_calls(seed_calls[s])]
    by = {}
    for c in ok:
        by.setdefault(c.get("class"), []).append(holds.added_ms(c))
    sub = [holds.added_ms(c) for c in ok if c["planned_dur_ms"] < rule.LONG_MS]
    mems = [(r.get("mem") or {}).get("session_mib_per_session") for r in rows]
    fails = [x["label"] for x in e24 if x["holds"] is False and x["label"]]
    lab, how = (max(fails, key=fails.count), "E24 verdict") if fails else (None, None)
    if lab is None and rd["reading"] == V.FAIL:
        lab = rung_label(dirs)
        how = "label.py" if lab else None
    return {
        "n": n, "reading": rd["reading"], "seeds": rd["seeds"], "dirs": [os.path.relpath(d, runs) for d in dirs],
        "group": cl.get("group"), "p95": cl.get("p95"), "lo": cl.get("lo"), "hi": cl.get("hi"),
        "call_lo": cl.get("call_lo"), "call_hi": cl.get("call_hi"), "clusters": cl.get("clusters"),
        "nontail_fail_seeds": rd.get("nontail_fail_seeds"), "e24": e24,
        "label": lab, "label_source": how,
        "host_cpu": _med([r["host_cpu"] for r in rows]), "occ_lo": _med([r["occ_lo"] for r in rows]),
        "occ_hi": _med([r["occ_hi"] for r in rows]), "psi_p95": _med([r["psi_p95"] for r in rows]),
        "mem_avail_min_mib": min([r["mem_avail_min_mib"] for r in rows if r["mem_avail_min_mib"] is not None],
                                 default=None),
        "mem_mib_per_session": _med(mems), "busy_mhz": _med(clocks),
        "llc_misses_per_s": _med([_perf_mean(p, "llc_misses_per_s") for p in perf]),
        "mem_read_mib_s": _med([_perf_mean(p, "mem_read_mib_s") for p in perf]),
        "calls_s": _mean([c[0] for c in caps]), "work_cores": _mean([c[1] for c in caps]),
        "cpu": {k: _mean([c[k] for c in cpus]) for k in CPU_KEYS},
        "class_p95_ms": {k: holds.percentile(v, 95) for k, v in by.items()},
        "subsec_p95_ms": holds.percentile(sub, 95) if sub else None,
    }


def rung_label(dirs):
    """Ruling R27: E24 §4.2's label computed on the rung's own seeds (E24's label.label on each seed's record, params
    and samples), the mode (ties: the first seed's); for a rung the session-cluster reading fails where no seed's E24
    verdict failed, so no verdict carries a label. None when no seed can be read."""
    got = []
    for d in dirs:
        try:
            rec = judge._read_json(os.path.join(d, "record.json"))
            params = judge._read_json(os.path.join(d, "params.json"))
            samples = judge._read_jsonl(judge._samples_path(d))
            got.append(T.label_mod.label(rec, params, samples)["label"])
        except (judge.RigError, OSError, ValueError, KeyError, TypeError):
            continue
    got = [x for x in got if x]
    return max(got, key=got.count) if got else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _interp(rd, x, key):
    """key at N = x, linear in N between the two rungs that bracket it (as N* is)."""
    ns = sorted(n for n in rd if rd[n].get(key) is not None)
    for a, b in zip(ns, ns[1:]):
        if a <= x <= b:
            return rd[a][key] + (x - a) / float(b - a) * (rd[b][key] - rd[a][key])
    return rd[x][key] if x in rd else None


def capacity(readings, rng, ns):
    out = {}
    for k, n in (("n_max_lo", rng.get("lo")), ("n_max_hi", rng.get("hi"))):
        if n is not None and n in readings:
            out[k] = {"n": n, "calls_s": readings[n]["calls_s"], "work_cores": readings[n]["work_cores"]}
    if ns.get("n") is not None:
        out["n_star"] = {"n": ns["n"], "calls_s": _interp(readings, ns["n"], "calls_s"),
                         "work_cores": _interp(readings, ns["n"], "work_cores")}
    return out


def _collect(spec, arm, runs, ladder, errors, key):
    out_dir = os.path.join(runs, spec["point"], arm)
    if not os.path.isdir(out_dir):
        return None
    try:
        rd = V.collect(spec["part"], arm, out_dir, ladder, spec["tag"])
    except (judge.RigError, OSError) as e:
        errors.append("%s %s: %s" % (key, arm, e))
        return None
    return {n: r for n, r in rd.items() if r.get("seeds")}


def measure(runs, base_khz=BASE_KHZ):
    """The measured dict check_predictions scores: {"ladders": {PART: {ARM: {"readings", "range", "n_star", "label",
    "capacity"}}}, "fixed": {X1off|X1on|X2base|X2deep|X2shallow: {ARM: {N: rung_summary}}}, "T_eq": {"A"|"C": {N:
    [equivalence per pair]}}, "x2": {"manip", "exit_latency_sum_us"}, "anchor", "errors"}."""
    meas = {"runs": runs, "base_khz": base_khz, "ladders": {}, "fixed": {}, "T_eq": {}, "x2": {}, "errors": []}
    inputs = {}
    for key, spec in CP.PARTS.items():
        for arm in spec["arms"]:
            rd = _collect(spec, arm, runs, spec["ladder"], meas["errors"], key)
            if not rd:
                continue
            readings = {n: rung_summary(runs, n, r, base_khz) for n, r in sorted(rd.items())}
            run = {n: V.rung_inputs(r["dirs"])[:2] for n, r in rd.items()}
            inputs[(key, arm)] = {n: x for n, x in run.items() if rd[n].get("cluster")}
            rng = V.ladder_range({n: r["reading"] for n, r in rd.items()})
            # review 5106278081: every run rung, unread ones included, so an unread rung gives N* all None (cluster's
            # n_star_interval) instead of an interpolation across the gap
            ns = cluster.n_star_interval(run)
            lab = readings[rng["labelled"]]["label"] if rng["labelled"] is not None else None
            meas["ladders"].setdefault(key, {})[arm] = {"readings": readings, "range": rng, "n_star": ns,
                                                        "label": lab, "capacity": capacity(readings, rng, ns)}
    for cell, key in (("A", "TA"), ("C", "TC")):
        for n in CP.PARTS[key]["ladder"]:
            rows = []
            for a, b in CP.PAIRS:
                ia, ib = (inputs.get((key, x), {}).get(n) for x in (a, b))
                if ia is None or ib is None:
                    continue
                rows.append(dict(cluster.equivalence(ia, ib), a=a, b=b))
            if rows:
                meas["T_eq"].setdefault(cell, {})[n] = rows
    for key, spec in CP.FIXED.items():
        for arm in spec["arms"]:
            rd = _collect(spec, arm, runs, spec["rungs"], meas["errors"], key)
            if rd:
                meas["fixed"].setdefault(key, {})[arm] = {n: rung_summary(runs, n, r, base_khz)
                                                          for n, r in sorted(rd.items())}
    meas["x2"] = x2_checks(runs, meas["fixed"])
    meas["anchor"] = anchor(runs, inputs, meas["errors"])
    return meas


def x2_checks(runs, fixed):
    """SPEC §6.4's manipulation check per setting over every X2 rung dir of the setting (chain26's states and limit:
    pass when every dir's share is under it), and the largest per-CPU sum of cpuidle's declared exit latencies (us)."""
    manip, ex = {}, None
    for setting, states in (("deep", chain26.DEEP_OFF), ("shallow", chain26.SHALLOW_OFF)):
        dirs, ok = [], True
        for arm, by in sorted((fixed.get("X2" + setting) or {}).items()):
            for n, r in sorted(by.items()):
                for rel in r["dirs"]:
                    d = os.path.join(runs, rel)
                    try:
                        sh = cstates.residency(os.path.join(d, "cpuidle-start.json"),
                                               os.path.join(d, "cpuidle-end.json"))
                        share = sum(sh.get(s, 0.0) for s in states)
                    except (OSError, ValueError, KeyError, TypeError):
                        share = None
                    dirs.append({"dir": rel, "share": share})
                    ok = ok and share is not None and share < chain26.MANIP_MAX
        manip[setting] = {"states": list(states), "max_share": chain26.MANIP_MAX, "dirs": dirs,
                          "pass": (ok if dirs and all(x["share"] is not None for x in dirs) else None)}
    for by in (fixed.get("X2" + s) or {} for s in ("base", "deep", "shallow")):
        for r in (x for arm in by.values() for x in arm.values()):
            for rel in r["dirs"]:
                try:
                    with open(os.path.join(runs, rel, "cpuidle-start.json")) as fh:
                        cpus = json.load(fh)["cpus"]
                except (OSError, ValueError, KeyError):
                    continue
                for c in cpus.values():
                    s = sum(st.get("latency") or 0 for st in (c.get("states") or {}).values())
                    ex = s if ex is None else max(ex, s)
    return {"manip": manip, "exit_latency_sum_us": ex}


def anchor(runs, inputs, errors):
    """SPEC §11 (information only): e24-resident's rungs of T's cell A, of D and of E24's cell A, re-judged on the
    all-core anchor's N = 1 baseline (the session-cluster reading with the anchor's class medians)."""
    p = os.path.join(runs, ANCHOR_BASELINE)
    if not os.path.isfile(p):
        return None
    base = judge._read_json(p)
    sets = [("TA", inputs.get(("TA", RESIDENT)) or {}), ("D", inputs.get(("D", RESIDENT)) or {})]
    e24 = _collect({"point": "default", "part": "A", "tag": None}, RESIDENT, runs, E24_A_LADDER, errors, "E24 A")
    sets.append(("E24 A", {n: V.rung_inputs(r["dirs"])[:2] for n, r in (e24 or {}).items() if r.get("cluster")}))
    rows, ranges = [], {}
    for part, by in sets:
        own, anc = {}, {}
        for n, (seed_calls, b) in sorted(by.items()):
            o, a = cluster.cluster_reading(seed_calls, b), cluster.cluster_reading(seed_calls, base)
            own[n], anc[n] = o["reading"], a["reading"]
            rows.append({"part": part, "arm": RESIDENT, "n": n, "seeds": sorted(seed_calls), "own": o["reading"],
                         "own_p95": o["p95"], "anchor": a["reading"], "anchor_p95": a["p95"], "lo": a["lo"],
                         "hi": a["hi"]})
        if own:
            ranges[part] = {"own": V.ladder_range(own), "anchor": V.ladder_range(anc)}
    return {"baseline": p, "rows": rows, "ranges": ranges}


# --- the report -------------------------------------------------------------------------------------------------------

def table(head, rows, note_resident=True):
    """A markdown table, then RESIDENT_NOTE when a row names e24-resident."""
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(r) + " |" for r in rows]
    if note_resident and any(RESIDENT in " ".join(r) for r in rows):
        out += ["", RESIDENT_NOTE]
    return out + [""]


def conditions(spec):
    return "rule §4.1; %s; %s" % (CP.CLOCK_TEXT[spec["clock"]], CP.HOST_TEXT[spec["host"]])


def fmt_range(rng, ladder):
    lo, hi = rng.get("lo"), rng.get("hi")
    if hi is None:
        txt = "below the ladder (%d)" % ladder[0]
    else:
        txt = ("%s–%d" % ("(no hold)" if lo is None else lo, hi)) if lo != hi else str(hi)
        if rng.get("labelled") is None:
            txt = "≥ " + txt
    return txt


def fmt_nstar(ns):
    if not ns:
        return "-"
    if ns.get("n") is None:
        pt = {">=": "≥ top rung", "<": "< bottom rung"}.get(ns.get("censored"), "unread")
    else:
        pt = "%.0f" % ns["n"]
    iv = "" if ns.get("lo") is None else " [%.0f–%.0f]" % (ns["lo"], ns["hi"])
    cen = "" if ns.get("n") is None or not ns.get("censored") else " (draws censored %s)" % ns["censored"]
    return pt + iv + cen


def fmt_reading(r):
    iv = "" if r.get("lo") is None else " [%.3f–%.3f]" % (r["lo"], r["hi"])
    return "%s %s%s" % (r["reading"], f(r.get("p95"), "%.3f"), iv)


def _boundary(m):
    rd = m["readings"]
    at = m["range"].get("labelled")
    return rd[at] if at is not None else rd[max(rd)]


def lead_rows(meas, keys, mark):
    rows = []
    for key in keys:
        if key in CP.PARTS:
            spec = CP.PARTS[key]
            for arm in spec["arms"]:
                m = (meas["ladders"].get(key) or {}).get(arm)
                if m is None:
                    rows.append([key] + mark + [arm, "not run (%s)" % conditions(spec)] + ["-"] * 7)
                    continue
                b = _boundary(m)
                lab = ("- (censored: no failed rung)" if m["range"].get("labelled") is None else
                       "%d: %s" % (m["range"]["labelled"], m["label"] or "unlabelled"))
                rows.append([key] + mark + [arm, "%s (%s)" % (fmt_range(m["range"], spec["ladder"]), conditions(spec)),
                                            fmt_nstar(m["n_star"]), lab, "N=%d" % b["n"], f(b["busy_mhz"], "%.0f"),
                                            "%s–%s" % (f(b["occ_lo"]), f(b["occ_hi"])), f(b["host_cpu"], "%.1f"),
                                            f(None if b["mem_avail_min_mib"] is None else b["mem_avail_min_mib"] / 1024,
                                              "%.1f")])
        else:
            for fk in [k for k, s in CP.FIXED.items() if s["part"] == key]:
                spec = CP.FIXED[fk]
                for arm in spec["arms"]:
                    by = (meas["fixed"].get(fk) or {}).get(arm) or {}
                    for n in spec["rungs"]:
                        r = by.get(n)
                        cond = "%s: fixed rung, no N_max (%s)" % (spec["title"], conditions(spec))
                        if r is None:
                            rows.append([key] + mark + [arm, "N=%d not run; %s" % (n, cond)] + ["-"] * 7)
                            continue
                        rows.append([key] + mark + [arm, "N=%d: %s; %s" % (n, fmt_reading(r), cond), "-", "-",
                                                    "N=%d" % n, f(r["busy_mhz"], "%.0f"),
                                                    "%s–%s" % (f(r["occ_lo"]), f(r["occ_hi"])),
                                                    f(r["host_cpu"], "%.1f"),
                                                    f(None if r["mem_avail_min_mib"] is None else
                                                      r["mem_avail_min_mib"] / 1024, "%.1f")])
    return rows


LEAD_KEYS = ("TA", "H", "X1", "TC", "X2", "D", "Cp")


def _seal(key):
    return (CP.PARTS.get(key) or {}).get("seal") or next(s["seal"] for s in CP.FIXED.values() if s["part"] == key)


def lead_section(pred, meas, sealed):
    keys = [k for k in LEAD_KEYS if (pred.get(_seal(k)) is True) == sealed]
    head = (["part"] + ([] if sealed else ["seal"]) +
            ["arm", "N_max (rule; clock; host) or the ablation's reading", "N* [95% interval]", "labelled rung: label",
             "at", "busy clock MHz", "core occupancy lo–hi", "host CPU %", "MemAvailable min GiB"])
    if not keys:
        return ["No part is sealed: every reading is in the next section, labelled UNSEALED." if sealed else
                "Every part is sealed.", ""]
    rows = lead_rows(meas, keys, [] if sealed else ["UNSEALED (%s false)"])
    if not sealed:
        rows = [[r[0], r[1] % _seal(r[0])] + r[2:] for r in rows]
    return table(head, rows)


def _unsealed_tag(pred, key):
    return "" if pred.get(_seal(key)) is True else " (unsealed)"


def score_section(card, pred):
    out = []
    for u in CP.UNITS:
        x = card[u]
        out.append("### %s" % u)
        out.append("")
        if "unsealed" in x:
            out += ["not scored: %s is false (unsealed, SPEC §10)" % x["unsealed"], ""]
            continue
        if "invalid" in x:
            out += ["not scored: the predictions file is not valid (%d error(s); first: %s)"
                    % (len(x["invalid"]), x["invalid"][0]), ""]
            continue
        out += SCORERS[u](x, pred)
    return out


def _cell_spec(cell):
    return CP.PARTS.get(cell) or CP.FIXED[cell]


def _sc_m(x, pred):
    rows = []
    for r in x["rows"]:
        cond = conditions(_cell_spec(r["cell"]))
        if "rungs" in r:
            for n, v in sorted(r["rungs"].items()):
                rows.append([r["cell"], r["arm"], "N=%d p95 %s" % (n, f(v["predicted"], "%.3f")),
                             "p95 %s%s" % (f(v["measured"], "%.3f"), "" if v.get("lo") is None else
                                           " [%.3f–%.3f]" % (v["lo"], v["hi"])),
                             "inside" if v.get("inside") else "outside" if v.get("inside") is False else "-",
                             "-", "-", "-", "-", cond])
            continue
        p = r["predicted"] or {}
        rng = p.get("range")
        rows.append([r["cell"], r["arm"], "-" if not rng else "%d–%d" % tuple(rng),
                     "-" if "measured" not in r else fmt_range(r["measured"], CP.PARTS[r["cell"]]["ladder"]),
                     r["score"], f(r.get("n_star_m"), "%.0f") if r.get("n_star_m") is not None else
                     (p.get("censored") or "-"), fmt_nstar(r.get("n_star")),
                     f(r.get("n_star_diff"), "%+.0f"), "%s / %s" % (r.get("label_m") or "-", r.get("label") or "-"),
                     cond])
    return (["M is scored on %s only, never on %s (SPEC §7)." % (", ".join(CP.M_SCORED), ", ".join(x["not_scored_on"])),
             ""] + table(["cell", "arm", "M", "measured", "score", "M N*", "measured N* [95%]", "N* measured − M",
                          "label M / measured", "rule; clock; host"], rows))


def _hand_table(rows, key):
    out = []
    for r in rows:
        p, m = r["predicted"] or {}, r["measured"]
        cond = conditions(CP.PARTS[key])
        if m is None:
            out.append([key, r["arm"], "%d–%d" % tuple(p["range"]), "not run", "-", f(p.get("n_star"), "%.0f"), "-",
                        "-", p.get("label") or "-", "-", cond])
            continue
        out.append([key, r["arm"], "%d–%d" % tuple(p["range"]), fmt_range(m["range"], CP.PARTS[key]["ladder"]),
                    CP.fmt_score(r["range_score"], m["censored"]), f(p.get("n_star"), "%.0f"),
                    fmt_nstar(m["n_star"]), f(r.get("n_star_diff"), "%+.0f"), p.get("label") or "-",
                    "%s (%s)" % (r["label_score"], m["label"] or "-"), cond])
    return table(["part", "arm", "predicted N_max", "measured N_max", "N_max", "predicted N*", "measured N* [95%]",
                  "N* measured − predicted", "predicted label", "label (measured)", "rule; clock; host"], out)


def _sc_eq(x, pred):
    rows = [[str(r["n"]), "%s vs %s" % (r["a"], r["b"]), f(r.get("diff"), "%+.3f"),
             "-" if r.get("lo") is None else "[%+.3f, %+.3f]" % (r["lo"], r["hi"]), r.get("reading") or "not run"]
            for r in x["pairs"]]
    return (["%s: **%s**. δ = %.2f on the difference of pooled worst-group p95, 90%% interval (SPEC §4.2); "
             "inconclusive is not a tie." % (x["claim"], x["outcome"], pred["rule"]["equivalence_delta"]), ""] +
            table(["N", "pair (a vs b)", "a − b", "90% interval", "reading"], rows))


def _sc_t3(x, pred):
    rows = []
    for r in x["arms"]:
        g = r["gap"]
        iv = lambda v: "open" if v is None else "%d" % v  # noqa: E731
        rows.append([r["arm"], "%d [%s–%s]" % (g["n_star"], iv(g["interval"][0]), iv(g["interval"][1])),
                     "[%s–%s]" % (iv(r["window"][0]), iv(r["window"][1])), fmt_nstar(r["n_star"]),
                     {True: "inside", False: "outside", None: "not decided"}[r["inside"]]])
    return (["%s: **%s**." % (x["claim"], x["outcome"]), ""] +
            table(["arm", "gap analysis N* [call bootstrap]", "widened by one step", "measured N* [95%]", ""], rows))


def _sc_h(x, pred):
    rows = [[p["arm"], fmt_nstar(p["host"]), fmt_nstar(p["arm_n_star"]), p["reading"],
             f(None if p["tax"] is None else 100 * p["tax"], "%.0f%%"), p["predicted"] or "-", p["score"]]
            for p in x["pairs"]]
    out = ["H against T's same-week A rungs (SPEC §6.2): **%s**." % x["outcome"], ""]
    out += table(["VM arm", "N*_host [95%]", "N*_arm [95%]", "reading", "tax (share of N*_host)", "predicted", "score"],
                 rows)
    if x.get("mde"):
        out += ["Minimum detectable effect: " + x["mde"], ""]
    if isinstance(x["cell"], dict):  # ruling R28: the hand cell is sealed by h_sealed
        out += ["Hand-written H cell: unsealed (%s false)" % x["cell"]["unsealed"], ""]
    else:
        out += ["Hand-written H cell:", ""] + _hand_table(x["cell"], "H")
    return out


def _sc_x1(x, pred):
    a, b, fz = x["X1a"], x["X1b"], x["falsify"]
    arm = pred["X1"]["arm"]
    head = ["X1 on %s, pinned at 2.7 GHz: SMT off (%s) against SMT on (%s); fixed rungs, no N_max (SPEC §2)."
            % (arm, conditions(CP.FIXED["X1off"]), conditions(CP.FIXED["X1on"])), ""]
    note = ["", RESIDENT_NOTE] if arm == RESIDENT else []
    return head + ["- X1a (%s): **%s** (SMT off %s, SMT on %s, SMT-on half-width %s)" % (
        a["claim"], a["outcome"], f(a["off"], "%.3f"), f(a["on"], "%.3f"), f(a.get("half_width"), "%.3f")),
            "- X1b (%s): **%s** (PSI p95 %s)" % (b["claim"], b["outcome"], f(b["psi_p95"], "%.2f")),
            "- falsification test: **%s** (%s; within %.0f%%)" % (fz["outcome"], ", ".join(
                "%s %s" % (k, f(None if v is None else 100 * v, "%.1f%%")) for k, v in fz["diffs"].items()),
                100 * fz["within"])] + note + [""]


def _sc_x2(x, pred):
    arms = pred["X2"]["arms"]
    out = ["X2 on %s at N = %d (%s); fixed rungs, no N_max (SPEC §2)." % (
        ", ".join(arms), pred["X2"]["n"], conditions(CP.FIXED["X2base"])), "",
        "Manipulation check (SPEC §6.4): " + "; ".join(
        "%s %s (%s under %.0f%% of idle time)" % (s, {True: "passed", False: "FAILED", None: "not read"}[m["pass"]],
                                                  "+".join(m.get("states") or []), 100 * (m.get("max_share") or 0))
        for s, m in x["manipulation"].items()), ""]
    for k in ("X2a", "X2b", "X2c"):
        r = x[k]
        per = ", ".join("%s %s" % kv for kv in sorted((r.get("arms") or {}).items()))
        out.append("- %s: **%s** (%s)" % (k, r["outcome"], r["why"] if r.get("why") else per))
    out += ["- falsification: %s" % (x["falsify"] or "none"), ""]
    if RESIDENT in arms:
        out += [RESIDENT_NOTE, ""]
    return out


def _sc_d(x, pred):
    return _hand_table(x["arms"], "D")


def _sc_cp(x, pred):
    q = x["q1"]
    return _hand_table(x["arms"], "Cp") + [
        "Q1 (SPEC §6.1): e24-resident's first fail labelled memory_host: predicted %s, measured %s: **%s**; the order "
        "of the ranges: predicted %s, measured %s: **%s**." % (
            q["memory_host"]["predicted"], q["memory_host"]["measured"], q["memory_host"]["outcome"],
            " < ".join(q["order"]["predicted"] or []), " < ".join(q["order"]["measured"]), q["order"]["outcome"]),
        "", RESIDENT_NOTE, ""]


SCORERS = {"M": _sc_m, "T1": _sc_eq, "T2": _sc_eq, "T3A": _sc_t3, "T3C": _sc_t3, "H": _sc_h, "X1": _sc_x1,
           "X2": _sc_x2, "D": _sc_d, "Cp": _sc_cp}


def capacity_section(pred, meas):
    rows = []
    for key, spec in CP.PARTS.items():
        for arm, m in sorted((meas["ladders"].get(key) or {}).items()):
            for k, what in (("n_max_lo", "N_max, low end"), ("n_max_hi", "N_max, high end"), ("n_star", "N*")):
                c = m["capacity"].get(k)
                if c:
                    rows.append([key + _unsealed_tag(pred, key), arm, what, f(c["n"], "%.0f"), f(c["calls_s"]),
                                 f(c["work_cores"], "%.3f"), conditions(spec)])
    return (["Calls/s: the window's completed calls ÷ the window; work-core-seconds per second: the library's CPU "
             "(cpu_ms ÷ run_ms per class) of their planned time ÷ the window; each the mean over the rung's seeds, "
             "and at N* linear between the two rungs that bracket it. A class the library does not have (build, "
             "opaque, host_infra) counts 0 work, as in the E24 gap analysis.", ""] +
            table(["part", "arm", "at", "N", "calls/s", "work-core-seconds per second", "rule; clock; host"], rows))


def _all_rungs(meas):
    for key in CP.PARTS:
        for arm, m in sorted((meas["ladders"].get(key) or {}).items()):
            for n, r in sorted(m["readings"].items()):
                yield key, arm, n, r
    for key in CP.FIXED:
        for arm, by in sorted((meas["fixed"].get(key) or {}).items()):
            for n, r in sorted(by.items()):
                yield key, arm, n, r


def _part_of(key):
    return key if key in CP.PARTS else CP.FIXED[key]["part"]


def cpu_section(pred, meas):
    rows = []
    for key, arm, n, r in _all_rungs(meas):
        c = r.get("cpu") or {}
        rows.append([key + _unsealed_tag(pred, _part_of(key)), arm, str(n), ",".join(map(str, r["seeds"])),
                     f(c.get("cores")), f(c.get("per_call_s")), f(c.get("per_session_s"), "%.4f"),
                     f(c.get("cmd_per_call_s")), f(None if c.get("guest_share") is None else 100 * c["guest_share"],
                                                   "%.0f%%"), f(c.get("sampler_s"))])
    return (["The arm's CPU from its cgroups' cpu.stat usage_usec over the window: the worker slice (e15-vms.slice: "
             "the worker and its VMs; the relay and the null responder are not counted), and for e26-host also "
             "e15-host.slice (its commands' scopes, also shown alone). Cores: CPU-seconds per second; per completed "
             "call: those cores x the window ÷ the window's completed calls; per session-second: cores ÷ N; each the "
             "mean over the rung's seeds. Guest share: the VMs' vCPU threads (fc_vcpu) over the VM processes' CPU, "
             "from threadcpu.sh's per-thread sample of 32 VMs (a ratio only, ruling R18: the totals are since each "
             "VM's boot); the rest is the VMM, and the worker is outside it. Sampler: threadcpu.sh's own CPU "
             "(itself and its children) over the rung, seconds.", ""] +
            table(["part", "arm", "N", "seeds", "cgroup cores", "CPU s per completed call", "CPU s per session-second",
                   "commands' CPU s per call (e15-host.slice)", "guest share of VM CPU", "sampler CPU s"], rows))


def class_section(pred, meas):
    rungs = list(_all_rungs(meas))
    classes = sorted({c for *_, r in rungs for c in r["class_p95_ms"]}, key=str)
    rows = [[key + _unsealed_tag(pred, _part_of(key)), arm, str(n), ",".join(map(str, r["seeds"]))] +
            [f(r["class_p95_ms"].get(c), "%.0f") for c in classes] for key, arm, n, r in rungs]
    return (["Per class, the p95 of the added latency (observed − planned) of the rung's in-window ok calls, its seeds "
             "pooled.", ""] + table(["part", "arm", "N", "seeds"] + [str(c) for c in classes], rows))


def rungs_section(pred, meas):
    rows = []
    for key, arm, n, r in _all_rungs(meas):
        e24 = ", ".join("s%d %s" % (x["seed"], {True: "holds", False: "fails (%s)" % (x["label"] or "-"),
                                                None: "-"}[x["holds"]]) for x in r["e24"])
        rows.append([key + _unsealed_tag(pred, _part_of(key)), arm, str(n), ",".join(map(str, r["seeds"])),
                     r["reading"], f(r["p95"], "%.3f"),
                     "-" if r["lo"] is None else "%.3f–%.3f" % (r["lo"], r["hi"]), e24,
                     "-" if r["call_lo"] is None else "%.3f–%.3f" % (r["call_lo"], r["call_hi"]),
                     f(r["host_cpu"], "%.1f"), "%s–%s" % (f(r["occ_lo"]), f(r["occ_hi"])), f(r["psi_p95"]),
                     f(None if r["mem_avail_min_mib"] is None else r["mem_avail_min_mib"] / 1024, "%.1f"),
                     f(r["busy_mhz"], "%.0f"), f(r["mem_mib_per_session"], "%.0f")])
    return (["The reading is SPEC §4.1's (sealed). E24's per-seed verdict and E24's call bootstrap are information "
             "(SPEC §4.1).", ""] +
            table(["part", "arm", "N", "seeds", "reading (§4.1)", "worst p95", "95% interval",
                   "E24 per-seed verdict (information)", "call bootstrap (information)", "host CPU %",
                   "core occupancy", "PSI cpu p95", "MemAvailable min GiB", "busy clock MHz", "VM MiB per session"],
                  rows))


def anchor_section(meas):
    a = meas.get("anchor")
    if not a:
        return ["No all-core anchor calibration in the runs (%s)." % ANCHOR_BASELINE, ""]
    rows = [[r["part"], r["arm"], str(r["n"]), ",".join(map(str, r["seeds"])), "%s %s" % (r["own"], f(r["own_p95"],
            "%.3f")), "%s %s" % (r["anchor"], f(r["anchor_p95"], "%.3f"))] for r in a["rows"]]
    rr = [[p, RESIDENT, fmt_range(x["own"], ANCHOR_SETS[p]["ladder"]), fmt_range(x["anchor"], ANCHOR_SETS[p]["ladder"]),
           conditions(ANCHOR_SETS[p])] for p, x in a["ranges"].items()]
    return (["Not sealed and not scored (SPEC §11). The anchor is a full-host, default-point, e24-resident N = 1 "
             "calibration run while a busy loop holds every other core busy, so its clock is the all-core clock, not "
             "maximum turbo. Re-judged on it, each rung shows how much of the N_max is turbo headroom. Baseline: "
             "`%s`." % os.path.relpath(a["baseline"], meas["runs"]), "",
             "Narrowed here (ruling 8, confirmed by the user 2026-12-31): only e24-resident's rungs are re-judged, "
             "as the chain's anchor stage calibrates e24-resident only; and D's rungs, taken on the capped host at the "
             "midduty point, are judged against this full-host default-point anchor, as SPEC §11 writes it.", ""] +
            table(["set", "arm", "N", "seeds", "own calibration: reading p95", "anchor: reading p95"], rows) +
            table(["set", "arm", "N_max, own calibration", "N_max, anchor (information)",
                   "rule; clock; host (the anchor's clock: all-core)"], rr))


def _pyplot():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    return plt


def figures(pred, meas, out):
    """fig-<PART>.png per ladder part with readings: the worst-group p95 with its session-cluster 95% interval and
    the 1.25 line, and host CPU, against N; None without matplotlib."""
    plt = _pyplot()
    if plt is None:
        return None
    paths = []
    for key in FIG_PARTS:
        arms = meas["ladders"].get(key) or {}
        if not arms:
            continue
        fig, axs = plt.subplots(2, 1, sharex=True, figsize=(7, 6), facecolor=SURFACE)
        for arm, m in sorted(arms.items()):
            ns = sorted(n for n, r in m["readings"].items() if r["p95"] is not None)
            vs = [m["readings"][n]["p95"] for n in ns]
            err = [[v - (m["readings"][n]["lo"] if m["readings"][n]["lo"] is not None else v) for n, v in zip(ns, vs)],
                   [(m["readings"][n]["hi"] if m["readings"][n]["hi"] is not None else v) - v for n, v in zip(ns, vs)]]
            axs[0].errorbar(ns, vs, yerr=err, color=ARM_COLOR.get(arm, INK2), lw=2, marker="o", capsize=4, label=arm)
            cpu = [(n, m["readings"][n]["host_cpu"]) for n in ns if m["readings"][n]["host_cpu"] is not None]
            if cpu:
                axs[1].plot(*zip(*cpu), color=ARM_COLOR.get(arm, INK2), lw=2, marker="o", label=arm)
        axs[0].axhline(cluster.LIMIT, color=INK2, lw=1, ls="--")
        axs[0].set_ylabel("worst-group p95\n(95% interval, §4.1)", color=INK2, fontsize=9)
        axs[1].set_ylabel("host CPU %", color=INK2, fontsize=9)
        axs[1].set_xlabel("concurrent sessions N", color=INK2, fontsize=9)
        for ax in axs:
            ax.grid(True, color=GRID, lw=0.5)
            ax.tick_params(colors=MUTED, labelsize=8)
        axs[0].legend(frameon=False, fontsize=8)
        spec = CP.PARTS[key]
        axs[0].set_title("%s%s: %s" % (spec["title"], _unsealed_tag(pred, key).upper(), conditions(spec)),
                         loc="left", fontsize=10)
        fig.tight_layout()
        p = os.path.join(out, "fig-%s.png" % key)
        fig.savefig(p, dpi=120, facecolor=SURFACE)
        plt.close(fig)
        paths.append(p)
    return paths


def fig_section(pred, meas, figs):
    if figs is None:
        return ["figures skipped (matplotlib not installed): it is used for the figures only", ""]
    out = []
    for p in figs:
        key = os.path.basename(p)[len("fig-"):-len(".png")]
        out += ["![%s%s](fig-%s.png)" % (key, _unsealed_tag(pred, key), key), ""]
    if any(RESIDENT in (meas["ladders"].get(os.path.basename(p)[4:-4]) or {}) for p in figs):
        out += [RESIDENT_NOTE, ""]
    return out


def report(pred, meas, figs=None):
    status = ", ".join("%s %s" % (k, "true" if pred.get(k) is True else "false") for k in CP.FLAGS)
    md = ["# E26 results", "",
          "Generated by `analysis/results.py` from the rung directories (SPEC §9, §11). Seals: %s. The sealed figures "
          "come first; every unsealed reading is labelled UNSEALED. Every N_max carries its rule, clock and host "
          "shape." % status, ""]
    if meas["errors"]:
        md += ["Not read (rig errors): " + "; ".join(meas["errors"]), ""]
    md += ["## " + SEALED_TITLE, ""] + lead_section(pred, meas, True)
    md += ["## " + UNSEALED_TITLE, ""] + lead_section(pred, meas, False)
    card = CP.scorecard(pred, meas)
    md += ["## " + SCORE_TITLE, ""] + score_section(card, pred)
    md += ["## " + CAPACITY_TITLE, ""] + capacity_section(pred, meas)
    md += ["## " + CPU_TITLE, ""] + cpu_section(pred, meas)
    md += ["## " + CLASS_TITLE, ""] + class_section(pred, meas)
    md += ["## " + RUNGS_TITLE, ""] + rungs_section(pred, meas)
    md += ["## " + ANCHOR_TITLE, ""] + anchor_section(meas)
    md += ["## " + FIG_TITLE, ""] + fig_section(pred, meas, figs)
    return "\n".join(md).rstrip("\n") + "\n"


def main(argv=None, meas=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--predictions", default=CP.DEFAULT)
    ap.add_argument("--base-khz", type=int, default=BASE_KHZ, help="cpu0's base_frequency for the busy clock")
    a = ap.parse_args(argv)
    with open(a.predictions) as fh:
        pred = json.load(fh)
    meas = meas if meas is not None else measure(a.runs, a.base_khz)
    os.makedirs(a.out, exist_ok=True)
    figs = figures(pred, meas, a.out)
    with open(os.path.join(a.out, "RESULTS.md"), "w") as fh:
        fh.write(report(pred, meas, figs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
