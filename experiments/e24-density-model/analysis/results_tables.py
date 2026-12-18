"""results.py's per-rung readings (SPEC §11): one row per rung run, memory per session, the cell A long-call slowdown
pairs, VM memory against age and the §9 frequency slowdown. Stdlib only.

A rung dir is E15's rig layout <runs>/<point>/<arm>/N<n>[-tag]/; a seeds.json names it by its rig path, so only its last
three parts are kept (local_dir). A missing input leaves the readings that need it None; it is never read as 0.
"""
import calendar
import contextlib
import os
import re
import statistics
import time

import judge
import label as label_mod
import rule
from _e15 import holds
from _reuse import compare_slowdown, vm_age, vm_age_lease

USE_TOL_S = 1.0  # the log's whole-second stamps: a VM sampled up to this before its first use is already in use
CPU_CLASSES = ("interpreter", "build", "test", "opaque", "vcs", "write")  # SPEC §1.1: the classes that execute on CPU
FREQ_MS = (10000, 60000)  # SPEC §9: calls planned at 10-60 s
MiB = float(1 << 20)
_STAMP = r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z vmpool: "
_KEY = r'workspace_key="(?:[^"\\]|\\.)*"'
LEASE_START_RE = re.compile(_STAMP + r"lease start " + _KEY + r" vm=(vm-\d+) ")
EXEC_RE = re.compile(_STAMP + r"exec req=\d+ " + _KEY + r" .*?\bvm=(vm-\d+) ")
START_MS_RE = re.compile(r"\bstart_ms=(\d+)")


def local_dir(runs, rig_dir):
    """A seeds.json rung path (/srv/e15/runs/<point>/<arm>/<rung>) -> the same rung under runs."""
    return os.path.join(runs, *rig_dir.rstrip("/").split("/")[-3:])


def _maybe(fn, *a):
    try:
        return fn(*a)
    except (judge.RigError, SystemExit, OSError, ValueError, KeyError):
        return None


def _window_ts(samples, params):
    lo, hi = params["warmup_s"], params["warmup_s"] + params["window_s"]
    return sorted(s["ts"] for s in samples if s.get("t") is not None and s.get("ts") is not None and lo <= s["t"] <= hi)


def first_use(d):
    """{vm id: epoch s} when each VM left the standby pool: its `lease start` line (lease arms) or the start of its
    first Exec (start_ms on the exec line, else the line's stamp). A VM with neither is a standby throughout."""
    out = {}
    with vm_age._open(d, "worker.log") as f:
        for line in f:
            m = LEASE_START_RE.match(line) or EXEC_RE.match(line)
            if not m:
                continue
            t = float(calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")))
            s = START_MS_RE.search(line) if m.re is EXEC_RE else None
            t = int(s.group(1)) / 1000.0 if s else t
            out[m.group(2)] = min(t, out.get(m.group(2), t))
    return out


def memory_per_session(d, n, samples=None, params=None):
    """SPEC §11: the window median of the summed memory of the session VMs ÷ N, and of the standby VMs (not ÷ N).
    VM identity and cgroup names from worker.log through E16's restore/destroy replay, lease cgroups retired (E17's
    vm_age_lease); a VM is a session VM from its first use (first_use)."""
    params = params or judge._read_json(os.path.join(d, "params.json"))
    samples = samples if samples is not None else judge._read_jsonl(judge._samples_path(d))
    events, started, retired = vm_age_lease.read_log(d)
    vms, problems, _ = vm_age_lease.vm_table_lease([(k, v) for _, k, v in events], retired, started)
    times = [t for t, _, _ in events]
    obs, _, unatt, _ = vm_age_lease.attribute(d, vms, times, {v["id"] for v in vms}, samples)
    use = first_use(d)
    win = _window_ts(samples, params)
    sess, stand = dict.fromkeys(win, 0), dict.fromkeys(win, 0)
    for vid, series in obs.items():
        for ts, val in series:
            if ts in sess:
                u = use.get(vid)
                (sess if u is not None and ts >= u - USE_TOL_S else stand)[ts] += val
    if not win:
        return None
    return {"session_mib_per_session": statistics.median(sess.values()) / MiB / n if n else None,
            "standby_mib": statistics.median(stand.values()) / MiB,
            "unattributed_samples": sum(1 for ts, _ in unatt if ts in sess), "replay_problems": problems}


def rung_row(runs, n, seed):
    """One per-rung table row for rung N from a seeds.json seed entry ({seed, holds, label, dir})."""
    d = local_dir(runs, seed["dir"])
    params = _maybe(judge._read_json, os.path.join(d, "params.json")) or {}
    record = _maybe(judge._read_json, os.path.join(d, "record.json")) or {}
    verdict = _maybe(judge._read_json, os.path.join(d, judge.VERDICT)) or {}
    samples = _maybe(judge._read_jsonl, judge._samples_path(d)) or []
    rul, guard = verdict.get("rule") or {}, verdict.get("guard") or {}
    ev = (label_mod.label(record, params, samples)["evidence"]
          if samples and "warmup_s" in params and "window_s" in params else {})
    mem = _maybe(memory_per_session, d, n, samples, params) if samples and params else None
    return {"n": n, "dir": d, "seed": seed.get("seed"), "holds": seed.get("holds"), "label": seed.get("label"),
            "rig_error": verdict.get("rig_error"), "tail_p95": rul.get("worst_tail_p95"),
            "e15_condition4": rul.get("e15_condition4"), "host_cpu": ev.get("host_cpu_mean"),
            "occ_lo": ev.get("core_occ_lo_mean"), "occ_hi": ev.get("core_occ_hi_mean"),
            "psi_p95": ev.get("psi_cpu_p95"), "mem_avail_min_mib": ev.get("min_mem_available_mib"),
            "distinct_trace_share": record.get("distinct_trace_share"),
            "replayed_duty_median": (record.get("replayed_duty") or {}).get("median"),
            "lease_ends": guard.get("lease_ends"), "budget_evictions": guard.get("budget_evictions_delta"),
            "mem": mem}


def slowdown_pairs(resident_rows, sbx_rows):
    """SPEC §11, cell A: each e24-sbx rung's calls >= 30 s (E15 metal's compare_slowdown.stats) beside the
    e24-resident rung nearest it in host CPU (ties: the lower N)."""
    res = [(r, _maybe(compare_slowdown.stats, r["dir"])) for r in resident_rows if r["host_cpu"] is not None]
    out = []
    for s in sbx_rows:
        st = _maybe(compare_slowdown.stats, s["dir"])
        if st is None or s["host_cpu"] is None:
            continue
        cands = [(abs(r["host_cpu"] - s["host_cpu"]), r["n"], r, rs) for r, rs in res if rs]
        near = min(cands, key=lambda c: (c[0], c[1]))[2:] if cands else (None, None)
        out.append({"sbx": s, "sbx_stats": st, "resident": near[0], "resident_stats": near[1]})
    return out


@contextlib.contextmanager
def _lease_identity(d):
    """E16's vm_age with its cgroup replay swapped for E17's lease-aware one, for rung d."""
    _, started, retired = vm_age_lease.read_log(d)
    orig = vm_age.vm_table

    def table(events):
        vms, _, _ = vm_age_lease.vm_table_lease([(k, v) for _, k, v in events], retired, started)
        ts = [t for t, _, _ in events]
        return [{"id": v["id"], "name": v["name"], "born": ts[v["born_i"]],
                 "end": None if v["end_i"] is None else ts[v["end_i"]]} for v in vms]
    vm_age.vm_table = table
    try:
        yield
    finally:
        vm_age.vm_table = orig


def vm_age_rung(d, runs):
    """E16's vm_age.analyse on one rung (lease cgroups retired), rung paths relative to runs; None without a log."""
    try:
        with _lease_identity(d):
            r = vm_age.analyse([d])
    except SystemExit:
        return None
    r.pop("_raw", None)
    r["rungs"] = [os.path.relpath(p, runs) for p in r["rungs"]]
    for pr in r["per_rung"]:
        pr["rung"] = os.path.relpath(pr["rung"], runs)
    return r


def freq_slowdown(d):
    """SPEC §9: the median slowdown (rule.py's, against the rung's N = 1 baseline) of the window's ok calls of the
    CPU-executing classes planned at 10-60 s; None when the rung or its calls are missing."""
    try:
        params = judge._read_json(os.path.join(d, "params.json"))
        base = judge._read_json(judge._baseline_path(d, params))
        calls = judge._read_jsonl(os.path.join(d, "calls.jsonl"))
    except judge.RigError:
        return None
    xs = [rule.slowdown(c, base) for c in holds.window_ok_calls(calls) if c.get("class") in CPU_CLASSES
          and FREQ_MS[0] <= c["planned_dur_ms"] - c.get("tail_ms", 0) <= FREQ_MS[1]]
    return {"median": statistics.median(xs), "calls": len(xs)} if xs else None
