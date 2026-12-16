"""Idle-lease policy model on the TraceLab sessions: keep, pause into zram, or kill an idle lease VM.

    /path/to/venv/bin/python analysis/idle_policy.py [--point long]

For every traced session the replay corpus gives the idle gap after each command (gap_ms: from the command's end to
the next one's start; a gap capped at H reads exactly H). A lease VM serves the session. Each gap is priced under a
policy:

  kill K          the VM keeps running for up to K s of idle, then is destroyed; a gap longer than K makes the next
                  command start a new VM (a restart)
  pause T, K      the VM runs for T s, is paused and its anonymous memory reclaimed into zram, and is destroyed at
                  K s; a gap in (T, K] makes the next command resume the paused VM (a resume), a longer one restart it
  per-Exec        no VM between commands: no idle memory, every command starts a fresh VM

The idle VM's host memory against idle age is E21's (N = 128, per VM, own memory plus its share of the rootfs file;
experiments/e21-fpr-order/results/phase2/metrics-1..3.json): the +15 s reading until the guest's 30 s page-cache
drop has run, the +45 s reading after. A paused VM holds the rootfs share plus zram's net of its own memory, at
E19's ratio (experiments/e19-pause-reclaim/results/stage-a). The trailing idle after a session's last command lasts
until the policy destroys the VM. Busy time costs the same under every lease policy and is not counted.

First-command penalties are E19's medians on the baked fixture at order 0, against a lease kept running at the same
idle age, for three command profiles (py_short, py_import, py_grep). A resume is measured. A restart is not: it is
read from E19's per-Exec cells, a fresh VM per command. For py_grep that reading is a range: per-Exec's first call
after an idle was cold (2.2 s) and its second warm (0.36 s). The probe that measures a real restart is step 2.

Outputs: out/tables/idle_policy_gaps, idle_policy, idle_policy_frontier (the policies no other beats on both idle
memory and added latency, per order and profile, over the whole grid of K and T) and idle_policy_next_class (what
kind of command follows a long gap), each as .csv and .md.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

DROP_S = 30.0  # the guest's idle page-cache drop (SH_LEASE_CACHE_DROP_S); reporting follows within seconds

# Host memory per idle lease VM at N = 128, MiB (E21 phase 2: +15 s before the drop, +45 s after it).
CURVES = {
    "9": {"pre": 439.8, "post": 343.1},
    "4": {"pre": 318.4, "post": 140.7},
    "0": {"pre": 290.4, "post": 97.7},
}
# The rootfs file's per-VM share in the N = 128 figure: E21 o0 per-VM 97.7 less E19's order-0 own memory at 35 s,
# about 81 MiB (py_import 80.8, py_grep 84.3, py_short 79.9). zram cannot take it: it is the host's page cache.
ROOTFS_SHARE = 97.7 - 81.7
# zram net / own memory at 35 s (E19 lease-zram against lease, medians: 0.57, 0.45, 0.50).
ZRAM_RATIO = 0.48


def paused_mib(order, ratio=ZRAM_RATIO):
    if order in PAUSED_OVERRIDE:
        return PAUSED_OVERRIDE[order]
    own = CURVES[order]["post"] - ROOTFS_SHARE
    return ROOTFS_SHARE + ratio * own


# Penalties in ms, against a lease kept running at the same idle age (E19 Stage A medians, order 0, block rootfs).
#   resume:       lease-zram F_total - lease F, 35 s idle
#   restart_post: per-Exec F - lease F at 35 s (after the drop); py_grep low uses per-Exec's warm second call
#   restart_pre:  per-Exec F - lease F at 0 s (before the drop): per-Exec's cost on a short gap
PROFILES = {
    "py_short": {"resume": 21.2 - 13.8, "restart_post": 63.3 - 13.8, "restart_pre": 63.3 - 12.4},
    "py_import": {"resume": 715.3 - 661.7, "restart_post": 746.3 - 661.7, "restart_pre": 746.3 - 541.6},
    "py_grep (low)": {"resume": 360.3 - 319.5, "restart_post": 362.3 - 319.5, "restart_pre": 362.3 - 122.4},
    "py_grep (high)": {"resume": 360.3 - 319.5, "restart_post": 2232.9 - 319.5, "restart_pre": 2232.9 - 122.4},
}

KS = (30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800, 3600, 7200)
TS = (35, 60, 120, 300, 600)
POLICIES = [("kill", None, k) for k in KS] + [("pause", t, k) for t in TS for k in KS if k > t]
# Shown in the main table under a pause gate (--max-pause-s): the gate drops every SHOWN pause policy longer than
# 240 s, so these, which hold a VM paused for at most 240 s, show what a run's resume pricing does.
SHOWN_GATED = {("pause", 60, 120), ("pause", 60, 300), ("pause", 120, 300)}
# The table shows these; the frontier uses the whole grid.
SHOWN = {("kill", None, k) for k in (30, 60, 120, 300, 600, 1800, 7200)} | {
    ("pause", t, k) for t, k in ((35, 300), (35, 600), (35, 1800), (35, 7200), (120, 1800), (120, 7200),
                                 (300, 1800), (300, 7200))}


def running_mib_s(age_s, curve):
    """MiB-seconds of a running idle VM from age 0 to age_s."""
    pre = min(age_s, DROP_S)
    post = max(0.0, age_s - DROP_S)
    return pre * curve["pre"] + post * curve["post"]


def price_gap(g_s, kind, t_s, k_s, curve, paused):
    """(MiB-seconds, event) for one idle gap of g_s seconds. event: None, 'resume' or 'restart'."""
    if kind == "kill":
        mem = running_mib_s(min(g_s, k_s), curve)
        return mem, ("restart" if g_s > k_s else None)
    if kind == "pause":
        if g_s <= t_s:
            return running_mib_s(g_s, curve), None
        mem = running_mib_s(t_s, curve) + (min(g_s, k_s) - t_s) * paused
        return mem, ("resume" if g_s <= k_s else "restart")
    raise ValueError(kind)


def price_trailing(kind, t_s, k_s, curve, paused):
    """MiB-seconds after a session's last command: the VM lives until the policy destroys it."""
    if kind == "kill":
        return running_mib_s(k_s, curve)
    return running_mib_s(min(t_s, k_s), curve) + max(0.0, k_s - t_s) * paused


def sessions_gaps(sessions):
    """[(span_s, [gap_s between commands])] per session; the last command's gap is the trailing idle."""
    out = []
    for s in sessions:
        cs = s["calls"]
        if not cs:
            continue
        # offset_ms is from the previous command's send (the driver's), and a command is never sent before the
        # previous one ends (driver/replay.go), so the span is each step, at least the previous command's length.
        span_ms = sum(max(b["offset_ms"], a["dur_ms"]) for a, b in zip(cs, cs[1:])) + cs[-1]["dur_ms"]
        out.append((span_ms / 1000.0, [c["gap_ms"] / 1000.0 for c in cs[:-1]]))
    return out


def evaluate(sg, kind, t_s, k_s, order, ratio=ZRAM_RATIO):
    curve = CURVES[order]
    paused = paused_mib(order, ratio)
    mem = span = 0.0
    n_cmd = resumes = restarts = pauses = 0
    resumed = []
    for span_s, gaps in sg:
        span += span_s
        n_cmd += len(gaps) + 1
        for g in gaps:
            m, ev = price_gap(g, kind, t_s, k_s, curve, paused)
            mem += m
            if kind == "pause" and g > t_s:
                pauses += 1
            if ev == "resume":
                resumes += 1
                if RESUME_BY_AGE is not None:
                    resumed.append(g)
            elif ev == "restart":
                restarts += 1
        mem += price_trailing(kind, t_s, k_s, curve, paused)
        if kind == "pause" and k_s > t_s:
            pauses += 1
    if RESUME_BY_AGE is None:
        added = {p: (resumes * v["resume"] + restarts * v["restart_post"]) / n_cmd for p, v in PROFILES.items()}
    else:
        added = {p: (sum(RESUME_BY_AGE[p](g) for g in resumed) + restarts * v["restart_post"]) / n_cmd
                 for p, v in PROFILES.items()}
    return {"idle_mib": mem / span, "commands": n_cmd, "resumes_per_1k": 1000.0 * resumes / n_cmd,
            "restarts_per_1k": 1000.0 * restarts / n_cmd, "pauses_per_session_h": pauses / (span / 3600.0),
            "added_ms": added}


def per_exec(sg):
    # A session's first command starts a VM under every policy, so only the commands after a gap differ.
    n_cmd = pre = post = 0
    for _, gaps in sg:
        n_cmd += len(gaps) + 1
        for g in gaps:
            if g < DROP_S:
                pre += 1
            else:
                post += 1
    added = {p: (pre * v["restart_pre"] + post * v["restart_post"]) / n_cmd for p, v in PROFILES.items()}
    return {"idle_mib": 0.0, "commands": n_cmd, "resumes_per_1k": 0.0, "restarts_per_1k": 1000.0 * (pre + post) / n_cmd,
            "pauses_per_session_h": 0.0, "added_ms": added}


CEILING_S = 1800  # SH_LEASE_IDLE_CEILING_S: the longest lease idle that ships (E22 SPEC §7)
# The decision compares each pause policy with "the best kill policy" (SPEC §7). Kill policies are one timeout K, so
# the comparison uses K every 5 s up to the ceiling: on the table's coarse grid a gap between two timeouts (180 and
# 300 s, say) reads as a gain the pause policy does not have against the timeout in between.
FINE_KS = tuple(range(30, CEILING_S + 1, 5))
TRACE_CLASSES = ("shell_read", "read", "write")
PYCACHE_PROFILES = ("py_short", "py_import", "py_grep")


def load_inputs(path):
    """E22's measured inputs: {"profiles": {name: {"resume": ms, "restart_post": ms, "restart_pre": ms}},
    "paused_mib": {order: MiB}}. Profiles named in the file replace the built-in ones; the rest are dropped, so the
    model runs on measured figures only."""
    import json
    d = json.load(open(path))
    PROFILES.clear()
    PROFILES.update(d["profiles"])
    PAUSED_OVERRIDE.update({str(k): float(v) for k, v in d.get("paused_mib", {}).items()})
    return d


PAUSED_OVERRIDE = {}
# E23: a resume's cost by the gap's idle age, {profile: f(gap_s) -> ms}; None prices every resume at the profile's flat
# "resume" figure (E22's part 3, after a 15 s pause).
RESUME_BY_AGE = None


def interp(points, x):
    """Piecewise-linear through [(x, y)] sorted by x, flat outside."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def load_resume_by_age(path):
    """E23 SPEC §4: {"trace": {age: ms}, "py_import_277": ms, "part3_py_import": ms}. Trace classes take shell_read's
    cost by age; the pycache classes take their flat part 3 cost plus (E23 py_import at 277 s - part 3's), scaled
    linearly from 35 s to 277 s."""
    import json
    d = json.load(open(path))
    pts = sorted((float(k), float(v)) for k, v in d["trace"].items())
    delta = float(d["py_import_277"]) - float(d["part3_py_import"])
    fns = {}
    for name, prof in PROFILES.items():
        if name in TRACE_CLASSES:
            fns[name] = lambda g, pts=pts: interp(pts, g)
        else:
            base = prof["resume"]
            fns[name] = lambda g, base=base: base + delta * min(1.0, max(0.0, (g - 35.0) / (277.0 - 35.0)))
    return fns


def weighted_profile(sessions, min_gap_s=300):
    """E22 SPEC §7: the trace classes at their shares of the commands after a gap of min_gap_s or more, every other
    class at the mean of the three pycache profiles. Returns (profile, weights)."""
    mix, n = next_after_long_gaps(sessions, min_gap_s)
    share = {cls: cnt / n for cls, cnt, _ in mix}
    w = {c: share.get(c, 0.0) for c in TRACE_CLASSES if c in PROFILES}
    rest = 1.0 - sum(w.values())
    py = [PROFILES[p] for p in PYCACHE_PROFILES if p in PROFILES]
    prof = {}
    for k in ("resume", "restart_post", "restart_pre"):
        mean_py = sum(p[k] for p in py) / len(py) if py else 0.0
        prof[k] = sum(w[c] * PROFILES[c][k] for c in w) + rest * mean_py
    return prof, dict(w, other=rest)


def decision(results, order, prof, ceiling=CEILING_S):
    """E22 SPEC §7 on one profile: for every pause policy with K <= ceiling, its latency gain over the best kill policy
    at no more idle memory, and its memory gain over the leanest kill policy at no more latency. Step 3 if any pause
    policy gains >= 20% latency or >= 10% memory."""
    pts = {(kind, t, k): (r["idle_mib"], r["added_ms"][prof]) for (o, kind, t, k), r in results.items()
           if o == order and k <= ceiling}
    kills = [v for (kind, _, _), v in pts.items() if kind == "kill"]
    best = {"latency_gain": None, "latency_policy": None, "memory_gain": None, "memory_policy": None}
    for (kind, t, k), (m, lat) in pts.items():
        if kind != "pause":
            continue
        at_mem = [kl for km, kl in kills if km <= m + 1e-9]
        if at_mem and min(at_mem) > 0:
            g = (min(at_mem) - lat) / min(at_mem)
            if best["latency_gain"] is None or g > best["latency_gain"]:
                best.update(latency_gain=g, latency_policy=label(kind, t, k))
        at_lat = [km for km, kl in kills if kl <= lat + 1e-9]
        if at_lat:
            g = (min(at_lat) - m) / min(at_lat)
            if best["memory_gain"] is None or g > best["memory_gain"]:
                best.update(memory_gain=g, memory_policy=label(kind, t, k))
    step3 = (best["latency_gain"] or 0) >= 0.20 or (best["memory_gain"] or 0) >= 0.10
    return dict(best, step3=step3, outcome="step 3: replay the traces under load" if step3 else "kill, with a frontier timeout")


def frontier(points):
    """The points no other point beats on both idle memory and added latency: [(mem, ms, label)], by memory."""
    pts = sorted(points)
    out, best = [], float("inf")
    for mem, ms, lab in pts:
        if ms < best - 1e-12:
            out.append((mem, ms, lab))
            best = ms
    return out


def next_after_long_gaps(sessions, min_gap_s):
    """Class mix of the command that follows a gap of at least min_gap_s: {class: share}."""
    from collections import Counter
    c = Counter()
    for s in sessions:
        cs = s["calls"]
        for a, b in zip(cs, cs[1:]):
            if a["gap_ms"] / 1000.0 >= min_gap_s:
                c[b["class"]] += 1
    n = sum(c.values())
    return [(k, v, 100.0 * v / n) for k, v in c.most_common()], n


def gap_table(sg):
    gaps = [g for _, gs in sg for g in gs]
    edges = [0, 5, DROP_S, 60, 120, 300, 600, 1800, 7200]
    rows = []
    for lo, hi in zip(edges, edges[1:] + [float("inf")]):
        n = sum(1 for g in gaps if lo <= g < hi) if hi != float("inf") else sum(1 for g in gaps if g >= lo)
        label = f"{lo:g}–{hi:g} s" if hi != float("inf") else f"≥ {lo:g} s (capped at H)"
        rows.append([label, n, round(100.0 * n / len(gaps), 2)])
    return rows, len(gaps)


def label(kind, t_s, k_s):
    return f"kill at {k_s:g} s" if kind == "kill" else f"pause at {t_s:g} s, kill at {k_s:g} s"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--point", default="long", help="replay corpus point (long: gaps capped at 2 h)")
    ap.add_argument("--inputs", default=None, help="E22's measured inputs (JSON); writes idle_policy_e22* tables")
    ap.add_argument("--resume-by-age", default=None, help="E23's resume cost by idle age (JSON); with --inputs")
    ap.add_argument("--max-pause-s", type=float, default=None,
                    help="drop pause policies that hold a VM paused longer than this (E22 SPEC §7, part 2's gate)")
    a = ap.parse_args(argv)
    if a.resume_by_age and not a.inputs:
        ap.error("--resume-by-age needs --inputs: it changes the resume cost of E22's measured profiles")
    sessions = common.load_corpus(a.point)
    sg = sessions_gaps(sessions)
    suffix = ""
    if a.inputs:
        load_inputs(a.inputs)
        prof, weights = weighted_profile(sessions)
        PROFILES["trace-weighted"] = prof
        suffix = "_e22"
        resume_by_age = None
        if a.resume_by_age:
            global RESUME_BY_AGE
            import json as _json
            resume_by_age = dict(_json.load(open(a.resume_by_age)), path=a.resume_by_age)
            fns = load_resume_by_age(a.resume_by_age)
            # the weighted profile's resume by age mixes its classes' by their weights (SPEC §7 of E22)
            py = [p for p in PYCACHE_PROFILES if p in fns]
            fns["trace-weighted"] = lambda g: (sum(weights[c] * fns[c](g) for c in TRACE_CLASSES if c in fns)
                                               + weights["other"] * sum(fns[p](g) for p in py) / len(py))
            RESUME_BY_AGE = fns
            suffix = "_e23"
    os.makedirs(common.OUT_TAB, exist_ok=True)

    rows, n = gap_table(sg)
    hdr = ["order", "policy", "idle MiB per session", "resumes per 1k cmds", "restarts per 1k cmds",
           "pauses per session-hour"] + [f"added ms per cmd, {p}" for p in PROFILES]
    out, results = [], {}
    policies = [p for p in POLICIES if not (p[0] == "pause" and a.max_pause_s is not None and p[2] - p[1] > a.max_pause_s)]
    for order in ("9", "4", "0"):
        for kind, t, k in policies:
            if kind == "pause" and order == "9":
                continue
            r = evaluate(sg, kind, t, k, order)
            results[(order, kind, t, k)] = r
            if (kind, t, k) not in SHOWN and not (a.max_pause_s is not None and (kind, t, k) in SHOWN_GATED):
                continue
            out.append([order, label(kind, t, k), round(r["idle_mib"], 1), round(r["resumes_per_1k"], 1),
                        round(r["restarts_per_1k"], 1), round(r["pauses_per_session_h"], 2)]
                       + [round(r["added_ms"][p], 2) for p in PROFILES])
    # The frontier per order and profile, over the whole grid.
    fr = []
    for order in ("4", "0"):
        for prof in PROFILES:
            pts = [(r["idle_mib"], r["added_ms"][prof], label(kind, t, k))
                   for (o, kind, t, k), r in results.items() if o == order]
            for mem, ms, lab in frontier(pts):
                fr.append([order, prof, lab, round(mem, 1), round(ms, 2)])
    _write(["order", "profile", "policy on the frontier", "idle MiB per session", "added ms per cmd"], fr,
           "idle_policy_frontier" + suffix)
    # Against today's timeout, kill at 300 s, per order and profile: the best other policy of each kind at no more
    # idle memory (its latency), and at no more added latency (its memory).
    vs = []
    for order in ("4", "0"):
        base = results[(order, "kill", None, 300)]
        for prof in PROFILES:
            bm, bl = base["idle_mib"], base["added_ms"][prof]
            row = [order, prof, round(bm, 1), round(bl, 2)]
            for kind in ("kill", "pause"):
                cand = [(r["idle_mib"], r["added_ms"][prof], label(kk, t, k)) for (o, kk, t, k), r in results.items()
                        if o == order and kk == kind and not (kk == "kill" and k == 300)]
                at_mem = min((c for c in cand if c[0] <= bm + 1e-9), key=lambda c: c[1], default=None)
                at_lat = min((c for c in cand if c[1] <= bl + 1e-9), key=lambda c: c[0], default=None)
                row.append(f"{at_mem[1]:.2f} ms ({at_mem[2]})" if at_mem else "–")
                row.append(f"{at_lat[0]:.1f} MiB ({at_lat[2]})" if at_lat else "–")
            vs.append(row)
    _write(["order", "profile", "kill at 300 s: idle MiB", "kill at 300 s: added ms",
            "best kill at ≤ that memory: added ms", "best kill at ≤ that latency: idle MiB",
            "best pause at ≤ that memory: added ms", "best pause at ≤ that latency: idle MiB"], vs, "idle_policy_vs_kill300" + suffix)
    nx = []
    for g in (DROP_S, 300, 1800):
        mix, n_next = next_after_long_gaps(sessions, g)
        for cls, cnt, pct in mix[:8]:
            nx.append([f"≥ {g:g} s", n_next, cls, cnt, round(pct, 1)])
    _write(["gap before the command", "commands", "class", "count", "% of them"], nx, "idle_policy_next_class" + suffix)
    r = per_exec(sg)
    out.append(["–", "per-Exec", 0.0, 0.0, round(r["restarts_per_1k"], 1), 0.0] + [round(r["added_ms"][p], 2) for p in PROFILES])
    _write(hdr, out, "idle_policy" + suffix)
    _write(["idle gap after a command", "gaps", "% of gaps"], rows, "idle_policy_gaps")
    if a.inputs:
        import json
        for order in ("4", "0"):
            for k in FINE_KS:
                if (order, "kill", None, k) not in results:
                    results[(order, "kill", None, k)] = evaluate(sg, "kill", None, k, order)
        dec = {o: {p: decision(results, o, p) for p in PROFILES} for o in ("4", "0")}
        with open(os.path.join(common.OUT_TAB, "idle_policy" + suffix + "_decision.json"), "w") as f:
            json.dump({"inputs": a.inputs, "max_pause_s": a.max_pause_s, "weights": weights,
                       "trace_weighted": PROFILES["trace-weighted"], "paused_mib": PAUSED_OVERRIDE,
                       "resume_by_age": resume_by_age, "decision": dec}, f, indent=1)
        drows = [[o, p, None if d["latency_gain"] is None else round(100 * d["latency_gain"], 1), d["latency_policy"],
                  None if d["memory_gain"] is None else round(100 * d["memory_gain"], 1), d["memory_policy"], d["outcome"]]
                 for o, dd in dec.items() for p, d in dd.items()]
        _write(["order", "profile", "best latency gain %", "at", "best memory gain %", "at", "outcome"], drows,
               "idle_policy" + suffix + "_decision")
    print(f"{len(sg)} sessions, {n} gaps, point {a.point}; tables in {common.OUT_TAB}")
    return 0


def _write(header, rows, name):
    import csv
    with open(os.path.join(common.OUT_TAB, name + ".csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    with open(os.path.join(common.OUT_TAB, name + ".md"), "w") as f:
        f.write(common._md_table(header, rows) + "\n")


if __name__ == "__main__":
    sys.exit(main())
