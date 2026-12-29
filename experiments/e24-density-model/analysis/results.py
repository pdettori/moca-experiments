#!/usr/bin/env python3
"""E24's results report (SPEC §10, §11): RESULTS.md and one figure per cell from the rung dirs and the chain's output.

  python3 results.py RUNS_DIR OUT_DIR [--chain CHAIN_DIR] [--predictions PREDICTIONS_JSON] [--jobs N] [--base-khz KHZ]

RUNS_DIR is E15's rig layout <point>/<arm>/N<n>[-tag]/ (pull.sh's RAW_DIR/runs); CHAIN_DIR holds the chain's
STAGE-ARM-seeds.json (rig/chainlib.py assemble), by default RUNS_DIR/../chain (pull.sh's RAW_DIR/chain) or, failing
that, RUNS_DIR/../e24 (the rig's /srv/e15/e24). The seeds.json files are the cells' N_max, labels and rung lists; the
per-call ladder.json files they were assembled from are not read again.

OUT_DIR gets:
  RESULTS.md          the headline (per cell and arm: N_max, >= when censored at the ladder top, what ran out, and at
                      the first failed rung, else the top rung: host CPU, core_occ_lo/hi, the window's least
                      MemAvailable); the per-rung table (results_tables.rung_row); the robustness reading (SPEC §11,
                      not sealed: per rung its seeds' long calls pooled, classes of >= 100, a bootstrap interval of
                      the worst group's p95, and N_max as a range beside the sealed one; results_tables.robust_rung,
                      run per rung like the rows); cell A's long-call slowdown, e24-sbx against e24-resident at
                      equal host CPU; cell C's VM memory against age; the two prediction sets scored separately
                      (hand-written §10.1 with the §9 frequency check and the claims; the resource model §10.2 with
                      its crossover duty, and, as information, the model's sealed cell A set scored against cell A′
                      in its own row group, "model cell A vs A′ (information)", SPEC §10.1)
  vm-age/             E16 vm_age.py's json and md per cell C rung
  fig-cell-{A,B,C,Ap}.png  p95 tail slowdown (with the 1.25 line), host CPU, physical-core occupancy and MemAvailable
                      against N; skipped with a warning when matplotlib is not installed (it is used for figures only)

A range scores in when the measured N_max is on it; out, with the signed number of ladder steps to the nearer end. A
censored N_max (>= the top) above a range is out by at least that many steps. A null N_max (the ladder's first rung
failed) counts as one step below the first rung.

Cell A′ (SPEC §6, added 2026-12-20: cell A's corpus, arms and ladder at a fixed clock, pinned at 2.7 GHz since
2026-12-22, at its own point pin2700 with the library re-measured at the pin since 2026-12-22b) is "Ap" in every table,
as in the chain's file names (Ap-ARM-seeds.json) and predictions.json (cells.Ap); its rung dirs are
pin2700/<arm>/N<n>-p. The §9 rows read the noturbo rungs (N160-noturbo, N256-noturbo), which the chain's freq stage runs
on its own (turbo off, its own N = 1 baseline; SPEC §9). Under the sealed rows, as information (user ruling 2026-12-25),
each rung's median ÷ the turbo-off N = 1 median (results_tables.n1_freq_slowdown) and the busy clock (window_clock: cpu0's
base_frequency from the chain's A′ clock checks, or --base-khz).

The per-rung readings (rung_row; cell C's VM age) run in up to --jobs worker processes at once (default os.cpu_count();
1 runs them in this process), one `python3 results.py --rung-work` per rung, fed and read through pipes (no
multiprocessing: its semaphores are denied in some sandboxes); the report is the same byte for byte whatever the count.
A cell C rung holds its samples in memory while it is read: lower --jobs when the host has too little memory for that
many at once.
"""
import argparse
import concurrent.futures
import glob
import json
import math
import os
import pickle
import statistics
import subprocess
import sys

import results_tables as T
from check_predictions import CELL_ARMS, LADDERS, MODEL_CELLS, check_predictions
from rule import MIN_CLASS_LONG, TAIL_MAX

CELLS = ("A", "B", "C", "Ap")
CELL_TITLE = {"A": "full host, default point", "B": "capped host, default point", "C": "capped host, lowduty point",
              "Ap": "full host, clock pinned at 2.7 GHz, pin2700 point"}
MODEL_ON_AP = "model cell A vs A′ (information)"  # SPEC §10.1: the model's sealed cell A set scored against A′
FREQ_DIRS = {"n160_max": "default/e24-resident/N160-noturbo", "n256_max": "default/e24-resident/N256-noturbo"}
DUTY = {"B": 0.0954, "C": 0.0149}  # SPEC §6: the default and lowduty points' duty
ARM_COLOR = {"e24-resident": "#2a78d6", "e24-sbx": "#eb6834", "e24-lease": "#1baf7a"}  # dataviz slots 1-3
INK, INK2, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#fcfcfb"
CLAIM_TEXT = {
    "c_resident_memory": "cell C: e24-resident runs out of memory",
    "c_others_plus2": "cell C: e24-sbx and e24-lease each hold at least two rungs more than e24-resident",
    "b_within_one_of_a": "cell B's e24-resident N_max is within one rung of cell A's",
    "a_resident_lease_cpu": "cell A: e24-resident's and e24-lease's first failures are labelled cpu",
}


def f(x, spec="%.2f"):
    return "-" if x is None else spec % x


def mib(x):
    return "-" if x is None else ("%.0f" if x >= 100 else "%.1f" if x >= 10 else "%.2f") % x


def default_chain(runs):
    up = os.path.dirname(os.path.abspath(runs.rstrip("/")))
    for name in ("chain", "e24"):
        if os.path.isdir(os.path.join(up, name)):
            return os.path.join(up, name)
    return os.path.join(up, "chain")


def rung_work(job):
    """One rung's readings, (rung_row, VM age or None), job = (runs, cell, arm, n, seed entry): what load_cells runs
    per rung, in a worker process when jobs > 1. A cell C rung of a lease-mode arm also gets vm_age_section's
    vm_age_rung, from the one identity() both read (the replay is the cost: E17's same-second reorder search); an
    identity that raises is left to each to run again, as each did alone."""
    runs, cell, arm, n, seed = job
    if cell != "C":
        return T.rung_row(runs, n, seed), None
    d = T.local_dir(runs, seed["dir"])
    m = None
    if arm != T.SBX_ARM:
        try:
            m = T.identity(d, arm)
        except Exception:  # noqa: BLE001 -- recomputed below, where it raises or is reported as before
            m = None
    return T.rung_row(runs, n, seed, m=m), T.vm_age_rung(d, runs, arm, m=m)


def robust_work(job):
    """One rung's robustness reading (results_tables.robust_rung, SPEC §11, not sealed), job = (runs, cell, arm, n,
    the rung's seed entries): what load_cells runs per rung, in a worker process when jobs > 1."""
    runs, _, _, n, seeds = job
    return T.robust_rung(runs, n, seeds)


RUNG_WORK = "--rung-work"  # main's worker mode: one pickled (work, job) on stdin, ("ok", result) or ("err", exception)
WORKS = {"rung_work": rung_work, "robust_work": robust_work}  # what a worker may run, by name


def _job_dirs(job):
    seeds = job[4] if isinstance(job[4], list) else [job[4]]
    return ", ".join(str(s.get("dir")) for s in seeds)


def _work_in_process(job, work=rung_work):
    """work(job) in a `results.py --rung-work` child; its exception is raised here, as work's own."""
    p = subprocess.run([sys.executable, os.path.abspath(__file__), RUNG_WORK], input=pickle.dumps((work.__name__, job)),
                       stdout=subprocess.PIPE, check=False)
    try:
        status, value = pickle.loads(p.stdout)
    except Exception:  # noqa: BLE001 -- a child that died before it answered
        raise RuntimeError("results.py: the worker for %s exited %d with no result" % (_job_dirs(job), p.returncode))
    if status != "ok":
        raise value
    return value


def run_jobs(jobs, n_procs, work=rung_work):
    """[work(j) for j in jobs] (work: one of WORKS), in that order: in this process when n_procs <= 1, else up to
    n_procs worker processes at once (_work_in_process); the results come back in the jobs' order, so the report is
    the serial one byte for byte."""
    if n_procs <= 1 or len(jobs) <= 1:
        return [work(j) for j in jobs]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(n_procs, len(jobs))) as ex:
        return list(ex.map(lambda j: _work_in_process(j, work), jobs))


def rung_worker():
    """RUNG_WORK mode: the named work (WORKS) on the pickled job on stdin; stdout carries the pickled answer only
    (anything the readings print goes to stderr)."""
    (name, job), out = pickle.load(sys.stdin.buffer), sys.stdout.buffer
    sys.stdout = sys.stderr
    try:
        res = ("ok", WORKS[name](job))
    except BaseException as e:  # noqa: BLE001 -- handed to the parent, which raises it
        try:
            pickle.dumps(e)
            res = ("err", e)
        except Exception:  # noqa: BLE001
            res = ("err", RuntimeError(repr(e)))
    out.write(pickle.dumps(res))
    out.flush()
    return 0


def load_cells(chain, runs, n_procs=1):
    """{cell: {arm: {"seeds": seeds.json, "rows": [rung_row, ...], "robust": [robust_rung, ...]}}} for every
    STAGE-ARM-seeds.json present: a row per seed record, a robustness reading per rung (its seeds pooled); cell C's
    arms also carry "vm_age", vm_age_rung per row. n_procs: run_jobs."""
    out, jobs, robust = {}, [], []
    for c in CELLS:
        for a in CELL_ARMS[c]:
            p = os.path.join(chain, "%s-%s-seeds.json" % (c, a))
            if os.path.exists(p):
                with open(p) as fh:
                    s = json.load(fh)
                out.setdefault(c, {})[a] = {"seeds": s, "rows": [], "robust": []}
                jobs += [(runs, c, a, r["n"], sd) for r in s["rungs"] for sd in r["seeds"]]
                robust += [(runs, c, a, r["n"], list(r["seeds"])) for r in s["rungs"]]
    for (_, c, a, _, _), (row, age) in zip(jobs, run_jobs(jobs, n_procs)):
        out[c][a]["rows"].append(row)
        if c == "C":
            out[c][a].setdefault("vm_age", []).append(age)
    for (_, c, a, _, _), rb in zip(robust, run_jobs(robust, n_procs, robust_work)):
        out[c][a]["robust"].append(rb)
    return out


def measured(cells):
    """{cell: {arm: {"n_max", "censored", "label", "at"}}}: "at" is the first failed rung (else the top one run)."""
    out = {}
    for c, arms in cells.items():
        for a, x in arms.items():
            s = x["seeds"]
            at = s["stopped_at"] if s["stopped_at"] is not None else max((r["n"] for r in s["rungs"]), default=None)
            out.setdefault(c, {})[a] = {"n_max": s["n_max"], "censored": bool(s["censored"]), "label": s["label"],
                                        "at": at}
    return out


def score_range(rng, n_max, ladder):
    """{"in", "steps"}: a censored N_max (>= the top) scores as the top rung; fmt_score marks its steps "at least"."""
    idx = ladder.index(n_max) if n_max is not None else -1
    i, j = ladder.index(rng[0]), ladder.index(rng[1])
    if i <= idx <= j:
        return {"in": True, "steps": 0}
    return {"in": False, "steps": idx - j if idx > j else idx - i}


def fmt_score(s, censored):
    if s["in"]:
        return "in"
    return "out, %+d%s" % (s["steps"], " (at least)" if censored and s["steps"] > 0 else "")


def _idx(c, m):
    return LADDERS[c].index(m["n_max"]) if m["n_max"] is not None else -1


def score_claims(meas):
    """SPEC §10.1's claims: holds, fails or not tested."""
    get = lambda c, a: meas.get(c, {}).get(a)  # noqa: E731
    out = {}
    r = get("C", "e24-resident")
    out["c_resident_memory"] = ("not tested" if r is None else
                                "holds" if not r["censored"] and (r["label"] or "").startswith("memory") else "fails")
    others = [get("C", a) for a in ("e24-sbx", "e24-lease")]
    if r is None:
        out["c_others_plus2"] = "not tested"
    else:
        ok = [_idx("C", m) - _idx("C", r) >= 2 for m in others if m is not None]
        out["c_others_plus2"] = "fails" if not all(ok) else "not tested" if None in others else "holds"
    a, b = get("A", "e24-resident"), get("B", "e24-resident")
    out["b_within_one_of_a"] = ("not tested" if a is None or b is None else
                                "holds" if abs(_idx("B", b) - _idx("A", a)) <= 1 else "fails")
    fails = [m["label"] for a, m in meas.get("A", {}).items()
             if a in ("e24-resident", "e24-lease") and not m["censored"]]
    out["a_resident_lease_cpu"] = ("not tested" if not fails else "holds" if all(x == "cpu" for x in fails) else "fails")
    return out


def score_crossover(d, b_label, c_label):
    """(verdict, why): the model's crossover duty d* against cell B's and cell C's e24-resident labels (SPEC §10.2).
    CPU first at a point puts d* below its duty, memory first puts it above; other labels say nothing."""
    cons = []
    for cell, lab in (("B", b_label), ("C", c_label)):
        if lab == "cpu":
            cons.append(("%s cpu: d* < %.2f%%" % (cell, 100 * DUTY[cell]), d < DUTY[cell]))
        elif lab and lab.startswith("memory"):
            cons.append(("%s %s: d* > %.2f%%" % (cell, lab, 100 * DUTY[cell]), d > DUTY[cell]))
    if not cons:
        return "not tested", "no cpu or memory label in cells B and C"
    return ("consistent" if all(ok for _, ok in cons) else "inconsistent"), "; ".join(w for w, _ in cons)


def score_rows(name, arms_pred, arms_meas, arms, ladder):
    """score_table's rows for one cell: arms_pred {arm: {range, label}} against arms_meas {arm: measured()}, the rows'
    first cell name."""
    lines = []
    for a in arms:
        p, m = (arms_pred or {}).get(a), (arms_meas or {}).get(a)
        if not p or p.get("range") is None:  # a cell before its seal (capped_sealed, ap_sealed: check_predictions)
            lines.append("| %s | %s | not predicted yet | %s | - | - | - | %s |" % (
                name, a, "not run" if m is None else nmax_text(m), "-" if m is None else m["label"] or "-"))
            continue
        rng = "%d-%d" % tuple(p["range"]) if p["range"][0] != p["range"][1] else str(p["range"][0])
        if m is None:
            lines.append("| %s | %s | %s | not run | - | %s | - | - |" % (name, a, rng, p["label"]))
            continue
        s = score_range(p["range"], m["n_max"], ladder)
        lab = ("not tested (censored: no failure to label)" if m["censored"] else
               "in" if m["label"] == p["label"] else "out")
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name, a, rng, nmax_text(m), fmt_score(s, m["censored"]), p["label"], lab, m["label"] or "-"))
    return lines


def score_table(cells_pred, meas, cell_names):
    lines = ["| cell | arm | predicted N_max | measured N_max | N_max | predicted label | label | measured label |",
             "|---|---|---|---|---|---|---|---|"]
    for c in cell_names:
        lines += score_rows(c, cells_pred.get(c), meas.get(c), CELL_ARMS[c], LADDERS[c])
    return lines


def nmax_text(m):
    if m["censored"]:
        return "≥ %d" % m["n_max"]
    return "below the ladder" if m["n_max"] is None else str(m["n_max"])


def headline(cells, meas):
    lines = ["| cell | arm | N_max | what ran out | at N | host CPU % | core_occ_lo | core_occ_hi | "
             "MemAvailable min (GiB) |", "|---|---|---|---|---|---|---|---|---|"]
    for c in CELLS:
        for a in CELL_ARMS[c]:
            if a not in cells.get(c, {}):
                continue
            m = meas[c][a]
            at = [r for r in cells[c][a]["rows"] if r["n"] == m["at"]]
            fail = [r for r in at if r["holds"] is False] or at
            r = fail[0] if fail else {}
            what = ("- (ladder top)" if m["censored"] else
                    "none: no host resource ran out (SPEC §2)" if m["label"] == "none" else m["label"] or "-")
            mem = r.get("mem_avail_min_mib")
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                c, a, nmax_text(m), what, "-" if m["at"] is None else m["at"], f(r.get("host_cpu"), "%.1f"), f(r.get("occ_lo")),
                f(r.get("occ_hi")), f(None if mem is None else mem / 1024, "%.1f")))
    return lines


def rung_table(cells, runs):
    lines = ["| cell | arm | N | seed | holds | p95 tail slowdown | E15 cond. 4 | host CPU % | core_occ_lo | "
             "core_occ_hi | PSI cpu p95 | MemAvailable min (GiB) | distinct-trace share | replayed duty (median) | "
             "lease ends | budget evictions | VM MiB per session | standby MiB | VM mapping | dir |",
             "|" + "---|" * 20]
    for c in CELLS:
        for a in CELL_ARMS[c]:
            for r in cells.get(c, {}).get(a, {}).get("rows", []):
                e4 = r["e15_condition4"] or {}
                e4s = ("-" if e4.get("p95_excess_ms") is None else "%.0f / %s ms, %s" % (
                    e4["p95_excess_ms"], f(e4.get("limit_ms"), "%.0f"),
                    {True: "pass", False: "fail"}.get(e4.get("pass"), "-")))
                ends = ", ".join("%s=%s" % kv for kv in sorted((r["lease_ends"] or {}).items()) if kv[1])
                mem = r["mem"] or {}
                held = ("rig error" if r["rig_error"] else "yes" if r["holds"] else
                        "no (%s)" % (r["label"] or "-") if r["holds"] is False else "-")
                avail = r["mem_avail_min_mib"]
                lines.append("| " + " | ".join([
                    c, a, str(r["n"]), str(r["seed"]), held, f(r["tail_p95"]), e4s, f(r["host_cpu"], "%.1f"),
                    f(r["occ_lo"]), f(r["occ_hi"]), f(r["psi_p95"]), f(None if avail is None else avail / 1024, "%.1f"),
                    f(r["distinct_trace_share"]), f(r["replayed_duty_median"], "%.4f"), ends or "-",
                    "-" if r["budget_evictions"] is None else str(r["budget_evictions"]),
                    *mem_cells(mem),
                    os.path.relpath(r["dir"], runs)]) + " |")
    return lines


def mem_cells(mem):
    """The rung table's VM MiB per session, standby MiB and VM mapping cells. e24-sbx's summed basis (SPEC §11): the
    window median of the summed VM memory ÷ N with the window's mean live and in-Exec VM counts ("-" alone when no
    window sample has vm_mem), no standby figure and no mapping."""
    if mem.get("basis") != T.SUMMED:
        return (mib(mem.get("session_mib_per_session")), mib(mem.get("standby_mib")),
                T.mapping_note(mem.get("mapping")))
    if not mem["window_samples"]:
        return "-", mem["standby_why"], "not used (summed)"
    counts = (f(mem["live_vms_mean"], "%.1f"), f(mem["in_exec_mean"], "%.1f"))
    return ("%s summed, median (means: %s live, %s in Exec)" % ((mib(mem["session_mib_per_session"]),) + counts),
            mem["standby_why"], "not used (summed)")


ROBUST_TITLE = "Robustness reading (not sealed)"
ROBUST_INTRO = (
    "Not sealed. This reading and its parameters (classes of at least %d long calls, a bootstrap interval) were "
    "chosen after cell C had run, having seen its data (SPEC §11, user decision 2026-12-27). It stands beside the "
    "sealed verdicts and never replaces them: the sealed verdicts and N_max above and the prediction scores below are "
    "unchanged by it." % T.ROBUST_MIN_CLASS)
ROBUST_METHOD = (
    "Per rung run: the long calls (condition 4's: the window's ok calls planned at ≥ 1 s, each slowed against the "
    "N = 1 baseline its record was judged on) of every seed record the sealed verdict counted, pooled; classes with "
    "fewer than %d of them pooled into one group (condition 4 pools below %d); the worst group's p95. Its 95%% "
    "interval: %s bootstrap draws from random.Random(%d), calls resampled with replacement within each group, each "
    "draw's statistic the largest group p95; the interval is the draws' %sth and %sth percentiles (nearest rank). "
    "A rung reads `hold` when the interval's top is ≤ %.2f, `fail` when its bottom is > %.2f, else `within noise`; "
    "a rung whose counted seeds mostly failed a non-tail rule (no failures, no refusals, pace or the short calls' "
    "added latency) reads `fail` whatever its interval, the rule named in its row. "
    "N_max is then a range: below the first `fail` rung, from the highest `hold` rung to the highest rung. Rungs "
    "above the sealed first failure were not run, so a range with no `fail` rung (\"none run\") ends where the ladder "
    "stopped, not at a measured limit." % (T.ROBUST_MIN_CLASS, MIN_CLASS_LONG, "{:,}".format(T.ROBUST_DRAWS), T.ROBUST_SEED,
                                  T.ROBUST_CI[0], T.ROBUST_CI[1], TAIL_MAX, TAIL_MAX))


def robust_cell_table(c, arms):
    """Cell c's robustness table: a row per arm and rung run."""
    lines = ["| arm | N | seeds | worst group (n) | p95 | 95% interval | reading |", "|---|---|---|---|---|---|---|"]
    for a in CELL_ARMS[c]:
        for r in arms.get(a, {}).get("robust", []):
            x, seeds = r["reading"], ", ".join(str(s) for s in r["seeds"])
            if x is None:
                lines.append("| %s | %d | %s | - | - | - | - (%s) |" % (a, r["n"], seeds, r["why"]))
                continue
            lines.append("| %s | %d | %s | %s (%d) | %.3f | [%.3f, %.3f] | %s |" % (
                a, r["n"], seeds, x["group"], x["n"], x["p95"], x["lo"], x["hi"],
                x["reading"] + (" (%s)" % r["nontail"] if r.get("nontail") else "")))
    return lines


def robust_end(rg):
    return {"fail": "fail at %s", "no reading": "no reading at %s"}[rg["end"]] % rg["at"] if rg["at"] else "none run"


def robust_section(cells, meas):
    """SPEC §11's robustness reading: ROBUST_INTRO, the method, a table per cell (robust_cell_table) and the summary,
    each arm's sealed N_max beside the robustness range (results_tables.robust_range)."""
    lines = [ROBUST_INTRO, "", ROBUST_METHOD]
    summary = ["| cell | arm | sealed N_max | robustness N_max | first `fail` rung |", "|---|---|---|---|---|"]
    for c in CELLS:
        if not cells.get(c):
            continue
        lines += ["", "### Cell %s: %s" % (c, CELL_TITLE[c]), ""] + robust_cell_table(c, cells[c])
        for a in CELL_ARMS[c]:
            if a not in cells[c]:
                continue
            rs = cells[c][a].get("robust", [])
            rg = T.robust_range(rs)
            summary.append("| %s | %s | %s | %s | %s |" % (
                c, a, nmax_text(meas[c][a]), T.fmt_robust_range(rg, min((r["n"] for r in rs), default="-")),
                robust_end(rg)))
    return lines + ["", "### Summary", ""] + summary


def slowdown_section(cells):
    lines = ["| e24-sbx N | host CPU % | calls ≥ 30 s | median | e24-resident N | host CPU % | calls ≥ 30 s | median | "
             "p95 sbx / resident | median sbx ÷ resident | CPU gap (points) |", "|" + "---|" * 11]
    a = cells.get("A", {})
    for p in T.slowdown_pairs(a.get("e24-resident", {}).get("rows", []), a.get("e24-sbx", {}).get("rows", [])):
        s, ss, r, rs = p["sbx"], p["sbx_stats"], p["resident"], p["resident_stats"] or {}
        ratio = (ss["long_med"] / rs["long_med"]) if ss["long_med"] and rs.get("long_med") else None
        lines.append("| %d | %s | %d | %s | %s | %s | %s | %s | %s / %s | %s | %s |" % (
            s["n"], f(s["host_cpu"], "%.1f"), ss["n_long"], f(ss["long_med"], "%.3f"), r["n"] if r else "-",
            f(r and r["host_cpu"], "%.1f"), rs.get("n_long", "-"), f(rs.get("long_med"), "%.3f"),
            f(ss["long_p95"], "%.3f"), f(rs.get("long_p95"), "%.3f"), f(ratio, "%.3f"), f(p["cpu_gap"], "%.1f")))
    return lines


def vm_age_section(cells, runs, out):
    lines = ["| rung | VMs | max age (min) | growth 20-60 min % | VM mapping | report |", "|---|---|---|---|---|---|"]
    os.makedirs(os.path.join(out, "vm-age"), exist_ok=True)
    for a in CELL_ARMS["C"]:
        x = cells.get("C", {}).get(a, {})
        for i, r in enumerate(x.get("rows", [])):
            name = "vm-age-C-%s-N%d-s%s" % (a, r["n"], r["seed"])
            v = x["vm_age"][i] if "vm_age" in x else T.vm_age_rung(r["dir"], runs, a)
            if v is None:
                lines.append("| %s | - | - | - | no restore lines in worker.log | - |" % name)
                continue
            if v.get("no_samples"):
                lines.append("| %s | - | - | - | %s | - |" % (name, T.NO_SAMPLES))
                continue
            with open(os.path.join(out, "vm-age", name + ".json"), "w") as fh:
                json.dump(v, fh, indent=2)
                fh.write("\n")
            with open(os.path.join(out, "vm-age", name + ".md"), "w") as fh:
                fh.write(T.vm_age_markdown(v, name))
            if v.get("not_applicable"):  # e24-sbx: no replay, no bins (SPEC §11)
                lines.append("| %s | - | - | - | %s | [md](vm-age/%s.md) |" % (name, v["reason"], name))
                continue
            mp = "ok" if v["mapping_valid"] else "INVALID: %s" % v["mapping_reasons"][0]
            if v["same_second_reorders"]:
                mp += ", %d same-second reorder(s)" % len(v["same_second_reorders"])
            lines.append("| %s | %d | %s | %s | %s | [md](vm-age/%s.md) |" % (
                name, v["vms"], "-" if v["max_age_min"] is None else v["max_age_min"], f(v["growth_20_60_pct"], "%.1f"),
                mp, name))
    return lines


FREQ_INFO = ("Information, not a score (user ruling 2026-12-25): the sealed method replays the shipped-clock library, "
             "so at turbo off the N = 1 offset is not additive (as cell A′'s first try showed, SPEC §6 revision b). "
             "Each rung's median ÷ the N = 1 median by the same definition (the CPU classes, planned 10-60 s, "
             "rule.slowdown against the same baseline) over the calls of the turbo-off calibration's class probes: "
             "the directories the rung's baseline lists, each found by its calls (a later calibration renames it "
             ".prev-<when>). Busy clock: the window's mean aperf/mperf × the host's base_frequency, as A′'s clock "
             "check reads it.")


def base_khz(chain):
    """(cpu0's base_frequency in kHz, its source): the base_khz the chain's A′ clock checks recorded
    (Ap-<arm>/<rung>.clock.json, rig/infolib.py clock), when they all agree; (None, why) otherwise."""
    seen = set()
    for p in sorted(glob.glob(os.path.join(chain, "Ap-*", "*.clock.json"))):
        try:
            with open(p) as fh:
                v = json.load(fh).get("base_khz")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(v, (int, float)):
            seen.add(int(v))
    if len(seen) == 1:
        return seen.pop(), "the chain's A′ clock checks"
    return None, "no A′ clock check in the chain" if not seen else "the A′ clock checks disagree: %s" % sorted(seen)


def freq_info(runs, base):
    """FREQ_INFO's table under the sealed §9 rows: per noturbo rung its median, the N = 1 median (n1_freq_slowdown),
    their ratio and the busy clock; then the clock over both rungs' window perf rows and the probes read."""
    khz, src = base
    lines = ["", FREQ_INFO, "", "| information | rung median | N = 1 median (turbo off) | N = 1 calls | rung ÷ N = 1 | "
             "busy clock (MHz) |", "|---|---|---|---|---|---|"]
    am, probes = [], {}
    for k, rel in sorted(FREQ_DIRS.items()):
        d = os.path.join(runs, rel)
        fs, n1, clk = T.freq_slowdown(d), T.n1_freq_slowdown(d, runs), T.window_clock(d, khz)
        ratio = fs["median"] / n1["median"] if fs and n1["median"] else None
        lines.append("| freq N = %s ÷ N = 1 | %s | %s | %s | %s | %s |" % (
            k[1:4], f(fs and fs["median"], "%.3f"),
            f(n1["median"], "%.3f") if n1["median"] is not None else "- (%s)" % n1["why"], n1.get("calls", "-"),
            f(ratio, "%.3f"), f(clk and clk["mhz"], "%.0f")))
        am += clk["aperf_mperf"] if clk else []
        if n1.get("probes"):
            probes.setdefault(tuple(os.path.relpath(p, runs) for p in n1["probes"]), []).append("N = %s's" % k[1:4])
    clock = ("Turbo-off busy clock: %.0f MHz, the mean aperf/mperf (%.4f) of the noturbo rungs' %d window perf rows × "
             "base_frequency %d kHz (%s)." % (math.fsum(am) / len(am) * khz / 1000.0, math.fsum(am) / len(am),
                                             len(am), khz, src)) if am and khz else \
        "Turbo-off busy clock: - (%s)." % (src if not khz else "no perf row inside a noturbo rung's window")
    notes = ["%s N = 1 probes: %s." % (" and ".join(who), ", ".join(ps)) for ps, who in probes.items()]
    return lines + ["", clock] + ([""] + notes if notes else [])


def hand_section(pred, meas, runs, base=(None, "not given")):
    lines = score_table(pred["cells"], meas, CELLS)
    lines += ["", "| check | prediction | measured | score |", "|---|---|---|---|"]
    for k, rel in sorted(FREQ_DIRS.items()):
        fs = T.freq_slowdown(os.path.join(runs, rel))
        n = k[1:4]
        score = "not run" if fs is None else "in" if fs["median"] <= pred["freq"][k] else "out"
        lines.append("| freq N = %s | ≤ %s | %s | %s |" % (n, pred["freq"][k], f(fs and fs["median"], "%.3f"), score))
    lines += freq_info(runs, base)
    lines += ["", "| claim | text | score |", "|---|---|---|"]
    for k, v in score_claims(meas).items():
        lines.append("| %s | %s | %s |" % (k, CLAIM_TEXT[k], v))
    return lines


def model_section(pred, meas):
    m = pred["model"]
    lines = score_table(m["cells"], meas, MODEL_CELLS)
    # SPEC §10.1: the model's cell A set assumes the 48 physical cores bind, the fixed-clock host A′ runs; scored
    # against A′ as information, beside its sealed score against cell A
    lines += ["| %s |%s" % (MODEL_ON_AP, " |" * 7)]
    lines += score_rows("A vs A′", m["cells"].get("A"), meas.get("Ap"), CELL_ARMS["Ap"], LADDERS["Ap"])
    lab = lambda c: (meas.get(c, {}).get("e24-resident") or {}).get("label")  # noqa: E731
    lines += ["", "| check | prediction | score | against |", "|---|---|---|---|"]
    if m.get("crossover_duty") is None:  # the capped host's, sealed with capped_sealed
        return lines + ["| crossover duty | not predicted yet | - | - |"]
    v, why = score_crossover(m["crossover_duty"], lab("B"), lab("C"))
    return lines + ["| crossover duty | %.4f | %s | %s |" % (m["crossover_duty"], v, why)]


def _pyplot():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    return plt


def _robust_tail(ax, a, x):
    """The tail panel from the robustness reading (SPEC §11, not sealed): per rung the pooled p95 of the worst group
    with its bootstrap 95% interval as error bars, so the figure shows what the noise allows; a rung without a reading
    falls back to the seed median, drawn hollow. False when the arm has no robustness reading at all."""
    rb = {r["n"]: r["reading"] for r in x.get("robust") or [] if r.get("reading")}
    if not rb:
        return False
    ns = sorted(rb)
    vs = [rb[n]["p95"] for n in ns]
    err = [[v - rb[n]["lo"] for n, v in zip(ns, vs)], [rb[n]["hi"] - v for n, v in zip(ns, vs)]]
    ax.errorbar(ns, vs, yerr=err, color=ARM_COLOR[a], lw=2, marker="o", ms=8, mec=SURFACE, mew=2, capsize=4,
                elinewidth=1.2, label=a)
    rest = [(n, v) for n, v in _by_n(x["rows"], "tail_p95") if n not in rb]
    if rest:
        ax.plot(*zip(*rest), color=ARM_COLOR[a], lw=0, marker="o", ms=8, mfc="none", mew=1.5)
    return True


def figures(cells, out):
    """fig-cell-<C>.png per cell with rows, one panel per measure on a shared N axis, one line per arm (the median
    over a rung's seeds; the tail panel: the robustness reading's pooled p95 and its 95% interval, _robust_tail);
    None, with a warning, without matplotlib."""
    plt = _pyplot()
    if plt is None:
        print("results.py: matplotlib is not installed: figures skipped", file=sys.stderr)
        return None
    paths = []
    panels = (("p95 tail slowdown\n(pooled seeds, 95% interval)", "tail_p95", None), ("host CPU %", "host_cpu", None),
              ("core occupancy", "occ_lo", "occ_hi"), ("MemAvailable min (GiB)", "mem_avail_min_mib", None))
    for c in CELLS:
        if not cells.get(c):
            continue
        fig, axs = plt.subplots(len(panels), 1, sharex=True, figsize=(7, 9), facecolor=SURFACE)
        for ax, (title, key, key_hi) in zip(axs, panels):
            ax.set_facecolor(SURFACE)
            for a, x in cells[c].items():
                if key == "tail_p95" and _robust_tail(ax, a, x):
                    continue
                pts = _by_n(x["rows"], key)
                if key == "mem_avail_min_mib":
                    pts = [(n, v / 1024) for n, v in pts]
                if not pts:
                    continue
                ns, vs = zip(*pts)
                ax.plot(ns, vs, color=ARM_COLOR[a], lw=2, marker="o", ms=8, mec=SURFACE, mew=2, label=a)
                if key_hi:
                    hi = dict(_by_n(x["rows"], key_hi))
                    ax.fill_between(ns, vs, [hi.get(n, v) for n, v in pts], color=ARM_COLOR[a], alpha=0.15, lw=0)
            if key == "tail_p95":
                ax.axhline(TAIL_MAX, color=INK2, lw=1, ls="--")
                ax.annotate("limit %.2f" % TAIL_MAX, (1, TAIL_MAX), xycoords=("axes fraction", "data"), ha="right",
                            va="bottom", color=INK2, fontsize=8)
            ax.set_ylabel(title + ("\n(lo; band to hi)" if key_hi else ""), color=INK2, fontsize=9)
            ax.grid(True, color=GRID, lw=0.5)
            ax.tick_params(colors=MUTED, labelsize=8)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            for side in ("left", "bottom"):
                ax.spines[side].set_color(GRID)
        axs[0].legend(frameon=False, fontsize=8, labelcolor=INK, loc="best")
        axs[0].set_title("Cell %s, %s" % ("A′" if c == "Ap" else c, CELL_TITLE[c]), color=INK, loc="left", fontsize=11)
        axs[-1].set_xlabel("concurrent sessions N", color=INK2, fontsize=9)
        fig.tight_layout()
        p = os.path.join(out, "fig-cell-%s.png" % c)
        fig.savefig(p, dpi=120, facecolor=SURFACE)
        plt.close(fig)
        paths.append(p)
    return paths


def figure_line(p):
    """RESULTS.md's image line for fig-cell-<C>.png."""
    name = os.path.basename(p)
    return "![cell %s](%s)" % (name[len("fig-cell-"):-len(".png")], name)


def _by_n(rows, key):
    """[(N, median over the rung's seeds)] for the rows with key, by N."""
    by = {}
    for r in rows:
        if r.get(key) is not None:
            by.setdefault(r["n"], []).append(r[key])
    return sorted((n, statistics.median(v)) for n, v in by.items())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--chain", default=None, help="the chain's output dir (default: see the docstring)")
    ap.add_argument("--predictions", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                                          "predictions.json"))
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1,
                    help="worker processes for the per-rung readings (default: os.cpu_count(); 1: none)")
    ap.add_argument("--base-khz", type=int, default=None,
                    help="cpu0's base_frequency in kHz for the §9 busy clock (default: the chain's A′ clock checks)")
    a = ap.parse_args(argv)
    chain = a.chain or default_chain(a.runs)
    if not os.path.isdir(chain):
        sys.exit("results.py: no chain output dir %s" % chain)
    with open(a.predictions) as fh:
        pred = json.load(fh)
    os.makedirs(a.out, exist_ok=True)
    cells = load_cells(chain, a.runs, a.jobs)
    meas = measured(cells)
    figs = figures(cells, a.out)
    md = ["# E24 results", "",
          "Generated by `analysis/results.py` from the rung directories and the chain's seeds.json files "
          "(SPEC §10, §11). Predictions %s." % ("sealed" if pred.get("sealed") else "NOT sealed"), "",
          "## Headline", "",
          "Cell Ap is cell A′: cell A's corpus, arms and ladder with the clock pinned at 2.7 GHz, at point pin2700 "
          "(the library re-measured at the pin; SPEC §6).", ""] + \
        headline(cells, meas)
    md += ["", "## Rungs", "", "Memory per session: the window median of the summed session-VM memory ÷ N; standby "
           "VMs (never leased or exec'd yet) separately, not ÷ N. VM mapping: E17's VM identity replay "
           "(vm_age_lease.mapping, lease cgroups retired, same-second restores reordered when the samples need it); "
           "when it is not valid the MiB columns are empty. e24-sbx has no split (SPEC §11): its per-Exec VMs recycle "
           "a few hundred cgroup names and the worker log's whole-second stamps cannot order their restores, so no "
           "replay can name the VM a sample belongs to. Its cell is the window median of the summed VM memory "
           "(samples.jsonl's vm_mem, standbys included) ÷ N, beside the window's mean live VM count (vm_mem's "
           "cgroups) and mean in-Exec count (the worker's /stats inFlight), with no standby figure; its VM memory "
           "against age (cell C) is not applicable, for the same reason.",
           ""] + rung_table(cells, a.runs)
    md += ["", "## " + ROBUST_TITLE, ""] + robust_section(cells, meas)
    md += ["", "## Cell A: calls of 30 s or more, e24-sbx against e24-resident at equal host CPU", "",
           "Each e24-sbx rung beside the e24-resident rung nearest it in host CPU (E15 metal's compare_slowdown); the "
           "CPU gap says how equal the two are.",
           ""] + slowdown_section(cells)
    md += ["", "## Cell C: VM memory against age", ""] + vm_age_section(cells, a.runs, a.out)
    errs = check_predictions(pred)
    bad = ["not scored: the predictions file is not valid (%d error(s), `analysis/check_predictions.py`), "
           "first: %s" % (len(errs), errs[0])] if errs else None
    md += ["", "## Predictions, hand-written (SPEC §10.1)", ""] + (bad or hand_section(
        pred, meas, a.runs, (a.base_khz, "--base-khz") if a.base_khz else base_khz(chain)))
    md += ["", "## Predictions, resource model (SPEC §10.2)", ""] + (bad or model_section(pred, meas))
    md += ["", "## Figures", ""]
    md += (["figures skipped (matplotlib not installed)"] if figs is None else
           ["The tail panel plots the robustness reading (not sealed): each rung's pooled worst-group p95 with its "
            "bootstrap 95% interval as error bars; a hollow point is a rung without a reading (its seed median). The "
            "sealed per-seed p95 values are in the Rungs table.", ""] + [figure_line(p) for p in figs])
    with open(os.path.join(a.out, "RESULTS.md"), "w") as fh:
        fh.write("\n".join(md) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(rung_worker() if sys.argv[1:] == [RUNG_WORK] else main())
