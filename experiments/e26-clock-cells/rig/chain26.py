"""chain26.py -- the JSON reads and checks of experiments/e26-clock-cells/rig/chain.sh (PLAN Task 8). Stdlib only.
E24's chainlib.py (sealed, start, sha-write, sha-check, cal-dirs) is used as it is; this adds only what E26 needs.

  python3 chain26.py act JSON
      -> verdict.py next's action as one line "DO N SEED TAG WARMUP_X K_X WHY" ("-" for a missing field; WHY is the
         rest of the line). Exit 2 when JSON is not an action.
  python3 chain26.py verdict RUNG_DIR
      -> "HOLDS LABEL" from RUNG_DIR's e24-verdict.json (true|false|null, the label or -). Exit 3 without one, or with
         its rig_error set.
  python3 chain26.py n1check --baseline BASELINE_JSON --pred PRED --point POINT --arm ARM --out OUT [--info] DIR...
      -> SPEC §6.5's N = 1 check rung: per class with at least MIN_CLASS_CALLS (20) in-window ok calls pooled over the
         probe DIRs, the median added latency (E15's holds.py) against BASELINE_JSON's class_medians; beyond when the
         difference exceeds PRED's n1_thresholds[POINT][ARM][class] (ms: min(1000, max(50, 3 x B_class)), B_class
         the class's N = 1 jitter in the live calibration's probe runs, the user's rulings of 2026-12-31; committed
         with the seal,
         analysis/make_thresholds.py). OUT gets every class's numbers. Exit 0 every
         class within, 1 a class beyond (each printed), 3 a rig error: no such probe call, no threshold table for
         POINT/ARM, a class with no threshold or no baseline median (OUT's "missing"). A class with fewer
         than 20 ok calls is not judged: OUT lists it under "unjudged" with its count. --info (X2's deep and
         shallow settings, whose N = 1 medians are reported, not gated): OUT is written with the thresholds that exist, and the exit is 0 unless the
         probes cannot be read.
  python3 chain26.py manip SETTING RUNG_DIR OUT
      -> SPEC §6.4's manipulation check on the rung's cpuidle-start.json and cpuidle-end.json (analysis/cstates.py
         residency): deep passes when POLL + C1 + C1E are under MANIP_MAX (5%) of idle time, shallow when C6 is. OUT
         gets the shares. Exit 0 pass, 1 fail, 3 when the snapshots cannot be read; base has no check (exit 0).
  python3 chain26.py pinned SYS KHZ
      -> exit 0 when every online cpufreq policy (E24's turbo.sh offline() skips the inactive ones: SMT off) reads
         scaling_min_freq = scaling_max_freq = KHZ, and at least one does; one line of counts either way.
  python3 chain26.py policies SYS
      -> one line "policyN MIN MAX" per cpufreq policy under SYS/devices/system/cpu/cpufreq (scaling_min_freq and
         scaling_max_freq; "-" where a file cannot be read, as an offline CPU's policy), in policy order. chain.sh
         snapshots it at a pinned stage's start and compares it, whole, after the restore.
"""
import argparse
import glob
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "analysis"))  # the repo's e26-clock-cells/ and the rig's src/e26/
from _e24 import holds  # noqa: E402
from cstates import residency  # noqa: E402

MIN_CLASS_CALLS = 20  # SPEC §6.5: a class median with at least 20 calls
MANIP_MAX = 0.05  # SPEC §6.4: under 5% of idle time
DEEP_OFF = ("POLL", "C1", "C1E")
SHALLOW_OFF = ("C6",)
RIG_ERROR = 3


def load(p):
    with open(p) as f:
        return json.load(f)


def dump(obj, p):
    with open(p, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")


def rig_error(msg):
    print("chain26: rig error: %s" % msg, file=sys.stderr)
    sys.exit(RIG_ERROR)


def cmd_act(line):
    try:
        a = json.loads(line)
        do = a["do"]
    except (ValueError, KeyError, TypeError):
        print("chain26: not an action: %r" % line, file=sys.stderr)
        sys.exit(2)

    def f(k):
        v = a.get(k)
        return "-" if v is None else str(v)

    print(" ".join([do, f("n"), f("seed"), f("tag"), f("warmup_x"), f("k_x"), f("why")]))


def cmd_verdict(d):
    try:
        v = load(os.path.join(d, "e24-verdict.json"))
    except (OSError, ValueError) as e:
        rig_error("%s: no e24-verdict.json (%s)" % (d, e))
    if v.get("rig_error"):
        rig_error("%s: %s" % (d, v["rig_error"]))
    lab = v.get("label")
    if isinstance(lab, dict):  # E24's judge writes a failing rung's label as {"label": ..., "evidence": {...}}
        lab = lab.get("label")
    print(json.dumps(v.get("holds")), lab or "-")


def cmd_counts(d):
    """Whether RUNG_DIR's record counts: "yes", or "no: drift repeat" when verdict.py's R13 drift rule will ask for its
    footprint-drift repeat (repeat_required on a first run below the age check's warm-up). A record that does not count
    is not judged on its label: verdict.py next asks for the repeat, and the repeat's record is the one that counts."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis"))
    import verdict as V
    name = os.path.basename(os.path.normpath(d))
    if "-repeat" not in name and V._needs_drift(d):
        print("no: drift repeat")
    else:
        print("yes")


def _probe_calls(dirs):
    calls = []
    for d in dirs:
        p = os.path.join(d, "calls.jsonl")
        try:
            with open(p) as f:
                calls += [json.loads(x) for x in f if x.strip()]
        except (OSError, ValueError) as e:
            rig_error("%s: %s" % (p, e))
    return calls


def cmd_n1check(argv):
    ap = argparse.ArgumentParser(prog="chain26.py n1check")
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--point", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--info", action="store_true")
    ap.add_argument("dirs", nargs="+")
    a = ap.parse_args(argv)
    calls = _probe_calls(a.dirs)
    meds, _ = holds.class_medians(calls, min_n=MIN_CLASS_CALLS)
    if not meds:
        rig_error("no class with %d in-window ok probe calls in %s" % (MIN_CLASS_CALLS, " ".join(a.dirs)))
    try:
        base = load(a.baseline).get("class_medians") or {}
    except (OSError, ValueError) as e:
        rig_error("baseline %s: %s" % (a.baseline, e))
    try:
        table = ((load(a.pred).get("n1_thresholds") or {}).get(a.point) or {}).get(a.arm)
    except (OSError, ValueError) as e:
        rig_error("predictions %s: %s" % (a.pred, e))
    if table is None and not a.info:
        rig_error("no n1_thresholds.%s.%s in %s (the threshold table is committed with the seal)"
                  % (a.point, a.arm, a.pred))
    table = table or {}
    counts = {}
    for c in holds.window_ok_calls(calls):
        counts[c.get("class")] = counts.get(c.get("class"), 0) + 1
    unjudged = [{"class": k, "ok_calls": counts[k], "why": "fewer than %d in-window ok calls" % MIN_CLASS_CALLS}
                for k in sorted(counts, key=str) if k not in meds]
    rows, beyond, missing = {}, [], []
    for cls in sorted(meds):
        b, t = base.get(cls), table.get(cls)
        diff = None if b is None else meds[cls] - b
        out = None if diff is None or t is None else abs(diff) > float(t)
        rows[cls] = {"median_ms": meds[cls], "baseline_ms": b, "diff_ms": diff, "threshold_ms": t, "beyond": out}
        if out:
            beyond.append(cls)
        if b is None or t is None:
            missing.append(cls)
    dump({"point": a.point, "arm": a.arm, "baseline": a.baseline, "dirs": a.dirs, "min_class_calls": MIN_CLASS_CALLS,
          "info": a.info, "classes": rows, "beyond": beyond, "missing": missing, "unjudged": unjudged}, a.out)
    if a.info:
        print("info: %d classes (%s)" % (len(rows), a.out))
        return
    if missing:
        rig_error("class(es) %s have no %s (%s)" % (", ".join(missing), "baseline median or threshold", a.out))
    for cls in beyond:
        r = rows[cls]
        print("beyond %s median %.1f ms baseline %.1f ms diff %+.1f ms threshold %s ms"
              % (cls, r["median_ms"], r["baseline_ms"], r["diff_ms"], r["threshold_ms"]))
    if beyond:
        sys.exit(1)
    print("within: %d classes (%s)" % (len(rows), a.out))


def cmd_manip(setting, d, out):
    off = {"deep": DEEP_OFF, "shallow": SHALLOW_OFF}.get(setting)
    if setting == "base":
        print("base: no check")
        return
    if off is None:
        print("chain26: manip: unknown setting %r" % setting, file=sys.stderr)
        sys.exit(2)
    try:
        sh = residency(os.path.join(d, "cpuidle-start.json"), os.path.join(d, "cpuidle-end.json"))
    except (OSError, ValueError, KeyError, TypeError) as e:
        rig_error("%s: no residency (%s)" % (d, e))
    gone = [s for s in off if s not in sh]
    if gone:
        rig_error("%s: no state %s in the cpuidle snapshots" % (d, ", ".join(gone)))
    share = sum(sh[s] for s in off)
    ok = share < MANIP_MAX
    dump({"setting": setting, "dir": d, "states": list(off), "share": share, "max": MANIP_MAX, "pass": ok,
          "residency": sh}, out)
    print("%s %s share %.4f (max %.2f)" % ("pass" if ok else "fail", "+".join(off), share, MANIP_MAX))
    sys.exit(0 if ok else 1)


def _rd(p):
    try:
        with open(p) as f:
            return f.readline().strip() or "-"
    except OSError:
        return "-"


def cmd_policies(sys_root):
    ps = glob.glob(os.path.join(sys_root, "devices", "system", "cpu", "cpufreq", "policy*"))
    key = lambda p: int(re.sub(r"\D", "", os.path.basename(p)) or -1)  # noqa: E731
    for p in sorted((p for p in ps if os.path.isdir(p)), key=key):
        print(os.path.basename(p), _rd(os.path.join(p, "scaling_min_freq")), _rd(os.path.join(p, "scaling_max_freq")))


def _offline(sys_root, p):
    """E24's turbo.sh offline(): a policy with an affected_cpus file that cannot be read, or whose CPUs all read
    online 0 (no online file: online). No affected_cpus file: online."""
    a = os.path.join(p, "affected_cpus")
    if not os.path.exists(a):
        return False
    try:
        cpus = open(a).read().split()
    except OSError:
        return True
    cpu = os.path.join(sys_root, "devices", "system", "cpu")
    return all(_rd(os.path.join(cpu, "cpu%s" % c, "online")) == "0" for c in cpus)


def cmd_pinned(sys_root, khz):
    """Exit 0 when every online policy (turbo.sh's: offline ones skipped) reads min = max = KHZ, and there is one."""
    ps = glob.glob(os.path.join(sys_root, "devices", "system", "cpu", "cpufreq", "policy*"))
    on = [p for p in ps if os.path.isdir(p) and not _offline(sys_root, p)]
    bad = [os.path.basename(p) for p in on
           if (_rd(os.path.join(p, "scaling_min_freq")), _rd(os.path.join(p, "scaling_max_freq"))) != (khz, khz)]
    print("%d online policies, %d not at %s kHz%s" % (len(on), len(bad), khz, (": " + " ".join(sorted(bad)[:8])) if bad else ""))
    sys.exit(0 if on and not bad else 1)


if __name__ == "__main__":
    cmds = ("act", "verdict", "counts", "n1check", "manip", "policies", "pinned")
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        sys.exit("usage: chain26.py %s ..." % "|".join(cmds))
    c, rest = sys.argv[1], sys.argv[2:]
    if c == "act":
        cmd_act(*rest)
    elif c == "verdict":
        cmd_verdict(*rest)
    elif c == "counts":
        cmd_counts(*rest)
    elif c == "n1check":
        cmd_n1check(rest)
    elif c == "manip":
        cmd_manip(*rest)
    elif c == "pinned":
        cmd_pinned(*rest)
    else:
        cmd_policies(*rest)
