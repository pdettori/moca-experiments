#!/usr/bin/env python3
"""E19 Stage A per-cell analysis (SPEC §5.3, §6; PLAN step 6).

    python3 -I stage_a.py cycles --dir CELL --arm ARM --t T     > CELL/cycles.json
    python3 -I stage_a.py brief CELL/cycles.json                 (one line, for the runner's log)
    python3 -I stage_a.py summary ROOT                           > ROOT/summary.json  (every ROOT/<arm>/t<T>/<class>/)

A cell holds calls.jsonl, samples.jsonl, worker.log and, for lease arms, pauser.jsonl. One cycle per session but the
warm-up (session ...-00):
  F_ms, S_ms        call 2's and call 3's observed_ms (the driver's)
  resume_ms         the pauser's PATCH Resumed plus its GET / check, or 0 for an arm that never pauses
  F_total_ms        resume_ms + F_ms (SPEC §6)
  before_F          the last sample of the session's VM in (call 1's end + 1 s, F's send - 0.5 s]: own (E20's own
                    memory), swap (memory.swap.current), the zram ratio mem_used_total / orig_data_size at that
                    sample, and net = own + swap x ratio (SPEC §6)
  plus25            own at call 1's end + 25 s, before the guest's 30 s drop (the drop is read from the fall in own
                    memory: SPEC §5.3's fallback)
  fault             the pauser's F fault, or a contamination flag (below), or None
Contamination (SPEC §5.3, as clarified in v0.3.2): a VM's memory.swap.current may rise only inside its own act
window (the pauser's act to its resume); a rise outside one flags every cycle whose span holds it. The host's swap in
use (SwapTotal - SwapFree) must not exceed the VMs' summed memory.swap.current by more than 8 MiB at any sample; a
sample over that flags the cycles whose span holds it.
"""
import argparse
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "..", "e20-pmem-dax-rootfs", "analysis"), os.path.join(HERE, "..", "..", "e20", "analysis")):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)
        break
import phase0_readings as R  # noqa: E402

MIB = 1 << 20
HOST_SWAP_TOL = 8 * MIB
LEASE_ARMS = ("lease", "lease-dax", "lease-pause", "lease-reclaim-noswap", "lease-zram", "lease-zram-dax",
              "lease-zram-full", "lease-zram-anon")


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, math.ceil(0.95 * len(xs)) - 1)] if xs else None


def med(xs):
    return statistics.median(xs) if xs else None


def load_jsonl(path):
    if not os.path.exists(path):
        return []
    return [json.loads(l) for l in open(path) if l.strip()]


def vm_reading(tick, vid):
    vm = R.the_vm(tick, vid) if tick else None
    if vm is None:
        return None
    own = R.own(vm)
    swap = vm.get("swap_current") or 0
    z = tick.get("zram") or {}
    ratio = (z["mem_used_total"] / z["orig_data_size"]) if z.get("orig_data_size") else None
    net = own + swap * (ratio if ratio is not None else 0.0)
    return {"t": tick["t"], "own": own, "swap": swap, "zram_ratio": ratio, "net": net,
            "swap_max": vm.get("swap_max"), "cg": vm.get("cg"), "pin": tick.get("pin")}


def last_with(samples, vid, lo, hi):
    best = None
    for s in samples:
        if lo < s["t"] <= hi and R.the_vm(s, vid):
            best = s
    return best


def windows(pauser):
    """{vm: [(act_t, resume_t)]} in epoch seconds, from the pauser's act and resume rows."""
    acts, out = {}, {}
    for r in pauser:
        if r.get("event") == "act" and "pause_ms" in r:
            acts[r["vm"]] = r["t_ms"] / 1000.0 - (r.get("reclaim_ms", 0) + r.get("pause_ms", 0)) / 1000.0
        elif r.get("event") == "resume" and r["vm"] in acts:
            out.setdefault(r["vm"], []).append((acts.pop(r["vm"]), r["t_ms"] / 1000.0))
    for vm, t0 in acts.items():  # paused and never resumed: open to the end
        out.setdefault(vm, []).append((t0, float("inf")))
    return out


def contamination(samples, wins, pad_s=1.5):
    """[(t, kind, detail)]: swap rises outside a VM's act window, and host swap not held by the VMs."""
    out, prev = [], {}
    for s in samples:
        total = 0
        for v in s.get("vms", []):
            sw = v.get("swap_current")
            if sw is None:
                continue
            total += sw
            key = (v.get("cg"), v.get("vm_id"))
            if key in prev and sw > prev[key]:
                inside = any(a - pad_s <= s["t"] <= b + pad_s for a, b in wins.get(v.get("vm_id"), []))
                if not inside:
                    out.append((s["t"], "swap_rise_outside_window", {"vm": v.get("vm_id"), "cg": v.get("cg"),
                                                                    "from": prev[key], "to": sw}))
            prev[key] = sw
        h = s.get("host") or {}
        in_any = any(a - pad_s <= s["t"] <= b + pad_s for ws in wins.values() for a, b in ws)
        # Inside any act window pages are moving into zram, and meminfo runs ahead of the cgroup counter (the gate's
        # lease-zram-anon cell): the host check covers the samples outside every window.
        if not in_any and "SwapTotal" in h and "SwapFree" in h:
            used = h["SwapTotal"] - h["SwapFree"]
            # One-sided: swap beyond the VMs' sum is held outside them. The other way is the read skew while a VM
            # faults pages back in (meminfo and the cgroups are read a moment apart): seen on the smoke run.
            if used - total > HOST_SWAP_TOL:
                out.append((s["t"], "host_swap_not_vms", {"host_used": used, "vms": total}))
    return out


def cycles(cell, arm, t_s):
    calls = R.load_calls(os.path.join(cell, "calls.jsonl"))
    samples = R.load_samples(os.path.join(cell, "samples.jsonl"))
    pauser = load_jsonl(os.path.join(cell, "pauser.jsonl"))
    wl = os.path.join(cell, "worker.log")
    vmmap = R.lease_vms(wl) if arm in LEASE_ARMS else R.exec_vms(wl)
    prow = {}
    for r in pauser:
        if r.get("session"):
            prow.setdefault(r["session"], {}).setdefault(r["event"], r)
    wins = windows(pauser)
    flags = contamination(samples, wins)
    by = {}
    for c in calls:
        by.setdefault(c["session"], []).append(c)
    out = []
    # The warm-up is the first session in send order, as in E20's phase1_summary.py: the driver does not replay
    # the corpus's sessions in file order, so the corpus's ...-00 is not necessarily the first to run.
    first = min(by, key=lambda k: min(c["send_epoch"] for c in by[k])) if by else None
    for sess, cs in sorted(by.items()):
        cs.sort(key=lambda c: c["call"])
        warm = sess == first
        if len(cs) < 5:
            out.append({"session": sess, "warmup": warm, "ok": False, "fault": "short_session", "calls": len(cs)})
            continue
        c1, F, S = cs[1], cs[2], cs[3]
        vid = vmmap.get(sess)
        pr = prow.get(sess, {})
        fr, act, res = pr.get("F"), pr.get("act"), pr.get("resume")
        resume_ms = (res or {}).get("resume_ms") or 0
        fault = (fr or {}).get("fault")
        if arm in LEASE_ARMS and arm not in ("lease", "lease-dax") and fr is None:
            fault = fault or "no_pauser_row"
        span = (cs[0]["send_epoch"], cs[-1]["end_epoch"])
        cf = [f for f in flags if span[0] <= f[0] <= span[1]]
        if cf and fault is None:
            fault = cf[0][1]
        bf = None
        if arm in LEASE_ARMS:
            bf = vm_reading(last_with(samples, vid, c1["end_epoch"] + 1.0, F["send_epoch"] - 0.5), vid)
        p25 = None
        if arm in LEASE_ARMS:
            p25 = vm_reading(R.first_at(samples, c1["end_epoch"] + 25), vid)
        out.append({
            "session": sess, "warmup": warm, "vm": sorted(vid) if isinstance(vid, (set, frozenset)) else vid,
            "ok": all(c.get("status") == "ok" for c in cs), "fault": fault,
            "statuses": [c.get("status") for c in cs],
            "call1_end": c1["end_epoch"], "F_send": F["send_epoch"], "idle_s": F["send_epoch"] - c1["end_epoch"],
            "F_ms": F["observed_ms"], "S_ms": S["observed_ms"], "resume_ms": resume_ms,
            "F_total_ms": F["observed_ms"] + resume_ms,
            "before_F": bf, "plus25": p25,
            "act": {k: act.get(k) for k in ("late_ms", "pause_ms", "reclaim_ms", "reclaim_stime_s", "reclaim_result",
                                            "before", "after", "swap_max_after", "error")} if act else None,
            "resume": {k: res.get(k) for k in ("late_ms", "resume_ms", "state", "error")} if res else None,
            "contamination": [{"t": f[0], "kind": f[1], **f[2]} for f in cf],
        })
    return {"arm": arm, "t_s": t_s, "cycles": out, "contamination": [{"t": f[0], "kind": f[1], **f[2]} for f in flags]}


def samples_of(doc):
    """The cycles that count: not the warm-up, ok, and without a fault."""
    return [c for c in doc["cycles"] if not c.get("warmup") and c.get("ok") and not c.get("fault")]


def cell_summary(doc):
    all_ = [c for c in doc["cycles"] if not c.get("warmup")]
    good = samples_of(doc)

    def col(f):
        return [f(c) for c in good if f(c) is not None]

    def mib(xs):
        return [x / MIB for x in xs]

    s = {"arm": doc["arm"], "t_s": doc["t_s"], "cycles": len(all_), "good": len(good),
         "failed": sum(1 for c in all_ if not c.get("ok")),
         "faults": sorted({c["fault"] for c in all_ if c.get("fault")}),
         "fault_share": (sum(1 for c in all_ if c.get("fault")) / len(all_)) if all_ else None,
         "contamination": len(doc.get("contamination", []))}
    for k in ("F_ms", "S_ms", "F_total_ms", "resume_ms", "idle_s"):
        xs = col(lambda c, k=k: c.get(k))
        s[k] = {"median": med(xs), "p95": p95(xs), "n": len(xs)}
    for k in ("own", "net", "swap"):
        xs = mib(col(lambda c, k=k: (c.get("before_F") or {}).get(k)))
        s[f"before_F_{k}_mib"] = {"median": med(xs), "p95": p95(xs), "n": len(xs)}
    xs = mib(col(lambda c: (c.get("plus25") or {}).get("own")))
    s["plus25_own_mib"] = {"median": med(xs), "n": len(xs)}
    ratios = col(lambda c: (c.get("before_F") or {}).get("zram_ratio"))
    s["zram_ratio"] = {"median": med(ratios), "n": len(ratios)}
    freed = col(lambda c: ((c.get("act") or {}).get("before") or {}).get("current") -
                ((c.get("act") or {}).get("after") or {}).get("current")
                if (c.get("act") or {}).get("after") else None)
    s["reclaim_freed_mib"] = {"median": med(mib(freed)), "n": len(freed)}
    rms = col(lambda c: (c.get("act") or {}).get("reclaim_ms"))
    s["reclaim_ms"] = {"median": med(rms), "p95": p95(rms), "n": len(rms)}
    return s


def summary(root):
    out = {}
    for d, _, files in sorted(os.walk(root)):
        if "cycles.json" in files:
            doc = json.load(open(os.path.join(d, "cycles.json")))
            rel = os.path.relpath(d, root)  # <arm>/t<T>/<class>
            out[rel] = cell_summary(doc)
    return out


def brief(path):
    s = cell_summary(json.load(open(path)))

    def f(x):
        return "-" if x is None else f"{x:.1f}"

    return (f"{s['cycles']} cycles, {s['good']} good, {s['failed']} failed, faults {s['faults'] or 'none'}; "
            f"F_total median {f(s['F_total_ms']['median'])} ms; net before F median "
            f"{f(s['before_F_net_mib']['median'])} MiB (own {f(s['before_F_own_mib']['median'])})")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cycles")
    c.add_argument("--dir", required=True)
    c.add_argument("--arm", required=True)
    c.add_argument("--t", type=int, required=True)
    b = sub.add_parser("brief")
    b.add_argument("path")
    s = sub.add_parser("summary")
    s.add_argument("root")
    a = ap.parse_args(argv)
    if a.cmd == "cycles":
        json.dump(cycles(a.dir, a.arm, a.t), sys.stdout, indent=1, default=str)
    elif a.cmd == "brief":
        print(brief(a.path))
    else:
        json.dump(summary(a.root), sys.stdout, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
