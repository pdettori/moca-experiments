"""results.py's per-rung readings (SPEC §11): one row per rung run, memory per session, the cell A long-call slowdown
pairs, VM memory against age and the §9 frequency slowdown. Stdlib only.

A rung dir is E15's rig layout <runs>/<point>/<arm>/N<n>[-tag]/; a seeds.json names it by its rig path, so only its last
three parts are kept (local_dir). A missing input leaves the readings that need it None; it is never read as 0.
"""
import calendar
import os
import re
import statistics
import sys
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


def _maybe(fn, d, *a):
    """fn(d, *a), None when an input is missing (E16's vm_age raises SystemExit for one); any other failure is reported
    with the rung dir, then None."""
    try:
        return fn(d, *a)
    except (judge.RigError, OSError, SystemExit):
        return None
    except Exception as e:  # noqa: BLE001 -- one bad rung must not lose the report, but it must not pass silently
        print("results.py: %s on %s failed: %r" % (fn.__name__, d, e), file=sys.stderr)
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


NO_SAMPLES = "no samples"


def identity(d):
    """E17's VM identity replay of rung d, vm_age_lease.mapping(): E16's restore/destroy replay with lease cgroups
    retired, same-second restores reordered when the samples need it (E17B-R53), and its validity reasons. Adds
    "obs_all", the samples of every VM (mapping keeps the lease VMs' only), and "born" {vm id: epoch s}.
    {"error": ...} when worker.log has no restore lines, {"error": "no samples (...)", "no_samples": True} when the rung
    has a worker.log but no samples.jsonl (E16's vm_age raises SystemExit there: caught here, per rung). The result
    holds every sample: keep only what slim() keeps beyond the rung being read."""
    try:
        m = vm_age_lease.mapping(d)
    except SystemExit as e:
        return {"error": "%s (%s)" % (NO_SAMPLES, e), "no_samples": True, "same_second_reorders": [], "reasons": []}
    if m.get("error"):
        return m
    m["obs_all"] = vm_age_lease.attribute(d, m["vms"], m["times"], {v["id"] for v in m["vms"]}, m["samples"])[0]
    m["born"] = {v["id"]: m["times"][v["born_i"]] for v in m["vms"]}
    return m


def slim(m):
    """What a row keeps of identity(d): the validity reasons, the same-second reorders and the error, which
    mapping_note prints. The rest (samples, events, per-VM series) is GBs on a real cell C rung and is dropped."""
    if m is None:
        return None
    return {"error": m.get("error"), "no_samples": bool(m.get("no_samples")), "reasons": list(m.get("reasons") or []),
            "same_second_reorders": list(m.get("same_second_reorders") or [])}


def mapping_note(m):
    """The per-rung table's VM-mapping cell: "ok", with the same-second reorders, or why it is not valid."""
    if m is None:
        return "-"
    if m.get("error"):
        return "no mapping: %s" % m["error"]
    re_n = len(m["same_second_reorders"])
    extra = ", %d same-second reorder(s)" % re_n if re_n else ""
    if m["reasons"]:
        return "INVALID (%d reason(s)%s): %s" % (len(m["reasons"]), extra, m["reasons"][0])
    return "ok" + extra


def memory_per_session(d, n, params=None, m=None):
    """SPEC §11: the window median of the summed memory of the session VMs ÷ N, and of the standby VMs (not ÷ N).
    VM identity from identity(d); a VM is a session VM from its first use (first_use). With no valid mapping, or no
    lease start / exec line naming any VM (every VM would read as a standby), the MiB values are None (never
    guessed) and "reasons" says why. "mapping" is slim(identity(d)): no samples are kept."""
    params = params or judge._read_json(os.path.join(d, "params.json"))
    m = m or identity(d)
    out = {"session_mib_per_session": None, "standby_mib": None, "mapping": None}
    if m.get("error"):
        out["mapping"] = slim(m)
        return out
    use = first_use(d)
    if not use and any(m["obs_all"].values()):
        m["reasons"] = m["reasons"] + ["no lease start or exec line names a VM: every VM would read as a standby"]
    out["mapping"] = slim(m)
    win = _window_ts(m["samples"], params)
    if m["reasons"] or not win:
        return out
    sess, stand = dict.fromkeys(win, 0), dict.fromkeys(win, 0)
    for vid, series in m["obs_all"].items():
        for ts, val in series:
            if ts in sess:
                u = use.get(vid)
                (sess if u is not None and ts >= u - USE_TOL_S else stand)[ts] += val
    out.update(session_mib_per_session=statistics.median(sess.values()) / MiB / n if n else None,
               standby_mib=statistics.median(stand.values()) / MiB)
    return out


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
    mem = _maybe(memory_per_session, d, n, params) if samples and params else None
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
    e24-resident rung nearest it in host CPU (ties: the lower N), with the CPU gap between the two."""
    res = [(r, _maybe(compare_slowdown.stats, r["dir"])) for r in resident_rows if r["host_cpu"] is not None]
    out = []
    for s in sbx_rows:
        st = _maybe(compare_slowdown.stats, s["dir"])
        if st is None or s["host_cpu"] is None:
            continue
        cands = [(abs(r["host_cpu"] - s["host_cpu"]), r["n"], r, rs) for r, rs in res if rs]
        near = min(cands, key=lambda c: (c[0], c[1])) if cands else (None, None, None, None)
        out.append({"sbx": s, "sbx_stats": st, "resident": near[2], "resident_stats": near[3], "cpu_gap": near[0]})
    return out


def vm_age_rung(d, runs):
    """VM memory against VM age for one rung, E16's method (vm_age.per_bin's 5-minute bins per VM; per bin the median
    and p95 over the VMs seen in it; vm_age.growth from 20 to 60 min) on identity(d)'s VMs. Ages count from each VM's
    restore line. None without restore lines; {"rung", "no_samples": True, "error"} when the rung has no samples.jsonl;
    with an invalid mapping the bins are empty and the reasons listed. identity(d)'s samples are dropped on return."""
    m = identity(d)
    if m.get("no_samples"):
        return {"rung": os.path.relpath(d, runs), "no_samples": True, "error": m["error"]}
    if m.get("error"):
        return None
    out = {"rung": os.path.relpath(d, runs), "mapping_valid": not m["reasons"], "mapping_reasons": m["reasons"],
           "same_second_reorders": m["same_second_reorders"], "births": len(m["vms"]), "vms": 0,
           "bin_min": vm_age.BIN_S // 60, "bins_min": [], "vms_per_bin": [], "median_mib": [], "p95_mib": [],
           "max_age_min": None, "growth_20_60_pct": None, "vms_20_60": 0, "min_vms": vm_age.MIN_VMS}
    if m["reasons"]:
        return out
    vms = [vm_age.per_bin([(ts - m["born"][vid], val) for ts, val in series])
           for vid, series in m["obs_all"].items() if series]
    top = max((max(v) for v in vms), default=None)
    bins = list(range(0, top + 5, 5)) if vms else []
    per = [[v[b] for v in vms if b in v] for b in bins]
    g, n2060 = vm_age.growth(vms, 20, 60, vm_age.MIN_VMS)
    out.update(vms=len(vms), bins_min=bins, vms_per_bin=[len(x) for x in per],
               median_mib=[vm_age._median(x) if x else None for x in per],
               p95_mib=[vm_age._p95(x) if x else None for x in per],
               max_age_min=top, growth_20_60_pct=g, vms_20_60=n2060)
    return out


def vm_age_markdown(r, title):
    out = ["# VM memory against VM age -- " + title, "",
           "%d VMs with samples (%d restores) in %s; VM identity: E17's vm_age_lease.mapping (%s)." % (
               r["vms"], r["births"], r["rung"],
               "valid" if r["mapping_valid"] else "NOT valid: " + "; ".join(r["mapping_reasons"])),
           "growth_20_60_pct: %s (%d VMs seen at both 20 and 60 min; needs %d)." % (
               "-" if r["growth_20_60_pct"] is None else "%.1f" % r["growth_20_60_pct"], r["vms_20_60"],
               r["min_vms"]), "",
           "| age (min) | VMs | median MiB | p95 MiB |", "|---|---|---|---|"]
    for b, n, md, p in zip(r["bins_min"], r["vms_per_bin"], r["median_mib"], r["p95_mib"]):
        out.append("| %d | %d | %s | %s |" % (b, n, vm_age.fmt(md), vm_age.fmt(p)))
    return "\n".join(out) + "\n"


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
