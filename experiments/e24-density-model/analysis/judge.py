"""E24's per-rung judge (SPEC §4, §5). CLI: judge.py RUNG_DIR ARM [--guard-only]. Stdlib only.

Writes RUNG_DIR/e24-verdict.json: holds and the rule's detail (rule.py), the what-ran-out label (label.py) only when the
rung fails, the resident lease guard, and rig_error. Exit 0 when a verdict was written, hold or fail; exit 3 on a rig
error (a tripped guard, a missing or unreadable input), with holds null and a one-line reason on stderr.

The guard (SPEC §5) applies to e24-resident only: over every sample of the rung, warm-up included, the worker's
leaseEnds for any reason but "reset" and its budgetEvictions must not move, and every resets.jsonl line must be ok.
main marshals /stats with omitempty (remote-worker/cmd/microvm-worker/main.go: leaseEnds,omitempty), so a worker
sample without leaseEnds means no lease has ended yet: every reason counts as 0, as does a missing budgetEvictions
(ruling R23). It fails closed: no sample with a worker object at all ("guard blind: no worker stats": the stats
endpoint never answered), and any counter that goes down from one worker sample to the next, reset and
budgetEvictions included ("counter went backwards": a restarted worker counts from 0 again, its map emptied), are rig
errors too. For the other arms the same deltas are recorded with ok true and nothing judged. main's /stats has no
cache-drop counter: the banner's lease_cache_drop=off (rung.sh) is the only cache-drop check.

--guard-only (the N = 1 calibration seeds, class probes and the banner rung, where a rule verdict means nothing): reads
samples.jsonl and resets.jsonl only, writes holds null, rule null and the guard block (guard_only true); exit 3 on a
trip or a missing input, else 0.

The rung's N = 1 baseline is RUNG_DIR/baseline.json when it exists (rung.sh under E24=1 copies the one it was judged on
there at the rung's start; later calibrations overwrite the live one), else params.json's baseline_path.
"""
import argparse
import gzip
import json
import os
import sys

import label as label_mod
import rule

ARMS = ("e24-resident", "e24-sbx", "e24-lease", "control")
RESIDENT_ARM = "e24-resident"
RESET = "reset"  # the one lease end a resident rung expects: the driver's --lease-end-reset at a session's end
VERDICT = "e24-verdict.json"
EXIT_RIG_ERROR = 3


class RigError(Exception):
    pass


def _read_json(path):
    """A JSON object file; missing, unreadable or not an object is a rig error."""
    name = os.path.basename(path)
    try:
        with open(path) as f:
            obj = json.load(f)
    except OSError as e:
        raise RigError("%s: %s" % (name, e.strerror or e))
    except ValueError as e:
        raise RigError("%s: not JSON (%s)" % (name, e))
    if not isinstance(obj, dict):
        raise RigError("%s: not a JSON object" % name)
    return obj


def _read_jsonl(path):
    """Like E15's record.read_jsonl, a line that does not parse is skipped (a cut last line), but a missing or
    unreadable file is a rig error. A .gz path is read through gzip."""
    out = []
    try:
        with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except (OSError, EOFError) as e:
        raise RigError("%s: %s" % (os.path.basename(path), getattr(e, "strerror", None) or e))
    return out


def _samples_path(rung_dir):
    """samples.jsonl, or samples.jsonl.gz after pull."""
    plain = os.path.join(rung_dir, "samples.jsonl")
    gz = plain + ".gz"
    return gz if not os.path.exists(plain) and os.path.exists(gz) else plain


def _baseline_path(rung_dir, params):
    """The rung's N = 1 baseline: the copy in the rung dir (rung.sh, E24=1) when there is one, else params.json's
    baseline_path, as record.py reads it (a relative path is the rung dir's). A rung whose params.json has no
    baseline_path ran without one: a rig error, copy or not."""
    p = params.get("baseline_path")
    if not p:
        raise RigError("params.json has no baseline_path")
    copy = os.path.join(rung_dir, "baseline.json")
    if os.path.exists(copy):
        return copy
    return p if os.path.isabs(p) else os.path.join(rung_dir, p)


def _workers(samples):
    return [s["worker"] for s in samples if isinstance(s.get("worker"), dict)]


def _backwards(workers):
    """The counters that go down from one worker sample to the next: leaseEnds reasons by name, and budgetEvictions
    (a key absent counts as 0)."""
    out = set()
    for prev, cur in zip(workers, workers[1:]):
        a, b = prev.get("leaseEnds") or {}, cur.get("leaseEnds") or {}
        out.update(k for k in set(a) | set(b) if b.get(k, 0) < a.get(k, 0))
        if cur.get("budgetEvictions", 0) < prev.get("budgetEvictions", 0):
            out.add("budgetEvictions")
    return sorted(out)


def resident_guard(samples, resets):
    """{"ok", "lease_ends": {reason: delta}, "budget_evictions_delta", "resets_failed", "blind", "backwards"}, as
    judged for e24-resident. A delta is the last sample's worker counter minus the first's (a key absent counts as 0),
    over the samples that carry worker stats; a worker object without leaseEnds (omitempty: no lease ended yet) counts
    every reason as 0. blind: no sample carries a worker object at all (then budget_evictions_delta is None).
    backwards: the counters that went down between two worker samples. ok is false on any non-zero delta for a reason
    other than reset, a non-zero budgetEvictions delta, a reset line not ok, blind, or any counter backwards."""
    resets_failed = sum(1 for r in resets if r.get("ok") is not True)
    workers = _workers(samples)
    if not workers:
        return {"ok": False, "lease_ends": {}, "budget_evictions_delta": None, "resets_failed": resets_failed,
                "blind": True, "backwards": []}
    first, last = workers[0], workers[-1]
    a, b = first.get("leaseEnds") or {}, last.get("leaseEnds") or {}
    lease_ends = {k: b.get(k, 0) - a.get(k, 0) for k in sorted(set(a) | set(b))}
    evictions = last.get("budgetEvictions", 0) - first.get("budgetEvictions", 0)
    backwards = _backwards(workers)
    ok = (all(v == 0 for k, v in lease_ends.items() if k != RESET) and evictions == 0 and resets_failed == 0
          and not backwards)
    return {"ok": ok, "lease_ends": lease_ends, "budget_evictions_delta": evictions, "resets_failed": resets_failed,
            "blind": False, "backwards": backwards}


def _guard_reason(guard):
    if guard["blind"]:
        return "resident guard: guard blind: no worker stats"
    parts = []
    if guard["backwards"]:
        parts.append("counter went backwards: %s" % ", ".join(guard["backwards"]))
    ends = ["%s=%s" % (k, v) for k, v in guard["lease_ends"].items() if k != RESET and v > 0]
    if ends:
        parts.append("lease ends %s" % ", ".join(ends))
    if guard["budget_evictions_delta"] > 0:
        parts.append("budget evictions %s" % guard["budget_evictions_delta"])
    if guard["resets_failed"]:
        parts.append("%d failed reset(s) in resets.jsonl" % guard["resets_failed"])
    return "resident guard: " + "; ".join(parts)


def _check(record, params, baseline):
    cond = record.get("conditions")
    if not isinstance(cond, dict) or any(k not in cond for k in ("no_failures", "no_refusals", "pace")):
        raise RigError("record.json has no conditions no_failures/no_refusals/pace")
    for k in ("warmup_s", "window_s"):
        if not isinstance(params.get(k), (int, float)):
            raise RigError("params.json has no %s" % k)
    if "global_median_ms" not in baseline:
        raise RigError("baseline.json is not a class-matched baseline (no global_median_ms)")


def _resets(rung_dir, arm):
    """resets.jsonl: required for e24-resident (the driver's --lease-end-reset writes it), optional otherwise."""
    path = os.path.join(rung_dir, "resets.jsonl")
    return _read_jsonl(path) if os.path.exists(path) or arm == RESIDENT_ARM else []


def _guard(samples, resets, arm, verdict):
    """The guard into verdict; RigError when it trips (e24-resident only)."""
    guard = resident_guard(samples, resets)
    if arm != RESIDENT_ARM:
        guard["ok"] = True  # recorded, not judged
    verdict["guard"] = guard
    return guard


def judge(rung_dir, arm, verdict):
    """Fill verdict in place; raise RigError on a rig error (verdict keeps what was computed before it)."""
    record = _read_json(os.path.join(rung_dir, "record.json"))
    params = _read_json(os.path.join(rung_dir, "params.json"))
    calls = _read_jsonl(os.path.join(rung_dir, "calls.jsonl"))
    samples = _read_jsonl(_samples_path(rung_dir))
    baseline = _read_json(_baseline_path(rung_dir, params))
    _check(record, params, baseline)
    resets = _resets(rung_dir, arm)

    guard = _guard(samples, resets, arm, verdict)
    verdict["rule"] = rule.judge_rule(record, calls, baseline)
    if not guard["ok"]:
        raise RigError(_guard_reason(guard))
    verdict["holds"] = verdict["rule"]["holds"]
    if verdict["holds"] is False:
        verdict["label"] = label_mod.label(record, params, samples)


def judge_guard_only(rung_dir, arm, verdict):
    """--guard-only: the guard alone, from samples.jsonl and resets.jsonl; holds and rule stay null."""
    samples = _read_jsonl(_samples_path(rung_dir))
    resets = _resets(rung_dir, arm)
    if not _guard(samples, resets, arm, verdict)["ok"]:
        raise RigError(_guard_reason(verdict["guard"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description="E24 per-rung judge: writes RUNG_DIR/%s" % VERDICT)
    ap.add_argument("rung_dir")
    ap.add_argument("arm", choices=ARMS)
    ap.add_argument("--guard-only", action="store_true",
                    help="the resident guard alone (N = 1 calibration seeds, class probes): holds stays null")
    a = ap.parse_args(argv)

    verdict = {"holds": None, "rule": None, "label": None, "guard": None, "rig_error": None}
    if a.guard_only:
        verdict["guard_only"] = True
    if not os.path.isdir(a.rung_dir):
        print("judge.py: rig error: no rung dir %s" % a.rung_dir, file=sys.stderr)
        return EXIT_RIG_ERROR
    try:
        (judge_guard_only if a.guard_only else judge)(a.rung_dir, a.arm, verdict)
    except RigError as e:
        verdict.update(holds=None, label=None, rig_error=str(e))
    with open(os.path.join(a.rung_dir, VERDICT), "w") as f:
        json.dump(verdict, f, indent=2, sort_keys=True)
        f.write("\n")
    if verdict["rig_error"] is not None:
        print("judge.py: rig error: %s" % verdict["rig_error"], file=sys.stderr)
        return EXIT_RIG_ERROR
    return 0


if __name__ == "__main__":
    sys.exit(main())
