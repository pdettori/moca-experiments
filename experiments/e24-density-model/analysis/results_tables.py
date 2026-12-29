"""results.py's per-rung readings (SPEC §11): one row per rung run, memory per session, the cell A long-call slowdown
pairs, VM memory against age, the §9 frequency slowdown and the robustness reading (not sealed). Stdlib only.

A rung dir is E15's rig layout <runs>/<point>/<arm>/N<n>[-tag]/; a seeds.json names it by its rig path, so only its last
three parts are kept (local_dir). A missing input leaves the readings that need it None; it is never read as 0.
"""
import calendar
import gzip
import json
import math
import os
import random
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
SBX_ARM = "e24-sbx"  # per-Exec VMs: no lease, every cgroup goes back on the free list (E16's replay)
REPLAY_E16, REPLAY_E17 = "e16", "e17"
E16_LESS = ("E16's vm_age replay: every cgroup recycles, no lease events, no same-second reorder (E17B-R53) and none "
            "of E17's other checks; valid when E16's own count of unattributed samples is 0")
REPLAY_TEXT = {REPLAY_E16: E16_LESS, REPLAY_E17: "E17's vm_age_lease.mapping"}


def arm_of(d):
    """The rung's arm: params.json's "arm", else the arm dir of <point>/<arm>/<rung>."""
    try:
        arm = judge._read_json(os.path.join(d, "params.json")).get("arm")
    except (judge.RigError, OSError):
        arm = None
    return arm or os.path.basename(os.path.dirname(os.path.normpath(d)))


def identity(d, arm=None):
    """Rung d's VM identity, by arm (arm_of(d) when not given): E16's vm_age replay for e24-sbx (_identity_e16), E17's
    vm_age_lease.mapping for the lease-mode arms, e24-resident and e24-lease (_identity_e17). Both return "replay"
    (REPLAY_E16 or REPLAY_E17), "vms" [{"id", "name", ...}], "samples", "obs_all" {vm id: [(ts, bytes)]} (every VM's
    samples), "born" {vm id: epoch s}, "reasons" (empty when the mapping is valid) and "same_second_reorders".
    {"error": ...} when worker.log is missing or has no restore lines, {"error": "no samples (...)", "no_samples": True}
    when the rung has a worker.log but no samples.jsonl (E16's vm_age raises SystemExit there: caught here, per rung).
    The result holds every sample: keep only what slim() keeps beyond the rung being read."""
    arm = arm or arm_of(d)
    try:
        return _identity_e16(d) if arm == SBX_ARM else _identity_e17(d)
    except SystemExit as e:
        return {"error": "%s (%s)" % (NO_SAMPLES, e), "no_samples": True, "same_second_reorders": [], "reasons": [],
                "replay": REPLAY_E16 if arm == SBX_ARM else REPLAY_E17}


def _identity_e17(d):
    """E17's replay, vm_age_lease.mapping(): E16's restore/destroy replay with lease cgroups retired, same-second
    restores reordered when the samples need it (E17B-R53), and its validity reasons. Adds "obs_all" (mapping keeps the
    lease VMs' samples only) and "born"."""
    m = vm_age_lease.mapping(d)
    m["replay"] = REPLAY_E17
    if m.get("error"):
        return m
    m["obs_all"] = vm_age_lease.attribute(d, m["vms"], m["times"], {v["id"] for v in m["vms"]}, m["samples"])[0]
    m["born"] = {v["id"]: m["times"][v["born_i"]] for v in m["vms"]}
    return m


def _identity_e16(d):
    """E16's replay, vm_age.vms_of(): restore/destroy lines in log order through moca's LIFO cgroup free list, every
    destroyed VM's name pushed back (an sbx VM is never a lease), a sample belonging to the VM last born on its name
    unless that VM ended more than vm_age.FREE_TOL_S before it. E16 gives less than E17 (E16_LESS): its only validity
    measure is its own attributed / unattributed sample count, kept here, with a reason when any sample is
    unattributed."""
    try:
        vm_age.read_events(d)  # no worker.log or no restore lines: an error, as E17's mapping returns it
    except SystemExit as e:
        return {"error": str(e), "same_second_reorders": [], "replay": REPLAY_E16}
    samples = list(vm_age.read_samples(d))  # SystemExit without samples.jsonl: identity's no_samples
    st = {}
    per_vm = vm_age.vms_of(d, st)
    vms = vm_age.vm_table(st.pop("events"))  # the replay vms_of ran, for the ids and names; per_vm is in its order
    # vms_of gives each sample as (ts - born, bytes); born is whole seconds, so born + age is ts exactly
    obs_all = {v["id"]: sorted((v["born"] + age, val) for age, val in o) for v, o in zip(vms, per_vm)}
    att, un = st["attributed_samples"], st["unattributed_samples"]
    reasons = (["%d of %d sample(s) of cgroups holding no live VM per E16's LIFO replay" % (un, att + un)]
               if un else [])
    return {"error": None, "replay": REPLAY_E16, "replay_less": E16_LESS, "same_second_reorders": [], "vms": vms,
            "samples": samples, "obs_all": obs_all, "born": {v["id"]: v["born"] for v in vms}, "reasons": reasons,
            "attributed_samples": att, "unattributed_samples": un}


def slim(m):
    """What a row keeps of identity(d): the replay, the validity reasons, the same-second reorders and the error, which
    mapping_note prints, and E16's sample counts when the replay is E16's. The rest (samples, events, per-VM series) is
    GBs on a real cell C rung and is dropped."""
    if m is None:
        return None
    out = {"error": m.get("error"), "no_samples": bool(m.get("no_samples")), "replay": m.get("replay"),
           "reasons": list(m.get("reasons") or []), "same_second_reorders": list(m.get("same_second_reorders") or [])}
    out.update({k: m[k] for k in ("attributed_samples", "unattributed_samples") if k in m})
    return out


def mapping_note(m):
    """The per-rung table's VM-mapping cell: "ok", with the same-second reorders, or why it is not valid; E16's replay
    (e24-sbx) is named, since it checks less (E16_LESS)."""
    if m is None:
        return "-"
    if m.get("error"):
        return "no mapping: %s" % m["error"]
    re_n = len(m["same_second_reorders"])
    extra = ", %d same-second reorder(s)" % re_n if re_n else ""
    extra += ", E16 replay" if m.get("replay") == REPLAY_E16 else ""
    if m["reasons"]:
        return "INVALID (%d reason(s)%s): %s" % (len(m["reasons"]), extra, m["reasons"][0])
    return "ok" + extra


SUMMED = "summed"  # e24-sbx's memory basis: SPEC §11's sbx note (F3, user decision 2026-12-24)
NO_STANDBY = "none: e24-sbx's VMs cannot be identified (SPEC §11)"
NO_AGE = "not applicable: e24-sbx's VMs live for one Exec and cannot be identified (SPEC §11)"


def summed_memory(d, n, params):
    """SPEC §11 for e24-sbx (F3): no VM identity, so no session / standby split. Every reading is from samples.jsonl,
    per window sample, with no replay: "session_mib_per_session" is the window median of the summed vm_mem (every
    live VM cgroup's memory.current, standbys included) ÷ N; "live_vms_mean" the mean count of vm_mem's cgroups;
    "in_exec_mean" the mean of the worker's /stats inFlight (the Execs in flight at the sample), over the window
    samples that carry it (None when none does: the worker did not answer). A sample without vm_mem is left out, never
    read as 0; "standby_mib" is None and "standby_why" says why."""
    win = [s for s in vm_age.read_samples(d) if isinstance(s.get("vm_mem"), dict) and s.get("t") is not None
           and params["warmup_s"] <= s["t"] <= params["warmup_s"] + params["window_s"]]
    sums = [sum(s["vm_mem"].values()) for s in win]
    infl = [s["worker"]["inFlight"] for s in win
            if isinstance(s.get("worker"), dict) and isinstance(s["worker"].get("inFlight"), (int, float))]
    return {"basis": SUMMED, "mapping": None, "standby_mib": None, "standby_why": NO_STANDBY,
            "session_mib_per_session": statistics.median(sums) / MiB / n if sums and n else None,
            "live_vms_mean": statistics.mean(len(s["vm_mem"]) for s in win) if win else None,
            "in_exec_mean": statistics.mean(infl) if infl else None, "window_samples": len(win),
            "in_exec_samples": len(infl)}


def memory_per_session(d, n, params=None, m=None):
    """SPEC §11: the window median of the summed memory of the session VMs ÷ N, and of the standby VMs (not ÷ N).
    e24-sbx (the rung's arm: params' "arm", else arm_of(d)) has no split: summed_memory. The lease-mode arms: VM
    identity from identity(d); a VM is a session VM from its first use (first_use). With no valid mapping, or no lease
    start / exec line naming any VM (every VM would read as a standby), the MiB values are None (never guessed) and
    "reasons" says why. "mapping" is slim(identity(d)): no samples are kept."""
    params = params or judge._read_json(os.path.join(d, "params.json"))
    if (params.get("arm") or arm_of(d)) == SBX_ARM:
        return summed_memory(d, n, params)
    m = m or identity(d, params.get("arm"))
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


def rung_row(runs, n, seed, m=None):
    """One per-rung table row for rung N from a seeds.json seed entry ({seed, holds, label, dir}). m: the rung's
    identity(), when the caller has it (results.rung_work, for cell C's VM age too); a copy is passed on, so what
    memory_per_session adds to its reasons stays out of m."""
    d = local_dir(runs, seed["dir"])
    params = _maybe(judge._read_json, os.path.join(d, "params.json")) or {}
    record = _maybe(judge._read_json, os.path.join(d, "record.json")) or {}
    verdict = _maybe(judge._read_json, os.path.join(d, judge.VERDICT)) or {}
    samples = _maybe(judge._read_jsonl, judge._samples_path(d)) or []
    rul, guard = verdict.get("rule") or {}, verdict.get("guard") or {}
    ev = (label_mod.label(record, params, samples)["evidence"]
          if samples and "warmup_s" in params and "window_s" in params else {})
    mem = _maybe(memory_per_session, d, n, params, None if m is None else dict(m)) if samples and params else None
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


def vm_age_rung(d, runs, arm=None, m=None):
    """VM memory against VM age for one rung, E16's method (vm_age.per_bin's 5-minute bins per VM; per bin the median
    and p95 over the VMs seen in it; vm_age.growth from 20 to 60 min) on identity(d, arm)'s VMs. Ages count from each
    VM's restore line. None without restore lines; {"rung", "no_samples": True, "error"} when the rung has no
    samples.jsonl; with an invalid mapping the bins are empty and the reasons listed. "replay" names identity's replay.
    identity(d)'s samples are dropped on return. e24-sbx (arm, else arm_of(d)): no replay is run and nothing is read;
    {"rung", "arm", "not_applicable": True, "reason": NO_AGE}, no bins (SPEC §11). m: identity(d, arm) when the caller
    has it (results.rung_work), else it is run here."""
    arm = arm or arm_of(d)
    if arm == SBX_ARM:
        return {"rung": os.path.relpath(d, runs), "arm": arm, "not_applicable": True, "reason": NO_AGE}
    m = identity(d, arm) if m is None else m
    if m.get("no_samples"):
        return {"rung": os.path.relpath(d, runs), "no_samples": True, "error": m["error"]}
    if m.get("error"):
        return None
    out = {"rung": os.path.relpath(d, runs), "replay": m["replay"], "mapping_valid": not m["reasons"],
           "mapping_reasons": m["reasons"], "same_second_reorders": m["same_second_reorders"], "births": len(m["vms"]),
           "vms": 0,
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
    if r.get("not_applicable"):
        return "# VM memory against VM age -- %s\n\n%s: %s.\n" % (title, r["rung"], r["reason"])
    out = ["# VM memory against VM age -- " + title, "",
           "%d VMs with samples (%d restores) in %s; VM identity: %s (%s)." % (
               r["vms"], r["births"], r["rung"], REPLAY_TEXT[r["replay"]],
               "valid" if r["mapping_valid"] else "NOT valid: " + "; ".join(r["mapping_reasons"])),
           "growth_20_60_pct: %s (%d VMs seen at both 20 and 60 min; needs %d)." % (
               "-" if r["growth_20_60_pct"] is None else "%.1f" % r["growth_20_60_pct"], r["vms_20_60"],
               r["min_vms"]), "",
           "| age (min) | VMs | median MiB | p95 MiB |", "|---|---|---|---|"]
    for b, n, md, p in zip(r["bins_min"], r["vms_per_bin"], r["median_mib"], r["p95_mib"]):
        out.append("| %d | %d | %s | %s |" % (b, n, vm_age.fmt(md), vm_age.fmt(p)))
    return "\n".join(out) + "\n"


def _freq_slowdowns(calls, base):
    """SPEC §9's population: rule.slowdown against base of the window's ok calls of the CPU-executing classes planned
    at 10-60 s."""
    return [rule.slowdown(c, base) for c in holds.window_ok_calls(calls) if c.get("class") in CPU_CLASSES
            and FREQ_MS[0] <= c["planned_dur_ms"] - c.get("tail_ms", 0) <= FREQ_MS[1]]


def freq_slowdown(d):
    """SPEC §9: the median slowdown (rule.py's, against the rung's N = 1 baseline) of the window's ok calls of the
    CPU-executing classes planned at 10-60 s; None when the rung or its calls are missing."""
    try:
        params = judge._read_json(os.path.join(d, "params.json"))
        base = judge._read_json(judge._baseline_path(d, params))
        calls = judge._read_jsonl(os.path.join(d, "calls.jsonl"))
    except judge.RigError:
        return None
    xs = _freq_slowdowns(calls, base)
    return {"median": statistics.median(xs), "calls": len(xs)} if xs else None


def judged_probe(runs, entry, base):
    """(local dir, None) of the class probe a baseline's probe_runs entry ({dir, ok, calls}) names, or (None, why).
    A later calibration moves a probe aside (rung.sh: <dir>.prev-<utc>; ap-restore-default.sh: .ap-stopped-<utc>) and
    writes a new one under the name, so the name alone does not say which is the baseline's: every directory under the
    name or a renamed <name>.<suffix> is a candidate, and the one is the candidate whose in-window calls give the
    entry's counts and, for each class with a median, the baseline's class median (baseline.py's computation). None
    unless exactly one candidate matches (never the newest, never the live name by default)."""
    rig = (entry or {}).get("dir") if isinstance(entry, dict) else None
    if not rig:
        return None, "a probe_runs entry names no dir"
    want = local_dir(runs, rig)
    parent, name = os.path.split(want)
    try:
        names = sorted(n for n in os.listdir(parent) if n == name or n.startswith(name + "."))
    except OSError:
        names = []
    hits = []
    for n in names:
        p = os.path.join(parent, n)
        try:
            cs = [c for c in judge._read_jsonl(os.path.join(p, "calls.jsonl")) if c.get("in_window")]
        except judge.RigError:
            continue
        med, _ = holds.class_medians(cs)
        if (len(cs) == entry.get("calls") and len(holds.window_ok_calls(cs)) == entry.get("ok")
                and all((base.get("class_medians") or {}).get(k) == v for k, v in med.items())):
            hits.append(p)
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, "no directory under %s matches the baseline's %s" % (name, os.path.basename(rig))
    return None, "%d directories match the baseline's %s: %s" % (
        len(hits), os.path.basename(rig), ", ".join(os.path.basename(h) for h in hits))


def n1_freq_slowdown(d, runs):
    """The unsealed information beside SPEC §9's score: freq_slowdown's definition (CPU_CLASSES, planned 10-60 s,
    rule.slowdown against the rung's own baseline) applied to the calls of the N = 1 calibration's class probes that
    baseline lists (probe_runs, each found by judged_probe). {"median", "calls", "probes": [dir, ...]} or {"median":
    None, "why"}: a probe that cannot be identified leaves the median out (never a partial calibration)."""
    try:
        params = judge._read_json(os.path.join(d, "params.json"))
        base = judge._read_json(judge._baseline_path(d, params))
    except judge.RigError as e:
        return {"median": None, "why": str(e)}
    entries = base.get("probe_runs") or []
    if not entries:
        return {"median": None, "why": "the rung's baseline lists no probe_runs"}
    xs, probes = [], []
    for e in entries:
        p, why = judged_probe(runs, e, base)
        if p is None:
            return {"median": None, "why": why}
        probes.append(p)
        xs += _freq_slowdowns(judge._read_jsonl(os.path.join(p, "calls.jsonl")), base)
    if not xs:
        return {"median": None, "why": "no probe call of a CPU class planned at 10-60 s"}
    return {"median": statistics.median(xs), "calls": len(xs), "probes": probes}


ROBUST_MIN_CLASS = 100  # SPEC §11's robustness reading: a class with fewer long calls joins "pooled" (rule 4: 20)
ROBUST_DRAWS, ROBUST_SEED = 1000, 1  # bootstrap draws, random.Random's seed (a fresh generator per rung)
ROBUST_CI = (2.5, 97.5)  # the interval: these percentiles (holds.percentile, nearest rank) of the draws
HOLD, FAIL, NOISE = "hold", "fail", "within noise"
NONTAIL_RULES = ("no_failures", "no_refusals", "pace", "short_added")  # the sealed rules besides condition 4 (rule.py)


def seed_slowdowns(d):
    """[(class, slowdown)] of rung d's condition 4 calls (rule.long_calls_of, in calls.jsonl's order), rule.slowdown
    against the N = 1 baseline the rung was judged on (judge._baseline_path, as judge.py reads it). RigError when an
    input is missing."""
    params = judge._read_json(os.path.join(d, "params.json"))
    base = judge._read_json(judge._baseline_path(d, params))
    calls = judge._read_jsonl(os.path.join(d, "calls.jsonl"))
    return [(c.get("class"), rule.slowdown(c, base)) for c in rule.long_calls_of(calls)]


def seed_nontail_fails(d):
    """[rule, ...]: the NONTAIL_RULES rung d's sealed verdict failed (e24-verdict.json's rule.rules False; an
    unjudged None is not a failure). RigError or KeyError when the verdict or a rule is missing."""
    rules = judge._read_json(os.path.join(d, judge.VERDICT))["rule"]["rules"]
    return [r for r in NONTAIL_RULES if rules[r] is False]


def robust_verdict(lo, hi):
    """SPEC §11: hold when the interval's top is <= rule.TAIL_MAX, fail when its bottom is above it, else within
    noise."""
    if hi <= rule.TAIL_MAX:
        return HOLD
    if lo > rule.TAIL_MAX:
        return FAIL
    return NOISE


def _group_order(groups):
    """The groups' keys in a fixed order (a class may be None): what the bootstrap draws in and ties resolve by."""
    return sorted(groups, key=lambda k: (k is None, str(k)))


def bootstrap_worst(groups, draws=ROBUST_DRAWS, seed=ROBUST_SEED):
    """(lo, hi): ROBUST_CI's percentiles over draws of max over groups of the p95 (holds.percentile) of the group's
    values resampled with replacement, each group to its own size, in _group_order, from random.Random(seed)."""
    rng = random.Random(seed)
    keys = _group_order(groups)
    stats = [max(holds.percentile(rng.choices(groups[k], k=len(groups[k])), 95) for k in keys) for _ in range(draws)]
    return holds.percentile(stats, ROBUST_CI[0]), holds.percentile(stats, ROBUST_CI[1])


def robust_reading(pairs, min_class=ROBUST_MIN_CLASS):
    """SPEC §11's robustness reading of (class, slowdown) pairs (a rung's seeds pooled): rule.group_slowdowns with
    min_class, the worst group's p95 (ties: the first in _group_order) and bootstrap_worst's interval. {"group", "n",
    "p95", "lo", "hi", "reading", "calls", "groups": {group: {"n", "p95"}}}; None when there is no long call."""
    groups = rule.group_slowdowns(pairs, min_class)
    if not groups:
        return None
    p95 = {k: holds.percentile(v, 95) for k, v in groups.items()}
    worst = max(_group_order(groups), key=lambda k: p95[k])
    lo, hi = bootstrap_worst(groups)
    return {"group": worst, "n": len(groups[worst]), "p95": p95[worst], "lo": lo, "hi": hi,
            "reading": robust_verdict(lo, hi), "calls": sum(len(v) for v in groups.values()),
            "groups": {k: {"n": len(groups[k]), "p95": p95[k]} for k in _group_order(groups)}}


def robust_rung(runs, n, seeds):
    """The robustness reading of rung N from its seeds.json seed entries (the records the sealed verdict counted, a
    grace re-run's or a drift repeat's as the entry names it): their long calls pooled in the entries' order.
    {"n", "seeds": [seed, ...], "reading": robust_reading or None, "why", "nontail"}: a seed whose record or verdict
    cannot be read leaves the rung unread (never a partial pool), "why" naming it. When most of the seeds failed a
    non-tail rule (seed_nontail_fails), the rung reads FAIL whatever the interval says: the interval's own reading
    is kept as the reading's "tail_reading" and "nontail" names the rules ("no_refusals on 2 of 3 seeds"); else
    "nontail" is None."""
    out = {"n": n, "seeds": [s.get("seed") for s in seeds], "reading": None, "why": None, "nontail": None}
    pairs, fails = [], []
    for s in seeds:
        try:
            d = local_dir(runs, s["dir"])
            pairs += seed_slowdowns(d)
            fails.append(seed_nontail_fails(d))
        except (judge.RigError, OSError, KeyError, TypeError, AttributeError) as e:
            out["why"] = "seed %s: %s" % (s.get("seed"), e)
            return out
    out["reading"] = x = robust_reading(pairs)
    if x is None:
        out["why"] = "no long call"
    elif 2 * sum(1 for f in fails if f) > len(seeds):
        out["nontail"] = ", ".join("%s on %d of %d seeds" % (r, k, len(seeds))
                                   for r, k in ((r, sum(r in f for f in fails)) for r in NONTAIL_RULES) if k)
        x["tail_reading"], x["reading"] = x["reading"], FAIL
    return out


def robust_range(rungs):
    """N_max as a range from robust_rung results, by N: below the first rung that reads fail (or has no reading),
    "low" the highest hold and "high" the highest rung (None when there is none); "end" says what ended it: "fail",
    "no reading" or "top" (no fail among the rungs run: "high" is the highest rung run, not a measured limit), with
    "at" the rung that ended it (None at the top)."""
    low = high = None
    for r in sorted(rungs, key=lambda x: x["n"]):
        v = (r["reading"] or {}).get("reading")
        if v is None or v == FAIL:
            return {"low": low, "high": high, "end": "no reading" if v is None else "fail", "at": r["n"]}
        high = r["n"]
        if v == HOLD:
            low = r["n"]
    return {"low": low, "high": high, "end": "top", "at": None}


def fmt_robust_range(rg, lowest):
    """"low–high", one number when equal; a missing low reads "(below L)" with L the lowest rung run, both missing
    "below L"."""
    if rg["high"] is None:
        return "below %s" % lowest
    lo = "(below %s)" % lowest if rg["low"] is None else str(rg["low"])
    return str(rg["high"]) if rg["low"] == rg["high"] else "%s–%d" % (lo, rg["high"])


def window_clock(d, base_khz):
    """The rung's busy clock, rig/infolib.py clock's reading (SPEC §6): the mean aperf_mperf of perf.jsonl's rows whose
    whole sample [t0, t0 + secs] is inside the window [origin + warmup_s, origin + warmup_s + window_s] (origin:
    samples.jsonl's first ts - t_launch, else - t; the start compared floored) x base_khz / 1000. {"mhz", "rows",
    "aperf_mperf_mean", "aperf_mperf": the rows' values}; None without a window, a row inside it or base_khz."""
    try:
        params = judge._read_json(os.path.join(d, "params.json"))
        sp = judge._samples_path(d)
        with (gzip.open(sp, "rt") if sp.endswith(".gz") else open(sp)) as fh:
            first = json.loads(fh.readline())
        origin = float(first["ts"]) - float(first["t_launch"] if first.get("t_launch") is not None else first["t"])
        start = origin + params["warmup_s"]
        end = start + params["window_s"]
        rows = judge._read_jsonl(os.path.join(d, "perf.jsonl"))
    except (judge.RigError, OSError, EOFError, ValueError, KeyError, TypeError):
        return None
    am = []
    for r in rows:
        try:
            t0, secs, x = float(r["t0"]), float(r["secs"]), r.get("aperf_mperf")
        except (KeyError, TypeError, ValueError):
            continue
        if x is not None and t0 >= math.floor(start) and t0 + secs <= end:
            am.append(float(x))
    if not am or not base_khz:
        return None
    mean = math.fsum(am) / len(am)
    return {"mhz": mean * float(base_khz) / 1000.0, "rows": len(am), "aperf_mperf_mean": mean, "aperf_mperf": am}
